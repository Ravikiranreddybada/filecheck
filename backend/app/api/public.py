"""Customer, webhook and health routes (plan 7.1). All under /api.

The customer proves access with the private order token: header X-Order-Token, or ?t= for <img> and links.
"""
import asyncio
import io
import json
import threading
import time
from contextlib import contextmanager
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

from fastapi import Depends, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import PlainTextResponse, Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api.routing import Router
from app.core import alerts, clock, crypto, events, ratelimit
from app.core.config import get_settings
from app.core.db import DB
from app.core.storage import get_storage
from app.media.card import ID1_RATIO
from app.models import Check, DevOutbox, File, Message, Order, OrderItem
from app.orders import service
from app.orders.service import OrderError
from app.payments import service as payments

router = Router(prefix="/api")  # app/api/routing.py: why not APIRouter
SAMPLES = Path(__file__).resolve().parents[1] / "samples" / "files"


def limit(request: Request, bucket: str, per_minute: int) -> None:
    """A limit by IP, shared by every API process (app/core/ratelimit.py)."""
    if not ratelimit.hit(f"{bucket}|{request.client.host if request.client else '-'}", per_minute):
        raise HTTPException(429, "Too many requests. Wait a minute.")


@lru_cache
def _upload_gate() -> threading.BoundedSemaphore:
    return threading.BoundedSemaphore(get_settings().upload_concurrency)


@contextmanager
def _uploads():
    """At most upload_concurrency uploads are read and checked at once in this process."""
    gate = _upload_gate()
    if not gate.acquire(timeout=60):
        raise HTTPException(503, "We are very busy. Please try the upload again in a minute.")
    try:
        yield
    finally:
        gate.release()


def gallery() -> dict:
    return json.loads((SAMPLES / "gallery.json").read_text())


MIME_BY_EXT = {"jpg": "image/jpeg", "png": "image/png", "pdf": "application/pdf", "heic": "image/heic"}


# ---------------- specs and samples ----------------
@router.get("/specs")
def list_specs(db: Session = DB) -> list[dict]:
    return [{"code": s.code, "name": s.name, "category": s.category, "country": s.country, "kind": s.kind,
             "price_paise": s.price_paise, "status": s.status, "checked_on": s.checked_on, "source_url": s.source_url,
             "accept": s.rules.get("accept", []), "output": s.rules.get("output", {}),
             "check_only": bool(s.rules.get("check_only")), "payment_card": bool(s.rules.get("payment_card")),
             "background": s.rules.get("background"), "ratio": crop_ratio(s.kind, s.rules),
             "form_fields": s.form_fields}
            for s in service.sellable_specs(db)]


def crop_ratio(kind: str, rules: dict) -> float | None:
    """Width / height of the file we deliver, when the rule fixes a shape (for the preview on the chooser)."""
    out = rules.get("output", {})
    if out.get("width") and out.get("height"):
        return out["width"] / out["height"]
    if rules.get("ratio"):
        return float(rules["ratio"])
    if kind == "document" and (out.get("format") == "JPEG" or rules.get("payment_card")):
        return ID1_RATIO  # media/document.py sends these to the card cropper, which keeps the ID-1 shape
    return None


@router.get("/samples")
def list_samples() -> list[dict]:
    return [{k: s[k] for k in ("code", "title", "for", "expect")}
            | {"specs": s.get("specs"), "expect_for": s.get("expect_for", {}), "url": f"/api/samples/{s['code']}"}
            for s in gallery()["samples"]]


def _sample(code: str) -> dict:
    for s in gallery()["samples"]:
        if s["code"] == code:
            return s
    raise HTTPException(404, "Sample not found.")


@router.get("/samples/{code}")
def sample_file(code: str, view: str | None = None) -> Response:
    """The sample file itself. `?view=jpg` gives a small JPEG of a HEIC sample, since most browsers can't show HEIC."""
    s = _sample(code)
    data = (SAMPLES / s["file"]).read_bytes()
    ext = s["file"].rsplit(".", 1)[1]
    if view == "jpg" and ext == "heic":
        data, ext = heic_preview(data), "jpg"
    return Response(data, media_type=MIME_BY_EXT[ext], headers={"Cache-Control": "public, max-age=3600"})


def heic_preview(data: bytes, side: int = 600) -> bytes:
    from PIL import Image, ImageOps

    from app.media import files  # noqa: F401 - registers the HEIF opener

    img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    img.thumbnail((side, side))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=85)
    return out.getvalue()


