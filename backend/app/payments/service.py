"""Starting a payment, taking webhooks, and checking Razorpay when a webhook is missing (plan 7.3).

- The amount always comes from the database, never from the browser.
- A webhook is saved once by its event ID; a second copy does nothing.
- Processing reads the current state, so a late or repeated event cannot move an order twice.
"""
import json
import uuid
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core import clock, crypto
from app.core.config import get_settings
from app.jobs.queue import enqueue
from app.models import Order, Payment, WebhookEvent
from app.orders import service
from app.orders.service import OrderError
from app.orders.states import lock_order
from app.payments.provider import FakeProvider, get_payments


def start_payment(db: Session, order: Order) -> dict:
    """Make (or reuse) a provider order for the current total. Returns the checkout config."""
    order = lock_order(db, order.id)
    if order.state != "awaiting_payment":
        raise OrderError("This order is not ready for payment.")
    provider = get_payments()
    payment = db.scalar(select(Payment).where(Payment.order_id == order.id, Payment.state == "created",
                                              Payment.amount_paise == order.total_paise,
                                              Payment.provider == provider.name))
    if payment is None:
        provider_order_id = provider.create_order(db, order.total_paise, order.code)
        payment = Payment(order_id=order.id, provider=provider.name, provider_order_id=provider_order_id,
                          amount_paise=order.total_paise)
        db.add(payment)
        db.flush()
    return provider.checkout(payment.provider_order_id, payment.amount_paise)


def receive_webhook(db: Session, body: bytes, signature: str, event_id: str) -> str:
    """Check the signature, save the event once, and queue it. Returns 'queued', 'duplicate' or 'bad'."""
    provider = get_payments()
    if not provider.verify_webhook(body, signature):
        return "bad"
    if not event_id:
        event_id = "sha256:" + crypto.sha256_hex(body)
    row = db.execute(insert(WebhookEvent).values(id=uuid.uuid4().hex, provider=provider.name, event_id=event_id,
                                                 body_enc=crypto.encrypt(body.decode()), received_at=clock.now())
                     .on_conflict_do_nothing(index_elements=["provider", "event_id"])
                     .returning(WebhookEvent.id)).scalar()
    if row is None:
        return "duplicate"
    enqueue(db, "payment_event", {"event_row_id": row})
    return "queued"


def process_event(db: Session, event_row_id: str) -> None:
    ev = db.get(WebhookEvent, event_row_id)
    if ev is None or ev.processed_at is not None or ev.body_enc is None:
        return
    body = json.loads(crypto.decrypt(ev.body_enc))
    kind = body.get("event", "")
    entity = body.get("payload", {}).get("payment", {}).get("entity", {})
    if kind in ("payment.captured", "order.paid") and entity:
        captured(db, entity.get("order_id", ""), entity.get("id", ""), int(entity.get("amount", 0)),
                 entity.get("currency", ""), "webhook")
    elif kind == "payment.failed" and entity:
        payment = db.scalar(select(Payment).where(Payment.provider_order_id == entity.get("order_id", "")))
        if payment and payment.state == "created":
            payment.state = "failed"
            payment.provider_payment_id = entity.get("id")
    ev.processed_at = clock.now()


def captured(db: Session, provider_order_id: str, payment_id: str, amount: int, currency: str, actor: str) -> bool:
    payment = db.scalar(select(Payment).where(Payment.provider_order_id == provider_order_id))
    if payment is None:
        return False
    lock_order(db, payment.order_id)
    db.refresh(payment)
    if payment.state != "captured":
        payment.state, payment.provider_payment_id = "captured", payment_id
    return service.mark_paid(db, payment.order_id, amount, currency, actor)


def reconcile(db: Session) -> int:
    """Every 5 minutes: ask the provider about payments we have not heard back on (missed webhooks)."""
    provider = get_payments()
    cutoff = clock.now() - timedelta(minutes=2)
    moved = 0
    rows = db.scalars(select(Payment).join(Order, Order.id == Payment.order_id)
                      .where(Payment.state == "created", Payment.provider == provider.name,
                             Payment.created_at < cutoff, Payment.created_at > clock.now() - timedelta(days=2),
                             Order.state.in_(("awaiting_payment", "expired", "open"))))
    for payment in list(rows):
        for remote in provider.payments_for(db, payment.provider_order_id):
            if remote.status == "captured" and captured(db, payment.provider_order_id, remote.id,
                                                        remote.amount_paise, remote.currency, "reconcile"):
                moved += 1
                break
    return moved


# ---------- fake provider only: the /pay page's buttons ----------
def fake_result(db: Session, order: Order, result: str) -> str:
    """Build a Razorpay-shaped, signed webhook and send it through the real handler."""
    if get_settings().payment_provider != "fake":
        raise OrderError("Fake payments are off.", 404)
    provider = get_payments()
    if not isinstance(provider, FakeProvider):
        raise OrderError("Fake payments are off.", 404)
    payment = db.scalar(select(Payment).where(Payment.order_id == order.id, Payment.state == "created")
                        .order_by(Payment.created_at.desc()).limit(1))
    if payment is None:
        raise OrderError("Press Pay first.")
    payment_id = f"pay_fake_{uuid.uuid4().hex[:14]}"
    status = "captured" if result == "pay" else "failed"
    provider.record(db, payment.provider_order_id, payment_id, status, payment.amount_paise)
    body = json.dumps({"entity": "event", "event": f"payment.{status}", "created_at": int(clock.now().timestamp()),
                       "payload": {"payment": {"entity": {"id": payment_id, "order_id": payment.provider_order_id,
                                                          "amount": payment.amount_paise, "currency": "INR",
                                                          "status": status}}}}).encode()
    signature = crypto.hmac_sha256_hex(provider.webhook_secret, body)
    return receive_webhook(db, body, signature, f"evt_fake_{uuid.uuid4().hex[:14]}")
