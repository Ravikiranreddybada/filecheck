"""Database tables (plan section 6.2). Money is in paise. Personal values are encrypted."""
import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core import clock
from app.core.db import Base


def _id() -> str:
    return uuid.uuid4().hex


def _code() -> str:
    """Short human order code, e.g. FC-7K2M9Q."""
    alphabet = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
    raw = uuid.uuid4().int
    return "FC-" + "".join(alphabet[(raw >> (5 * i)) % len(alphabet)] for i in range(6))


TS = DateTime(timezone=True)


class Spec(Base):
    __tablename__ = "specs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    code: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(32))  # passport_visa, exam, document, kyc, cards
    country: Mapped[str] = mapped_column(String(64), default="")
    kind: Mapped[str] = mapped_column(String(16))  # photo, signature, document, image (card art)
    rules: Mapped[dict] = mapped_column(JSON)
    form_fields: Mapped[list] = mapped_column(JSON, default=list)
    price_paise: Mapped[int] = mapped_column(Integer)
    source_url: Mapped[str] = mapped_column(Text, default="")
    checked_on: Mapped[str] = mapped_column(String(10), default="")  # YYYY-MM-DD
    status: Mapped[str] = mapped_column(String(16), default="unverified")  # verified, needs_check, unverified, our_rule
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    __table_args__ = (UniqueConstraint("code", "version"),)

    @property
    def sellable(self) -> bool:
        return self.is_current and self.status in ("verified", "our_rule")


class Customer(Base):
    __tablename__ = "customers"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    phone_enc: Mapped[str] = mapped_column(Text)
    phone_hash: Mapped[str] = mapped_column(String(64), unique=True)
    consent_at: Mapped[datetime | None] = mapped_column(TS)
    notice_sent_at: Mapped[datetime | None] = mapped_column(TS)
    last_inbound_at: Mapped[datetime | None] = mapped_column(TS)
    needs_human: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(TS, default=clock.now)


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    code: Mapped[str] = mapped_column(String(16), unique=True, default=_code)
    channel: Mapped[str] = mapped_column(String(16))  # web, whatsapp
    customer_id: Mapped[str | None] = mapped_column(ForeignKey("customers.id"))
    state: Mapped[str] = mapped_column(String(24), default="open", index=True)
    total_paise: Mapped[int] = mapped_column(Integer, default=0)
    access_hash: Mapped[str] = mapped_column(String(64))
    access_enc: Mapped[str] = mapped_column(Text)  # kept so the server can send the link again (WhatsApp)
    consent_at: Mapped[datetime | None] = mapped_column(TS)
    created_at: Mapped[datetime] = mapped_column(TS, default=clock.now)
    awaiting_since: Mapped[datetime | None] = mapped_column(TS)
    reminder_sent_at: Mapped[datetime | None] = mapped_column(TS)
    paid_at: Mapped[datetime | None] = mapped_column(TS)
    completed_at: Mapped[datetime | None] = mapped_column(TS)
    items: Mapped[list["OrderItem"]] = relationship(back_populates="order", order_by="OrderItem.created_at")