# ---------------- orders ----------------
class NewOrder(BaseModel):
    spec_code: str
    options: dict = Field(default_factory=dict)
    person_label: str = ""
    consent: bool = False


class NewItem(BaseModel):
    spec_code: str
    options: dict = Field(default_factory=dict)
    person_label: str = ""


class Fields(BaseModel):
    values: dict[str, str]


class FakePay(BaseModel):
    result: str = "pay"  # pay | fail


def _token(x_order_token: str | None = Header(default=None), t: str | None = Query(default=None)) -> str:
    return x_order_token or t or ""


def _order(db: Session, order_id: str, token: str) -> Order:
    try:
        return service.find_order(db, order_id, token)
    except OrderError as e:
        raise HTTPException(e.status, str(e)) from None


def _item(order: Order, item_id: str) -> OrderItem:
    for i in order.items:
        if i.id == item_id:
            return i
    raise HTTPException(404, "Item not found.")


def _run(fn, *args):
    try:
        return fn(*args)
    except OrderError as e:
        raise HTTPException(e.status, str(e)) from None


def view(db: Session, order: Order) -> dict:
    s = get_settings()
    offline_after = clock.now() - timedelta(minutes=s.staff_offline_minutes)
    items = []
    for n, item in enumerate(service.live_items(order), start=1):
        last_run = db.scalar(select(Check.run).where(Check.item_id == item.id).order_by(Check.run.desc()).limit(1))
        checks = list(db.scalars(select(Check).where(Check.item_id == item.id, Check.run == last_run)
                                 .order_by(Check.stage, Check.created_at))) if last_run else []
        fields = {}
        if item.waiting_for in ("fields", "confirmed"):
            ex = service.latest_extraction(db, item)
            fields = crypto.decrypt_json(ex.values_enc) if ex else {}
        preview = service.current_file(db, item, "preview")
        final = service.current_file(db, item, "final")
        downloadable = (item.state == "delivered" and final is not None and final.download_expires_at is not None
                        and final.download_expires_at > clock.now())
        items.append({
            "id": item.id, "number": n, "label": service.label(item), "state": item.state, "reason": item.reason,
            "waiting_for": item.waiting_for, "price_paise": item.price_paise, "options": item.options,
            "spec": {"code": item.spec.code, "name": item.spec.name, "kind": item.spec.kind,
                     "fields": item.spec.rules.get("fields", []), "output": item.spec.rules.get("output", {}),
                     "accept": item.spec.rules.get("accept", []),
                     "check_only": bool(item.spec.rules.get("check_only"))},
            "overlay": item.overlay,
            "checks": [{"stage": c.stage, "rule": c.rule, "passed": c.passed, "measured": c.measured,
                        "message": c.message} for c in checks],
            "has_preview": preview is not None, "fields": fields,
            "downloadable": downloadable,
            "download_until": final.download_expires_at.isoformat() if downloadable else None,
            "staff_offline": item.state == "in_review" and item.review_started_at is not None
                             and item.review_started_at < offline_after,
        })
    z = service.current_zip(db, order)
    zip_ok = z is not None and z.download_expires_at is not None and z.download_expires_at > clock.now()
    expires = None
    if order.state in ("open", "awaiting_payment"):
        expires = (order.created_at + timedelta(hours=s.order_expiry_hours)).isoformat()
    return {"id": order.id, "code": order.code, "state": order.state, "channel": order.channel,
            "total_paise": order.total_paise, "created_at": order.created_at.isoformat(), "expires_at": expires,
            "payments": s.payment_provider, "items": items,
            "zip": {"files": sum(i["state"] == "delivered" for i in items),
                    "until": z.download_expires_at.isoformat(), "size_bytes": z.size_bytes} if zip_ok else None}


@router.post("/orders", status_code=201)
def create_order(body: NewOrder, request: Request, db: Session = DB) -> dict:
    limit(request, "orders", get_settings().orders_per_minute)
    created = _run(service.create_order, db, body.spec_code, "web", body.options, body.person_label, body.consent)
    return {"id": created.order.id, "code": created.order.code, "token": created.token}


@router.get("/orders/{order_id}")
def get_order(order_id: str, token: str = Depends(_token), db: Session = DB) -> dict:
    return view(db, _order(db, order_id, token))


@router.post("/orders/{order_id}/items", status_code=201)
def add_item(order_id: str, body: NewItem, token: str = Depends(_token), db: Session = DB) -> dict:
    order = _order(db, order_id, token)
    item = _run(service.add_item, db, order, body.spec_code, body.options, body.person_label)
    return {"id": item.id}


