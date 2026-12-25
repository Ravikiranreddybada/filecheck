"""The MCP server the WhatsApp agent calls (plan 7.2).

Safety rules built in here, not in the prompt:
- The customer comes from a signed token in the request `_meta`, set by the agent worker.
  It is not a tool input, so the AI cannot see it, change it, or ask for another customer's order.
- There is no tool for "mark paid", "approve" or "refund".
- Private links go from our server straight to WhatsApp. Tools return "Link sent", never the link.
- Run on its own (python -m app.mcp.server) it listens on an internal port only.
"""
import functools
import re
from datetime import timedelta

from cryptography.fernet import InvalidToken
from mcp.server.mcpserver import Context, MCPServer
from sqlalchemy import select

from app.core import alerts, clock, crypto
from app.core.config import get_settings
from app.core.db import session_scope
from app.core.storage import get_storage
from app.models import Customer, File, Order
from app.orders import notify, service
from app.orders.service import OrderError

TOKEN_KEY = "filecheck/token"  # noqa: S105 - a context key name, not a secret
TOKEN_TTL = timedelta(minutes=10)
server = MCPServer("filecheck", instructions="Tools for photo and document file orders. Nothing else.")


def mint_token(customer_id: str, inbox_file_id: str | None) -> str:
    """Made by the agent worker for one inbound message. Names the customer and the file they just sent."""
    return crypto.sign({"cid": customer_id, "inbox": inbox_file_id}, get_settings().agent_token_secret, TOKEN_TTL)


class Denied(Exception):
    pass


def _caller(ctx: Context) -> dict:
    meta = ctx.request_context.meta or {}
    token = meta.get(TOKEN_KEY) if isinstance(meta, dict) else getattr(meta, TOKEN_KEY, None)
    if not token:
        raise Denied("no customer token")
    try:
        return crypto.unsign(str(token), get_settings().agent_token_secret)
    except (InvalidToken, ValueError) as e:
        raise Denied("bad customer token") from e


def _order(db, customer_id: str, code: str) -> Order:
    code = (code or "").strip().upper()
    order = db.scalar(select(Order).where(Order.code == code, Order.customer_id == customer_id))
    if order is None:
        raise OrderError("Order not found on this phone number.", 404)
    return order


def _item(order: Order, number: int):
    items = service.live_items(order)
    if not 1 <= number <= len(items):
        raise OrderError(f"This order has {len(items)} item(s).", 404)
    return items[number - 1]