class OrderItem(Base):
    __tablename__ = "order_items"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), index=True)
    person_label_enc: Mapped[str] = mapped_column(Text, default="")
    spec_id: Mapped[str] = mapped_column(ForeignKey("specs.id"))
    price_paise: Mapped[int] = mapped_column(Integer)
    options: Mapped[dict] = mapped_column(JSON, default=dict)  # e.g. {"size_limit_kb": 200}
    state: Mapped[str] = mapped_column(String(24), default="waiting_file", index=True)
    reason: Mapped[str] = mapped_column(Text, default="")  # what the customer must fix, or staff note
    waiting_for: Mapped[str] = mapped_column(String(16), default="file")  # file, fields, nothing
    needs_staff_check: Mapped[bool] = mapped_column(Boolean, default=False)
    sla_deadline: Mapped[datetime | None] = mapped_column(TS)
    sla_started: Mapped[datetime | None] = mapped_column(TS)
    sla_step: Mapped[str] = mapped_column(String(16), default="")  # check, review
    claimed_by: Mapped[str | None] = mapped_column(String(32))
    claimed_at: Mapped[datetime | None] = mapped_column(TS)
    review_started_at: Mapped[datetime | None] = mapped_column(TS)
    delivered_at: Mapped[datetime | None] = mapped_column(TS)
    timings: Mapped[dict | None] = mapped_column(JSON)  # ms per step of the last file check (plan-ui-speed ph. 1)
    upload_key: Mapped[str | None] = mapped_column(String(64))  # Idempotency-Key of the last upload (ph. 2)
    overlay: Mapped[dict | None] = mapped_column(JSON)  # ruler numbers for the preview (plan-ui-speed ph. 3)
    created_at: Mapped[datetime] = mapped_column(TS, default=clock.now)
    order: Mapped[Order] = relationship(back_populates="items")
    spec: Mapped[Spec] = relationship()


class File(Base):
    __tablename__ = "files"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    item_id: Mapped[str | None] = mapped_column(ForeignKey("order_items.id"), index=True)
    order_id: Mapped[str | None] = mapped_column(ForeignKey("orders.id"), index=True)  # only for kind "zip"
    kind: Mapped[str] = mapped_column(String(16))  # original, preview, final, inbox, zip
    storage_key: Mapped[str] = mapped_column(String(80))
    mime: Mapped[str] = mapped_column(String(64))
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    is_sample: Mapped[bool] = mapped_column(Boolean, default=False)
    customer_id: Mapped[str | None] = mapped_column(ForeignKey("customers.id"))  # WhatsApp inbox files
    delete_after: Mapped[datetime | None] = mapped_column(TS)
    deleted_at: Mapped[datetime | None] = mapped_column(TS)
    download_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    download_expires_at: Mapped[datetime | None] = mapped_column(TS)
    created_at: Mapped[datetime] = mapped_column(TS, default=clock.now)


class Extraction(Base):
    __tablename__ = "extractions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    item_id: Mapped[str] = mapped_column(ForeignKey("order_items.id"), index=True)
    values_enc: Mapped[str] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float)
    provider: Mapped[str] = mapped_column(String(32))  # rapidocr, gemini, customer
    created_at: Mapped[datetime] = mapped_column(TS, default=clock.now)


class Check(Base):
    __tablename__ = "checks"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    item_id: Mapped[str] = mapped_column(ForeignKey("order_items.id"), index=True)
    stage: Mapped[str] = mapped_column(String(16))  # input, output
    rule: Mapped[str] = mapped_column(String(64))
    passed: Mapped[bool] = mapped_column(Boolean)
    measured: Mapped[str] = mapped_column(String(200), default="")
    message: Mapped[str] = mapped_column(Text, default="")
    run: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(TS, default=clock.now)


class Decision(Base):
    __tablename__ = "decisions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    item_id: Mapped[str] = mapped_column(ForeignKey("order_items.id"), index=True)
    action: Mapped[str] = mapped_column(String(16))  # approve, reject, redo, refund
    by_auto: Mapped[bool] = mapped_column(Boolean, default=False)
    score: Mapped[float | None] = mapped_column(Float)
    reason: Mapped[str] = mapped_column(Text, default="")
    by_user: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(TS, default=clock.now)


class Payment(Base):
    __tablename__ = "payments"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), index=True)
    provider: Mapped[str] = mapped_column(String(16))
    provider_order_id: Mapped[str] = mapped_column(String(64), unique=True)
    provider_payment_id: Mapped[str | None] = mapped_column(String(64))
    amount_paise: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    state: Mapped[str] = mapped_column(String(16), default="created")  # created, failed, captured
    created_at: Mapped[datetime] = mapped_column(TS, default=clock.now)