@router.get("/orders/{order_id}/events")
def order_events(order_id: str, request: Request, token: str = Depends(_token),
                 db: Session = DB) -> StreamingResponse:
    """Live updates for one order (Server-Sent Events, docs/plan-ui-speed.md phase 3).

    Events: `ready` once connected (fetch the order now), `order` when anything in it changed (fetch it
    again), `step` with {"i": item_id, "s": step} while a file is being checked. Ids and step names only.
    The token comes as ?t= because EventSource can't send headers, as for the preview links.
    """
    limit(request, "events", 60)
    order = _order(db, order_id, token)
    oid, max_s = order.id, get_settings().sse_max_seconds
    db.close()  # the stream must not hold a database connection

    async def stream():
        b = events.broker()
        q = await b.subscribe(oid)
        loop = asyncio.get_running_loop()
        end = loop.time() + max_s
        try:
            yield "retry: 3000\nevent: ready\ndata: {}\n\n"
            while (left := end - loop.time()) > 0:
                try:
                    msg = await asyncio.wait_for(q.get(), min(15.0, left))
                except TimeoutError:
                    yield ": ping\n\n"
                    continue
                kind = "step" if "s" in msg else "order"
                yield f"event: {kind}\ndata: {json.dumps({k: v for k, v in msg.items() if k != 'o'})}\n\n"
        finally:
            b.unsubscribe(oid, q)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.post("/orders/{order_id}/items/{item_id}/file")
def upload(order_id: str, item_id: str, file: UploadFile, request: Request, token: str = Depends(_token),
           db: Session = DB, idempotency_key: str | None = Header(None, max_length=64)) -> dict:
    # A plain def on purpose: FastAPI runs it in its thread pool. Storing and checking a 10 MB file inside
    # an async def would stop the event loop for every other request (found by risk-tests/load_upload.py).
    limit(request, "upload", 30)
    with _uploads():  # before any database work, so a waiting upload holds no connection
        data = file.file.read(get_settings().max_upload_bytes + 1)
        order = _order(db, order_id, token)
        _run(service.upload, db, order, _item(order, item_id), data, False, "customer", idempotency_key)
        del data
        return view(db, order)


@router.post("/orders/{order_id}/items/{item_id}/sample/{code}")
def use_sample(order_id: str, item_id: str, code: str, request: Request, token: str = Depends(_token),
               db: Session = DB) -> dict:
    """The server reads the sample file itself, so is_sample can never be set by a visitor's own upload."""
    limit(request, "upload", 30)
    order = _order(db, order_id, token)
    item = _item(order, item_id)
    s = _sample(code)
    if s["for"] != item.spec.kind:
        raise HTTPException(422, f"This sample is a {s['for']}, but the item needs a {item.spec.kind}.")
    if s.get("specs") and item.spec.code not in s["specs"]:
        raise HTTPException(422, "This sample is made for another spec.")
    _run(service.upload, db, order, item, (SAMPLES / s["file"]).read_bytes(), True)
    return view(db, order)


@router.get("/orders/{order_id}/items/{item_id}/preview")
def preview(order_id: str, item_id: str, token: str = Depends(_token), db: Session = DB) -> Response:
    order = _order(db, order_id, token)
    f = service.current_file(db, _item(order, item_id), "preview")
    if f is None:
        raise HTTPException(404, "No preview yet.")
    return Response(get_storage().get(f.storage_key), media_type=f.mime, headers={"Cache-Control": "no-store"})


@router.get("/orders/{order_id}/items/{item_id}/download")
def download_from_page(order_id: str, item_id: str, token: str = Depends(_token),
                       db: Session = DB) -> Response:
    order = _order(db, order_id, token)
    item = _item(order, item_id)
    f = service.current_file(db, item, "final")
    if item.state != "delivered" or f is None or not f.download_expires_at or f.download_expires_at < clock.now():
        raise HTTPException(404, "No download for this item.")
    return _file_response(f, item)


@router.get("/orders/{order_id}/zip")
def zip_from_page(order_id: str, token: str = Depends(_token), db: Session = DB) -> Response:
    order = _order(db, order_id, token)
    z = service.current_zip(db, order)
    if z is None or not z.download_expires_at or z.download_expires_at < clock.now():
        raise HTTPException(404, "No ZIP for this order.")
    return _file_response(z, None, order)