def _safe(fn):
    """Turn refusals into a short result the AI can relay, instead of a stack trace."""
    @functools.wraps(fn)
    def run(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Denied:
            return {"error": "Not allowed."}
        except OrderError as e:
            return {"error": str(e)}
    return run


_WORDS = {"indian": "india", "photograph": "photo", "pic": "photo", "picture": "photo", "sign": "signature",
          "pdf": "document", "certificate": "document", "id": "document", "card": "document", "british": "uk",
          "passport": "passport", "visa": "visa", "credit": "kyc", "debit": "kyc", "loan": "kyc", "bank": "kyc",
          "fintech": "kyc", "ckyc": "kyc", "statement": "statement", "payslip": "salary"}


def _words(text: str) -> set[str]:
    return {_WORDS.get(w, w) for w in re.findall(r"[a-z]+", text.lower()) if len(w) > 1}


@server.tool()
@_safe
def find_specs(query: str) -> dict:
    """Search the file specs we sell, e.g. "indian passport photo" or "certificate pdf". Returns names and prices."""
    want = _words(query)
    with session_scope() as db:
        scored = []
        for s in service.sellable_specs(db):
            hay = _words(" ".join([s.name, s.country, s.category.replace("_", " "), s.kind, s.code.replace("_", " ")]))
            score = len(want & hay)
            if score:
                scored.append((score, s))
        scored.sort(key=lambda t: -t[0])
        top = [s for score, s in scored if score == scored[0][0]] if scored else []
        return {"matches": [{"spec_code": s.code, "name": s.name, "price": notify.rupees(s.price_paise),
                             "what_we_do": s.rules.get("summary", ""), "accepts": s.rules.get("accept", [])}
                            for s in top[:5]],
                "note": "" if top else "No spec matched. We sell passport and visa photos, exam photos and "
                                       "signatures, ID or certificate PDFs, KYC files for a card or loan, "
                                       "and card files (card art, a custom card photo, a card photo with "
                                       "the digits hidden)."}


@server.tool()
@_safe
def create_order(spec_code: str, ctx: Context) -> dict:
    """Start an order for one spec. The price comes from our database."""
    caller = _caller(ctx)
    with session_scope() as db:
        customer = db.get(Customer, caller["cid"])
        if customer is None or customer.notice_sent_at is None:
            raise OrderError("The privacy notice has not been sent yet.")
        created = service.create_order(db, spec_code, "whatsapp", consent=True, customer_id=customer.id)
        item = created.order.items[0]
        return {"order_code": created.order.code, "item_number": 1, "spec": item.spec.name,
                "price": notify.rupees(created.order.total_paise),
                "next": "Ask the customer to send the file. A photo sent as a Document keeps full quality."}


@server.tool()
@_safe
def attach_upload(order_code: str, ctx: Context, item_number: int = 1) -> dict:
    """Attach the file the customer just sent to an item of their order. The check then runs on our server."""
    caller = _caller(ctx)
    if not caller.get("inbox"):
        raise OrderError("The customer did not send a file with this message.")
    with session_scope() as db:
        order = _order(db, caller["cid"], order_code)
        item = _item(order, item_number)
        inbox = db.get(File, caller["inbox"])
        if inbox is None or inbox.customer_id != caller["cid"] or inbox.kind != "inbox" or inbox.deleted_at:
            raise OrderError("That file is no longer available. Ask the customer to send it again.")
        data = get_storage().get(inbox.storage_key)
        service.upload(db, order, item, data, is_sample=False)
        service.delete_file(inbox)
        return {"result": "Received. The check is running now; the customer gets a message with the result."}


@server.tool()
@_safe
def get_order_status(ctx: Context, order_code: str = "") -> dict:
    """Read the customer's order progress. Leave order_code empty to list their recent orders."""
    caller = _caller(ctx)
    with session_scope() as db:
        if order_code:
            orders = [_order(db, caller["cid"], order_code)]
        else:
            orders = list(db.scalars(select(Order).where(Order.customer_id == caller["cid"])
                                     .order_by(Order.created_at.desc()).limit(3)))
        return {"orders": [{
            "order_code": o.code, "state": o.state, "total": notify.rupees(o.total_paise),
            "items": [{"item_number": n, "spec": i.spec.name, "state": i.state, "waiting_for": i.waiting_for,
                       "message": i.reason} for n, i in enumerate(service.live_items(o), start=1)],
        } for o in orders]}


@server.tool()
@_safe
def request_fields_link(order_code: str, ctx: Context) -> dict:
    """Send the customer the page where they check the details read from their document."""
    caller = _caller(ctx)
    with session_scope() as db:
        order = _order(db, caller["cid"], order_code)
        if not any(i.waiting_for == "fields" for i in service.live_items(order)):
            return {"result": "No item is waiting for field checks."}
        notify.send(db, order, f"Check the details we read from your document: {notify.order_link(order)}")
        return {"result": "Link sent"}


@server.tool()
@_safe
def request_payment_link(order_code: str, ctx: Context) -> dict:
    """Send the customer the test payment page, if every file in the order has passed."""
    caller = _caller(ctx)
    with session_scope() as db:
        order = _order(db, caller["cid"], order_code)
        if order.state not in ("awaiting_payment", "expired"):
            return {"result": f"Not ready for payment. The order is {order.state}."}
        notify.send(db, order, f"Pay for order {order.code} here (test mode): {notify.pay_link(order)}")
        return {"result": "Link sent"}


@server.tool()
@_safe
def resend_delivery(order_code: str, ctx: Context) -> dict:
    """Send the download link again for delivered items (it works for 7 days after delivery)."""
    caller = _caller(ctx)
    with session_scope() as db:
        order = _order(db, caller["cid"], order_code)
        sent = 0
        for item in service.live_items(order):
            link = service.resend_link(db, order, item)
            if link:
                notify.send(db, order, f"Your {item.spec.name}: {link}")
                sent += 1
        return {"result": "Link sent" if sent else "Nothing to send. No item is delivered, or the link ended."}


@server.tool()
@_safe
def request_human(reason: str, ctx: Context) -> dict:
    """Ask staff to read this chat. Use when the customer asks for a person or you cannot help."""
    caller = _caller(ctx)
    with session_scope() as db:
        customer = db.get(Customer, caller["cid"])
        customer.needs_human = True
        alerts.raise_alert(db, "human", f"human:{customer.id}",
                           f"A WhatsApp customer asked for staff ({clock.now():%H:%M}): {reason[:200]}")
        return {"result": "Staff told"}


def main() -> None:
    import uvicorn

    from app.core import logs

    logs.setup()
    app = server.streamable_http_app(stateless_http=True, json_response=True, host="0.0.0.0")  # noqa: S104
    uvicorn.run(app, host="0.0.0.0", port=8200)  # noqa: S104 - internal Docker network only


if __name__ == "__main__":
    main()