class Refund(Base):
    __tablename__ = "refunds"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    item_id: Mapped[str] = mapped_column(ForeignKey("order_items.id"), unique=True)
    payment_id: Mapped[str] = mapped_column(ForeignKey("payments.id"))
    provider_refund_id: Mapped[str] = mapped_column(String(64))
    amount_paise: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(TS, default=clock.now)


class WebhookEvent(Base):
    __tablename__ = "webhook_events"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    provider: Mapped[str] = mapped_column(String(16))
    event_id: Mapped[str] = mapped_column(String(128))
    body_enc: Mapped[str | None] = mapped_column(Text)  # deleted after 7 days
    received_at: Mapped[datetime] = mapped_column(TS, default=clock.now)
    processed_at: Mapped[datetime | None] = mapped_column(TS)
    __table_args__ = (UniqueConstraint("provider", "event_id"),)


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    wa_id: Mapped[str] = mapped_column(String(128), unique=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id"), index=True)
    direction: Mapped[str] = mapped_column(String(8))  # in, out
    kind: Mapped[str] = mapped_column(String(16), default="text")
    text_masked: Mapped[str] = mapped_column(Text, default="")
    state: Mapped[str] = mapped_column(String(16), default="received")  # received, sent, delivered, read, failed
    created_at: Mapped[datetime] = mapped_column(TS, default=clock.now)


class OrderEvent(Base):
    """Full history. Add only, never change."""
    __tablename__ = "order_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), index=True)
    item_id: Mapped[str | None] = mapped_column(String(32))
    from_state: Mapped[str] = mapped_column(String(24))
    to_state: Mapped[str] = mapped_column(String(24))
    actor: Mapped[str] = mapped_column(String(64))  # system, customer, ops:<id>, webhook
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(TS, default=clock.now)


class Alert(Base):
    __tablename__ = "alerts"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    type: Mapped[str] = mapped_column(String(32))
    key: Mapped[str] = mapped_column(String(128))  # same open key = same alert, no repeat
    order_id: Mapped[str | None] = mapped_column(String(32))
    message: Mapped[str] = mapped_column(Text)
    first_seen: Mapped[datetime] = mapped_column(TS, default=clock.now)
    solved_at: Mapped[datetime | None] = mapped_column(TS)
    sent: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (Index("ix_alert_open_key", "key", "solved_at"),)


class OpsUser(Base):
    __tablename__ = "ops_users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    email: Mapped[str] = mapped_column(String(200), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(16))  # operator, admin, demo
    created_at: Mapped[datetime] = mapped_column(TS, default=clock.now)


class Job(Base):
    """Postgres job queue (ADR-0003). A job and the change that made it save in one transaction."""
    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    queue: Mapped[str] = mapped_column(String(16), default="media")  # instant, media, agent
    kind: Mapped[str] = mapped_column(String(48))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(12), default="queued")  # queued, running, done, failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=5)
    run_at: Mapped[datetime] = mapped_column(TS, default=clock.now)
    locked_at: Mapped[datetime | None] = mapped_column(TS)
    last_error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(TS, default=clock.now)
    finished_at: Mapped[datetime | None] = mapped_column(TS)
    __table_args__ = (Index("ix_jobs_pick", "queue", "status", "run_at"),)


class KeyValue(Base):
    """Small runtime marks, e.g. last daily run, last backup time."""
    __tablename__ = "settings_kv"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text)


class DevOutbox(Base):
    """Fake WhatsApp only: what the bot 'sent', shown in the dev chat page. Never used with Meta."""
    __tablename__ = "dev_outbox"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    to_hash: Mapped[str] = mapped_column(String(64), index=True)
    text: Mapped[str] = mapped_column(Text, default="")
    file_key: Mapped[str | None] = mapped_column(String(80))
    file_name: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(TS, default=clock.now)