@router.post("/bulk", status_code=201)
def bulk(request: Request, csv: UploadFile, files: list[UploadFile], consent: bool = Form(False),
         db: Session = DB) -> dict:  # a plain def, as upload above
    """A CSV and many files (plan 7.1, V2). Bad rows are listed, good rows go on, one order and one payment."""
    limit(request, "orders", get_settings().orders_per_minute)
    limit(request, "bulk", 3)
    s = get_settings()
    if len(files) > service.BULK_MAX_ROWS:
        raise HTTPException(422, f"Send up to {service.BULK_MAX_ROWS} files at once.")
    csv_data = csv.file.read(256 * 1024 + 1)
    if len(csv_data) > 256 * 1024:
        raise HTTPException(422, "The CSV is too big.")
    data: dict[str, bytes] = {}
    for f in files:
        name = (f.filename or "").strip()
        if not name:
            continue
        if name.lower() in {n.lower() for n in data}:
            raise HTTPException(422, f"Two files are named {name}. Each file needs its own name.")
        data[name] = f.file.read(s.max_upload_bytes + 1)
    try:
        r = service.create_bulk(db, csv_data, data, consent)
    except service.BulkRejected as e:
        raise HTTPException(422, {"message": str(e), "errors": e.result.errors,
                                  "unused_files": e.result.unused_files}) from None
    except OrderError as e:
        raise HTTPException(e.status, str(e)) from None
    order = r.created.order
    return {"id": order.id, "code": order.code, "token": r.created.token, "added": r.added, "errors": r.errors,
            "unused_files": r.unused_files}


@router.put("/orders/{order_id}/items/{item_id}/fields")
def confirm_fields(order_id: str, item_id: str, body: Fields, token: str = Depends(_token),
                   db: Session = DB) -> dict:
    order = _order(db, order_id, token)
    _run(service.confirm_fields, db, order, _item(order, item_id), body.values)
    return view(db, order)


@router.delete("/orders/{order_id}/items/{item_id}")
def remove_item(order_id: str, item_id: str, token: str = Depends(_token), db: Session = DB) -> dict:
    order = _order(db, order_id, token)
    _run(service.remove_item, db, order, _item(order, item_id))
    return view(db, order)


@router.delete("/orders/{order_id}/files")
def delete_files(order_id: str, token: str = Depends(_token), db: Session = DB) -> dict:
    order = _order(db, order_id, token)
    count = _run(service.delete_my_files, db, order)
    return {"deleted": count, "order": view(db, order)}


@router.post("/orders/{order_id}/pay")
def pay(order_id: str, token: str = Depends(_token), db: Session = DB) -> dict:
    order = _order(db, order_id, token)
    return _run(payments.start_payment, db, order)


@router.post("/orders/{order_id}/pay/fake")
def fake_pay(order_id: str, body: FakePay, token: str = Depends(_token), db: Session = DB) -> dict:
    order = _order(db, order_id, token)
    if body.result not in ("pay", "fail"):
        raise HTTPException(422, "result is pay or fail")
    return {"webhook": _run(payments.fake_result, db, order, body.result)}


# ---------------- download by private link ----------------
def _file_response(f: File, item: OrderItem | None, order: Order | None = None) -> Response:
    if item is None:  # a ZIP of the whole order
        name = f"{order.code if order else 'order'}.zip"
    else:
        ext = {"image/jpeg": "jpg", "image/png": "png", "application/pdf": "pdf"}.get(f.mime, "bin")
        name = f"{item.spec.code}.{ext}"
    return Response(get_storage().get(f.storage_key), media_type=f.mime, headers={
        "Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store",
        "X-Content-SHA256": f.sha256})


@router.get("/d/{token}")
def download(token: str, request: Request, db: Session = DB) -> Response:
    limit(request, "download", 30)
    f = service.file_for_download(db, token)
    if f is None:
        raise HTTPException(404, "This link has ended or is wrong.")
    if f.item_id is None:
        return _file_response(f, None, db.get(Order, f.order_id))
    return _file_response(f, db.get(OrderItem, f.item_id))


# ---------------- webhooks ----------------
@router.post("/webhooks/razorpay")
async def razorpay_webhook(request: Request, db: Session = DB) -> dict:
    body = await request.body()  # the raw body: the signature is over these exact bytes
    # The database work runs in the thread pool, so it never holds up the event loop.
    result = await run_in_threadpool(payments.receive_webhook, db, body,
                                     request.headers.get("x-razorpay-signature", ""),
                                     request.headers.get("x-razorpay-event-id", ""))
    if result == "bad":
        alerts.raise_alert(db, "webhook_signature", f"rzpsig:{clock.now():%Y%m%d%H}",
                           "A Razorpay webhook had a bad signature.")
        db.commit()
        raise HTTPException(400, "bad signature")
    return {"status": result}


