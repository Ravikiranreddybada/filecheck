"""WhatsApp webhook: check the signature, save each message once, queue the work, answer fast (plan 5.1 idea 2).

Only masked text is stored. Media is downloaded by the job at once, because Meta's media URL ends after
5 minutes (rule R6).
"""
import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.agent.mask import mask
from app.core import alerts, clock, crypto
from app.core.config import get_settings
from app.jobs.queue import enqueue
from app.models import Customer, Message

STATUS_ORDER = {"sent": 1, "delivered": 2, "read": 3, "failed": 4}


def signature_ok(body: bytes, header: str) -> bool:
    """X-Hub-Signature-256: 'sha256=' + HMAC-SHA256(app secret, raw body)."""
    if not header or not header.startswith("sha256="):
        return False
    return crypto.same(crypto.hmac_sha256_hex(get_settings().whatsapp_app_secret, body), header[7:])


def customer_for(db: Session, phone: str) -> Customer:
    h = crypto.keyed_hash(phone)
    c = db.scalar(select(Customer).where(Customer.phone_hash == h))
    if c is None:
        db.execute(insert(Customer).values(id=uuid.uuid4().hex, phone_enc=crypto.encrypt(phone), phone_hash=h,
                                           created_at=clock.now())
                   .on_conflict_do_nothing(index_elements=["phone_hash"]))
        c = db.scalar(select(Customer).where(Customer.phone_hash == h))
    return c


def receive(db: Session, payload: dict) -> int:
    """Returns how many new messages were queued."""
    queued = 0
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for status in value.get("statuses", []):
                _status(db, status)
            for m in value.get("messages", []):
                queued += _message(db, m)
    return queued


def _message(db: Session, m: dict) -> int:
    phone, wa_id, kind = m.get("from", ""), m.get("id", ""), m.get("type", "text")
    if not phone or not wa_id:
        return 0
    customer = customer_for(db, phone)
    customer.last_inbound_at = clock.now()
    text = ""
    media = None
    if kind == "text":
        text = m.get("text", {}).get("body", "")
    elif kind in ("image", "document", "sticker", "video", "audio"):
        part = m.get(kind, {})
        text = part.get("caption", "")
        media = {"id": part.get("id", ""), "mime": part.get("mime_type", ""), "kind": kind}
    elif kind == "interactive":
        text = str(m.get("interactive", {}).get("button_reply", {}).get("title", ""))
    row = db.execute(insert(Message).values(id=uuid.uuid4().hex, wa_id=wa_id, customer_id=customer.id,
                                            direction="in", kind=kind, text_masked=mask(text)[:2000],
                                            state="received", created_at=clock.now())
                     .on_conflict_do_nothing(index_elements=["wa_id"]).returning(Message.id)).scalar()
    if row is None:
        return 0  # Meta sent it again
    enqueue(db, "wa_inbound", {"message_id": row, "customer_id": customer.id, "media": media})
    return 1


def _status(db: Session, status: dict) -> None:
    msg = db.scalar(select(Message).where(Message.wa_id == status.get("id", "")))
    new = status.get("status", "")
    if msg is None or new not in STATUS_ORDER:
        return
    if STATUS_ORDER[new] > STATUS_ORDER.get(msg.state, 0):  # statuses can arrive out of order
        msg.state = new
    if new == "failed":
        errors = status.get("errors") or [{}]
        alerts.raise_alert(db, "wa_send_failed", f"wafail:{msg.id}",
                           f"WhatsApp could not deliver a message: {errors[0].get('title', 'unknown error')}")