@router.get("/webhooks/whatsapp")
def whatsapp_verify(mode: str = Query("", alias="hub.mode"), token: str = Query("", alias="hub.verify_token"),
                    challenge: str = Query("", alias="hub.challenge")) -> PlainTextResponse:
    if mode == "subscribe" and crypto.same(token, get_settings().whatsapp_verify_token):
        return PlainTextResponse(challenge)
    raise HTTPException(403, "verify token mismatch")


@router.post("/webhooks/whatsapp")
async def whatsapp_webhook(request: Request, db: Session = DB) -> dict:
    from app.whatsapp import inbound

    body = await request.body()
    if not inbound.signature_ok(body, request.headers.get("x-hub-signature-256", "")):
        alerts.raise_alert(db, "webhook_signature", f"wasig:{clock.now():%Y%m%d%H}",
                           "A WhatsApp webhook had a bad signature.")
        db.commit()
        raise HTTPException(401, "bad signature")
    return {"queued": await run_in_threadpool(inbound.receive, db, json.loads(body or b"{}"))}


# ---------------- health ----------------
@router.get("/healthz")
def healthz() -> dict:
    return {"ok": True}


@router.get("/readyz")
def readyz(db: Session = DB) -> dict:
    db.execute(text("select 1"))
    used = get_storage().usage_fraction()
    if used >= get_settings().disk_block_fraction:
        raise HTTPException(503, "disk full")
    return {"ok": True, "disk_used": round(used, 3)}


# ---------------- dev only: a fake WhatsApp chat ----------------
def _dev_only() -> None:
    s = get_settings()
    if s.whatsapp_provider != "fake" or s.env == "prod":
        raise HTTPException(404, "Not found.")


class DevSend(BaseModel):
    phone: str = Field(pattern=r"^\d{8,15}$")
    text: str = ""
    sample: str = ""


@router.post("/dev/wa/send", dependencies=[Depends(_dev_only)])
def dev_send(body: DevSend, db: Session = DB) -> dict:
    """Acts like Meta: builds the same webhook payload and runs the same receiver."""
    from app.whatsapp import inbound
    from app.whatsapp.client import FakeWhatsApp

    m: dict = {"from": body.phone, "id": f"wamid.dev.{crypto.new_token(9)}", "timestamp": str(int(time.time()))}
    if body.sample:
        s = _sample(body.sample)
        mime = MIME_BY_EXT[s["file"].rsplit(".", 1)[1]]
        media_id = FakeWhatsApp.put_media(db, (SAMPLES / s["file"]).read_bytes(), mime)
        m |= {"type": "document", "document": {"id": media_id, "mime_type": mime, "filename": s["file"],
                                               "caption": body.text}}
    else:
        m |= {"type": "text", "text": {"body": body.text}}
    payload = {"object": "whatsapp_business_account",
               "entry": [{"changes": [{"field": "messages", "value": {"messages": [m]}}]}]}
    return {"queued": inbound.receive(db, payload)}


@router.get("/dev/wa/chat", dependencies=[Depends(_dev_only)])
def dev_chat(phone: str, db: Session = DB) -> list[dict]:
    """The dev chat page. Shows the bot's real text (with links), as the phone would."""
    from app.models import Customer

    h = crypto.keyed_hash(phone)
    customer = db.scalar(select(Customer).where(Customer.phone_hash == h))
    rows = []
    if customer:
        rows += [{"at": m.created_at.isoformat(), "from": "you", "text": m.text_masked, "kind": m.kind}
                 for m in db.scalars(select(Message).where(Message.customer_id == customer.id,
                                                           Message.direction == "in"))]
    rows += [{"at": o.created_at.isoformat(), "from": "bot", "text": o.text, "file": o.file_name,
              "file_url": f"/api/dev/wa/file/{o.id}" if o.file_key else None}
             for o in db.scalars(select(DevOutbox).where(DevOutbox.to_hash == h))]
    return sorted(rows, key=lambda r: r["at"])


@router.get("/dev/wa/file/{outbox_id}", dependencies=[Depends(_dev_only)])
def dev_file(outbox_id: int, db: Session = DB) -> Response:
    o = db.get(DevOutbox, outbox_id)
    if o is None or not o.file_key:
        raise HTTPException(404, "Not found.")
    mime = MIME_BY_EXT.get((o.file_name or "").rsplit(".", 1)[-1].lower(), "image/jpeg")
    return Response(get_storage().get(o.file_key), media_type=mime)
