"""One order service. Web, WhatsApp (through MCP tools), and ops all call these functions.

Rules kept here:
- Every state change goes through states.move_item / move_order, under the order row lock.
- Prices come from the database, never from the browser or the AI.
- A job is enqueued in the same transaction as the change that needs it.
"""
import csv
import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import alerts, clock, crypto
from app.core.config import get_settings
from app.core.storage import get_storage
from app.jobs.queue import enqueue
from app.media.files import MIME, BadFile, check_upload
from app.models import Decision, Extraction, File, Order, OrderItem, Spec
from app.orders import auto, notify
from app.orders.states import ITEM_DONE, lock_order, move_item, move_order, note


class OrderError(Exception):
    """A request we refuse. The message is safe to show."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


@dataclass
class Created:
    order: Order
    token: str


# ---------- reading ----------
def sellable_specs(db: Session) -> list[Spec]:
    specs = db.scalars(select(Spec).where(Spec.is_current.is_(True)).order_by(Spec.category, Spec.name))
    return [s for s in specs if s.sellable]


def find_order(db: Session, order_id: str, token: str) -> Order:
    order = db.get(Order, order_id)
    if order is None or not token or not crypto.same(order.access_hash, crypto.keyed_hash(token)):
        raise OrderError("Order not found.", 404)
    return order


def live_items(order: Order) -> list[OrderItem]:
    return [i for i in order.items if i.state != "removed"]


def current_file(db: Session, item: OrderItem, kind: str) -> File | None:
    return db.scalar(select(File).where(File.item_id == item.id, File.kind == kind, File.deleted_at.is_(None))
                     .order_by(File.created_at.desc()).limit(1))


def latest_extraction(db: Session, item: OrderItem) -> Extraction | None:
    return db.scalar(select(Extraction).where(Extraction.item_id == item.id)
                     .order_by(Extraction.created_at.desc()).limit(1))


def label(item: OrderItem) -> str:
    return crypto.decrypt(item.person_label_enc) if item.person_label_enc else ""


# ---------- SLA (plan 8.2): the clock runs only while we work ----------
def _sla(item: OrderItem, step: str | None) -> None:
    s = get_settings()
    if step is None:
        item.sla_step, item.sla_started, item.sla_deadline = "", None, None
        return
    seconds = s.check_sla_seconds if step == "check" else s.review_sla_seconds
    item.sla_step, item.sla_started = step, clock.now()
    item.sla_deadline = item.sla_started + timedelta(seconds=seconds)


# ---------- creating ----------
def _spec(db: Session, code: str) -> Spec:
    spec = db.scalar(select(Spec).where(Spec.code == code, Spec.is_current.is_(True)))
    if spec is None or not spec.sellable:
        raise OrderError("This spec is not available.", 404)
    return spec


def _options(spec: Spec, raw: dict) -> dict:
    """Keep only options the spec's form defines, checked against its allowed values."""
    out = {}
    for f in spec.form_fields:
        name = f["name"]
        if name == "person_label":
            continue
        value = raw.get(name, f.get("default"))
        if f.get("type") == "select":
            try:
                value = type(f["options"][0])(value)
            except (TypeError, ValueError) as e:
                raise OrderError(f"Choose a value for {f['label']}.", 422) from e
            if value not in f["options"]:
                raise OrderError(f"Choose a value for {f['label']}.", 422)
        if f.get("required") and value in (None, ""):
            raise OrderError(f"{f['label']} is required.", 422)
        out[name] = value
    return out


def create_order(db: Session, spec_code: str, channel: str, options: dict | None = None,
                 person_label: str = "", consent: bool = False, customer_id: str | None = None) -> Created:
    if not consent:
        raise OrderError("Please agree to the notice before you upload.", 422)
    token = crypto.new_token()
    order = Order(channel=channel, customer_id=customer_id, access_hash=crypto.keyed_hash(token),
                  access_enc=crypto.encrypt(token), consent_at=clock.now())
    db.add(order)
    db.flush()
    add_item(db, order, spec_code, options or {}, person_label)
    return Created(order, token)


# ---------- bulk order (V2): one CSV and many files, one payment ----------
BULK_MAX_ROWS = 50
BULK_FILE_COLS = ("file", "filename", "file_name")
BULK_SPEC_COLS = ("spec", "spec_code")
BULK_PERSON_COLS = ("name", "person", "person_label")


@dataclass
class BulkResult:
    created: Created | None
    added: list[dict] = field(default_factory=list)  # {"row", "file", "item_id"}
    errors: list[dict] = field(default_factory=list)  # {"row", "file", "error"}; row 0 = not a CSV row
    unused_files: list[str] = field(default_factory=list)


def _pick(row: dict, names: tuple[str, ...]) -> str:
    for n in names:
        if row.get(n):
            return row[n].strip()
    return ""


def parse_bulk_csv(data: bytes) -> list[dict]:
    """Rows as dicts with lower-case headers. Row numbers count the header as row 1, as a spreadsheet does."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise OrderError("The CSV must be UTF-8 text.", 422) from e
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise OrderError("The CSV is empty.", 422)
    headers = {h.strip().lower() for h in reader.fieldnames if h}
    if not headers & set(BULK_FILE_COLS) or not headers & set(BULK_SPEC_COLS):
        raise OrderError("The CSV needs a 'file' column and a 'spec' column.", 422)
    rows = []
    for n, raw in enumerate(reader, start=2):
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items() if k}
        if any(row.values()):
            rows.append(row | {"_row": n})
    if not rows:
        raise OrderError("The CSV has no rows.", 422)
    if len(rows) > BULK_MAX_ROWS:
        raise OrderError(f"A bulk order takes up to {BULK_MAX_ROWS} rows. Split the CSV.", 422)
    return rows


def create_bulk(db: Session, csv_data: bytes, files: dict[str, bytes], consent: bool) -> BulkResult:
    """Bad rows are listed; good rows go on (plan 3.2). Each row runs in its own savepoint, so a bad file
    leaves nothing behind. With no good row at all, nothing is created."""
    if not consent:
        raise OrderError("Please agree to the notice before you upload.", 422)
    rows = parse_bulk_csv(csv_data)
    by_name = {name.rsplit("/", 1)[-1].lower(): data for name, data in files.items()}
    token = crypto.new_token()
    order = Order(channel="web", access_hash=crypto.keyed_hash(token), access_enc=crypto.encrypt(token),
                  consent_at=clock.now())
    db.add(order)
    db.flush()
    result = BulkResult(None)
    used: set[str] = set()
    for row in rows:
        n, fname, code = row["_row"], _pick(row, BULK_FILE_COLS), _pick(row, BULK_SPEC_COLS)
        if not fname or not code:
            result.errors.append({"row": n, "file": fname, "error": "The row needs a file name and a spec."})
            continue
        data = by_name.get(fname.rsplit("/", 1)[-1].lower())
        if data is None:
            result.errors.append({"row": n, "file": fname, "error": "No uploaded file has this name."})
            continue
        try:
            with db.begin_nested():
                item = add_item(db, order, code, row, _pick(row, BULK_PERSON_COLS))
                upload(db, order, item, data, is_sample=False, queue="media")
        except OrderError as e:
            db.expire(order)
            result.errors.append({"row": n, "file": fname, "error": str(e)})
            continue
        used.add(fname.rsplit("/", 1)[-1].lower())
        result.added.append({"row": n, "file": fname, "item_id": item.id})
    result.unused_files = sorted(name for name in by_name if name not in used)
    if not result.added:
        raise BulkRejected(result)
    result.created = Created(order, token)
    return result


class BulkRejected(OrderError):
    """No row was good. The caller rolls back, so no order is left behind."""

    def __init__(self, result: BulkResult):
        super().__init__("No row could be used. Fix the rows listed and try again.", 422)
        self.result = result


def add_item(db: Session, order: Order, spec_code: str, options: dict, person_label: str = "") -> OrderItem:
    if order.state not in ("open", "awaiting_payment"):
        raise OrderError("This order can no longer change.")
    spec = _spec(db, spec_code)
    person = person_label.strip()[:40]
    items = order.items  # load the list first: a lazy load after db.add would autoflush and count the item twice
    item = OrderItem(order_id=order.id, spec_id=spec.id, spec=spec, price_paise=spec.price_paise,
                     options=_options(spec, options), person_label_enc=crypto.encrypt(person) if person else "")
    items.append(item)
    db.add(item)
    _recompute(db, order, "customer")
    db.flush()
    return item


# ---------- uploading ----------
def upload(db: Session, order: Order, item: OrderItem, data: bytes, is_sample: bool, actor: str = "customer",
           upload_key: str | None = None, queue: str = "instant") -> File:
    """Save the original and queue the check. Fast checks (type, size) run now; the rest in a job.

    upload_key: the browser's Idempotency-Key. A retry of an upload that already arrived (same key, same
    bytes) returns the saved original and starts nothing new.
    """
    lock_order(db, order.id)
    if item.order_id != order.id:
        raise OrderError("Item not found.", 404)
    if upload_key and item.upload_key == upload_key:
        same = current_file(db, item, "original")
        if same is not None and same.sha256 == crypto.sha256_hex(data):
            return same
    paid = order.state == "paid"
    if paid and item.state != "needs_customer":
        raise OrderError("This file is already in review.")
    if not paid and order.state not in ("open", "awaiting_payment"):
        raise OrderError("This order can no longer change.")
    if item.state not in ("waiting_file", "needs_customer", "ready"):
        raise OrderError("Wait until the current check finishes.")
    s = get_settings()
    storage = get_storage()
    if storage.usage_fraction() >= s.disk_block_fraction:
        alerts.raise_alert_now("disk", "disk:block", "Disk is over 90% full. New uploads are stopped.")
        raise OrderError("Uploads are paused for a short time. Please try again later.", 503)
    try:
        kind = check_upload(data, item.spec.rules.get("accept", []), s.max_upload_bytes, s.max_pixels)
    except BadFile as e:
        raise OrderError(str(e), 422) from e
    _delete_files(db, item, kinds=("original", "preview", "final"))
    f = File(item_id=item.id, kind="original", storage_key=storage.put(data), mime=MIME[kind],
             sha256=crypto.sha256_hex(data), size_bytes=len(data), is_sample=is_sample,
             delete_after=_unpaid_delete_after(order))
    db.add(f)
    item.reason, item.waiting_for, item.needs_staff_check = "", "nothing", False
    item.upload_key = upload_key
    move_item(db, item, "checking", actor, "file uploaded")
    _sla(item, "check")
    _recompute(db, order, actor)
    db.flush()
    enqueue(db, "process_item", {"item_id": item.id, "order_id": order.id}, queue=queue)
    return f


def _unpaid_delete_after(order: Order):
    return order.created_at + timedelta(hours=get_settings().order_expiry_hours)


def _delete_files(db: Session, item: OrderItem, kinds: tuple[str, ...]) -> int:
    count = 0
    for f in db.scalars(select(File).where(File.item_id == item.id, File.kind.in_(kinds), File.deleted_at.is_(None))):
        delete_file(f)
        count += 1
    return count


def delete_file(f: File) -> None:
    get_storage().delete(f.storage_key)
    f.deleted_at = clock.now()
    f.download_hash = None


# ---------- after the check job ----------
def apply_outcome(db: Session, item_id: str, outcome, timings: dict | None = None) -> None:
    """Save the pipeline result and move the item. Safe to run twice: a second run finds the item moved."""
    item = db.get(OrderItem, item_id)
    order = lock_order(db, item.order_id)
    db.refresh(item)
    if item.state != "checking":
        return
    if timings is not None:
        item.timings = dict(timings)
    item.overlay = dict(outcome.overlay) or None
    from app.models import Check

    run = 1 + len(list(db.scalars(select(Check.run).where(Check.item_id == item.id).distinct())))
    for stage, checks in (("input", outcome.input_checks), ("output", outcome.output_checks)):
        for c in checks:
            db.add(Check(item_id=item.id, stage=stage, rule=c.rule, passed=c.passed, measured=c.measured[:200],
                         message=c.message, run=run))
    original = current_file(db, item, "original")
    storage = get_storage()
    for kind, data, mime in (("preview", outcome.preview, "image/jpeg"),
                             ("final", outcome.output, outcome.output_mime)):
        if data:
            db.add(File(item_id=item.id, kind=kind, storage_key=storage.put(data), mime=mime,
                        sha256=crypto.sha256_hex(data), size_bytes=len(data),
                        is_sample=bool(original and original.is_sample), delete_after=original.delete_after
                        if original else None))
    if outcome.fields or outcome.provider.startswith("rapidocr"):
        db.add(Extraction(item_id=item.id, values_enc=crypto.encrypt_json(outcome.fields),
                          confidence=outcome.confidence, provider=outcome.provider))

    if outcome.delete_now:  # e.g. Aadhaar (rule R10): delete the original at once
        _delete_files(db, item, kinds=("original", "preview", "final"))
    elif outcome.delete_original:  # a payment card photo (rule R13): keep only our masked copy
        _delete_files(db, item, kinds=("original",))
    if not outcome.input_ok:
        item.reason, item.waiting_for = outcome.customer_fix, "file"
        move_item(db, item, "needs_customer", "system", outcome.customer_fix)
        _sla(item, None)
        _recompute(db, order, "system")
        notify.item_failed(db, order, item)
        return

    item.needs_staff_check = outcome.weak or bool(outcome.staff_reason) or not outcome.output_ok
    if outcome.staff_reason or (outcome.output is not None and not outcome.output_ok):
        item.reason = outcome.staff_reason or "An output check failed. Staff will look at it."
    if auto.needs_fields(item.spec) and item.waiting_for != "confirmed":
        item.waiting_for = "fields"
        item.reason = "Check the details we read from your document."
        move_item(db, item, "needs_customer", "system", "fields to confirm")
        _sla(item, None)
        _recompute(db, order, "system")
        notify.fields_needed(db, order, item)
        return
    _to_ready_or_review(db, order, item, "system")


def _to_ready_or_review(db: Session, order: Order, item: OrderItem, actor: str) -> None:
    item.waiting_for = "nothing"
    if order.state == "paid":
        move_item(db, item, "in_review", actor, "back to review")
        _sla(item, "review")
        item.review_started_at = clock.now()
        auto.consider(db, order, item)
    else:
        move_item(db, item, "ready", actor, "checks passed")
        _sla(item, None)
    _recompute(db, order, actor)


def confirm_fields(db: Session, order: Order, item: OrderItem, values: dict, actor: str = "customer") -> None:
    lock_order(db, order.id)
    db.refresh(item)
    if item.state != "needs_customer" or item.waiting_for != "fields":
        raise OrderError("There is nothing to confirm for this file.")
    wanted = item.spec.rules.get("fields", [])
    clean = {k: str(values.get(k, "")).strip()[:60] for k in wanted}
    if any(not v for v in clean.values()):
        raise OrderError("Fill in every field.", 422)
    ocr = latest_extraction(db, item)
    read = crypto.decrypt_json(ocr.values_enc) if ocr else {}
    if read != clean:
        item.needs_staff_check = True  # staff compare the customer's values with the file in review
    db.add(Extraction(item_id=item.id, values_enc=crypto.encrypt_json(clean), confidence=1.0, provider="customer"))
    item.reason = ""
    move_item(db, item, "checking", actor, "fields confirmed")
    item.waiting_for = "confirmed"
    _to_ready_or_review(db, order, item, actor)


def remove_item(db: Session, order: Order, item: OrderItem, actor: str = "customer") -> None:
    lock_order(db, order.id)
    if order.state not in ("open", "awaiting_payment"):
        raise OrderError("After payment, ask for a refund instead.")
    if item.state not in ("waiting_file", "needs_customer", "ready"):
        raise OrderError("Wait until the current check finishes.")
    if len(live_items(order)) <= 1:
        raise OrderError("An order needs at least one file. Delete your files instead.")
    _delete_files(db, item, kinds=("original", "preview", "final"))
    move_item(db, item, "removed", actor, "removed before payment")
    _sla(item, None)
    _recompute(db, order, actor)


def _recompute(db: Session, order: Order, actor: str) -> None:
    """Total from the database. Open the pay button only when every item is ready."""
    items = live_items(order)
    order.total_paise = sum(i.price_paise for i in items)
    all_ready = bool(items) and all(i.state == "ready" for i in items)
    if order.state == "open" and all_ready:
        move_order(db, order, "awaiting_payment", actor, "every item is ready")
        order.awaiting_since = clock.now()
        notify.ready_to_pay(db, order)
    elif order.state == "awaiting_payment" and not all_ready:
        move_order(db, order, "open", actor, "an item changed")
        order.awaiting_since = None
    elif order.state == "paid" and items and all(i.state in ITEM_DONE for i in items):
        move_order(db, order, "complete", actor, "every item delivered or refunded")
        order.completed_at = clock.now()


# ---------- payment ----------
def mark_paid(db: Session, order_id: str, amount_paise: int, currency: str, actor: str) -> bool:
    """Move a paid order forward. Returns False if nothing changed (already paid, or wrong amount)."""
    order = lock_order(db, order_id)
    if order.state in ("paid", "complete", "closed"):
        return False
    if currency != "INR" or amount_paise != order.total_paise:
        alerts.raise_alert(db, "payment_mismatch", f"paymismatch:{order.id}",
                           f"Order {order.code}: paid {amount_paise} {currency}, expected {order.total_paise} INR. "
                           "Not moved. Check in Razorpay.", order.id)
        return False
    late = order.state == "expired"
    move_order(db, order, "paid", actor, "late payment" if late else "payment captured")
    order.paid_at = clock.now()
    for item in live_items(order):
        if item.state != "ready":
            continue
        # Deleted at expiry: ask again, no second payment. A card photo has no original by design (rule R13),
        # so its masked final file is what counts.
        if current_file(db, item, "original") is None and current_file(db, item, "final") is None:
            item.reason, item.waiting_for = "Your earlier upload was deleted when the order expired.", "file"
            move_item(db, item, "needs_customer", actor, "file gone after expiry")
            notify.needs_new_upload(db, order, item)
            continue
        for f in db.scalars(select(File).where(File.item_id == item.id, File.deleted_at.is_(None))):
            f.delete_after = None  # kept until 7 days after delivery
        move_item(db, item, "in_review", actor, "order is paid")
        _sla(item, "review")
        item.review_started_at = clock.now()
        auto.consider(db, order, item)
    notify.paid(db, order)
    return True


# ---------- ops actions ----------
def _review_item(db: Session, item_id: str) -> tuple[Order, OrderItem]:
    item = db.get(OrderItem, item_id)
    if item is None:
        raise OrderError("Item not found.", 404)
    order = lock_order(db, item.order_id)
    db.refresh(item)
    return order, item


def claim(db: Session, item_id: str, user_id: str) -> None:
    """Two staff cannot work on the same item at once. A claim ends after 5 minutes."""
    order, item = _review_item(db, item_id)
    fresh = item.claimed_at and item.claimed_at > clock.now() - timedelta(minutes=5)
    if item.claimed_by and item.claimed_by != user_id and fresh:
        raise OrderError("Another staff member is working on this item.")
    item.claimed_by, item.claimed_at = user_id, clock.now()


def _must_hold(item: OrderItem, user_id: str) -> None:
    fresh = item.claimed_at and item.claimed_at > clock.now() - timedelta(minutes=5)
    if item.claimed_by and item.claimed_by != user_id and fresh:
        raise OrderError("Another staff member is working on this item.")


def approve(db: Session, item_id: str, user_id: str) -> None:
    order, item = _review_item(db, item_id)
    _must_hold(item, user_id)
    if item.state != "in_review":
        raise OrderError(f"Only items in review can be approved (this one is {item.state}).")
    final = current_file(db, item, "final")
    from app.models import Check

    last_run = db.scalar(select(Check.run).where(Check.item_id == item.id).order_by(Check.run.desc()).limit(1))
    failed = db.scalar(select(Check).where(Check.item_id == item.id, Check.run == last_run,
                                           Check.passed.is_(False)).limit(1))
    if final is None or failed is not None:
        raise OrderError("This item has no file that passed every check. Ask for a new file, redo, or refund.")
    db.add(Decision(item_id=item.id, action="approve", by_user=user_id))
    approve_now(db, order, item, f"ops:{user_id}")


def approve_now(db: Session, order: Order, item: OrderItem, actor: str) -> None:
    """The one approve path, for staff (after the checks above) and auto-approve (after app.orders.auto.judge)."""
    move_item(db, item, "approved", actor, "approved" if actor != "auto" else "auto-approved")
    _sla(item, None)
    item.claimed_by = None
    enqueue(db, "deliver_item", {"item_id": item.id, "order_id": order.id})


def reject(db: Session, item_id: str, user_id: str, reason: str) -> None:
    order, item = _review_item(db, item_id)
    _must_hold(item, user_id)
    reason = reason.strip()
    if not reason:
        raise OrderError("Give a reason the customer can act on.", 422)
    if item.state != "in_review":
        raise OrderError("Only items in review can be sent back.")
    db.add(Decision(item_id=item.id, action="reject", by_user=user_id, reason=reason[:500]))
    item.reason, item.waiting_for, item.claimed_by = reason[:500], "file", None
    move_item(db, item, "needs_customer", f"ops:{user_id}", "staff asked for a new file")
    _sla(item, None)
    notify.needs_new_upload(db, order, item)


def redo(db: Session, item_id: str, user_id: str) -> None:
    order, item = _review_item(db, item_id)
    _must_hold(item, user_id)
    if item.state != "in_review" or current_file(db, item, "original") is None:
        raise OrderError("Only an item in review with its original file can be done again.")
    db.add(Decision(item_id=item.id, action="redo", by_user=user_id))
    _delete_files(db, item, kinds=("preview", "final"))
    item.waiting_for = "confirmed" if auto.needs_fields(item.spec) else "nothing"
    move_item(db, item, "checking", f"ops:{user_id}", "redo")
    _sla(item, "check")
    enqueue(db, "process_item", {"item_id": item.id, "order_id": order.id})


def refund(db: Session, item_id: str, user_id: str, reason: str) -> None:
    from app.models import Payment, Refund
    from app.payments.provider import get_payments

    order, item = _review_item(db, item_id)
    if order.state != "paid" or item.state not in ("in_review", "approved", "needs_customer"):
        raise OrderError("Only a paid item that is not delivered can be refunded.")
    payment = db.scalar(select(Payment).where(Payment.order_id == order.id, Payment.state == "captured"))
    if payment is None or not payment.provider_payment_id:
        raise OrderError("No captured payment found for this order.")
    refund_id = get_payments().refund(payment.provider_payment_id, item.price_paise)
    db.add(Refund(item_id=item.id, payment_id=payment.id, provider_refund_id=refund_id, amount_paise=item.price_paise))
    db.add(Decision(item_id=item.id, action="refund", by_user=user_id, reason=reason[:500]))
    move_item(db, item, "refunded", f"ops:{user_id}", reason or "refund")
    _sla(item, None)
    _delete_files(db, item, kinds=("original", "preview", "final"))
    notify.refunded(db, order, item)
    _recompute(db, order, f"ops:{user_id}")


# ---------- delivery ----------
def deliver(db: Session, item_id: str) -> None:
    item = db.get(OrderItem, item_id)
    order = lock_order(db, item.order_id)
    db.refresh(item)
    if item.state != "approved":
        return  # already delivered (job ran twice) or refunded
    final = current_file(db, item, "final")
    if final is None:
        raise RuntimeError("approved item has no final file")
    token = crypto.new_token(32)
    keep = timedelta(days=get_settings().file_keep_days)
    final.download_hash = crypto.keyed_hash(token)
    final.download_expires_at = clock.now() + keep
    for f in db.scalars(select(File).where(File.item_id == item.id, File.deleted_at.is_(None))):
        f.delete_after = clock.now() + keep
    item.delivered_at = clock.now()
    move_item(db, item, "delivered", "system", "link sent")
    notify.delivered(db, order, item, download_link(token), final.id)
    _recompute(db, order, "system")
    if order.state == "complete":
        token = make_zip(db, order)
        if token:
            notify.zip_ready(db, order, download_link(token))


# ---------- ZIP result (V2): one private link for a family or bulk order ----------
def _safe(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9-]+", "-", text).strip("-")[:30]


def zip_name(n: int, item: OrderItem, mime: str) -> str:
    """'01_Asha_in_passport_photo.jpg': the number keeps the order of the page, the name says whose it is."""
    ext = {"image/jpeg": "jpg", "image/png": "png", "application/pdf": "pdf"}.get(mime, "bin")
    person = _safe(label(item))
    return f"{n:02d}_{person + '_' if person else ''}{item.spec.code}.{ext}"


def current_zip(db: Session, order: Order) -> File | None:
    return db.scalar(select(File).where(File.order_id == order.id, File.kind == "zip", File.deleted_at.is_(None))
                     .order_by(File.created_at.desc()).limit(1))


def make_zip(db: Session, order: Order) -> str | None:
    """Every delivered file of the order in one ZIP, once the order is complete. Needs two files or more.

    Returns the private link token, or None if there is nothing to zip (or the ZIP was already made)."""
    if current_zip(db, order) is not None:
        return None
    finals = []
    for n, item in enumerate(live_items(order), start=1):
        f = current_file(db, item, "final") if item.state == "delivered" else None
        if f is not None and f.download_expires_at and f.download_expires_at > clock.now():
            finals.append((n, item, f))
    if len(finals) < 2:
        return None
    storage = get_storage()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:  # JPEG and PDF are compressed already
        for n, item, f in finals:
            z.writestr(zip_name(n, item, f.mime), storage.get(f.storage_key))
    data = buf.getvalue()
    token = crypto.new_token(32)
    ends = min(f.download_expires_at for _, _, f in finals)  # never longer than the files inside
    db.add(File(order_id=order.id, kind="zip", storage_key=storage.put(data), mime="application/zip",
                sha256=crypto.sha256_hex(data), size_bytes=len(data),
                is_sample=all(f.is_sample for _, _, f in finals), delete_after=ends,
                download_hash=crypto.keyed_hash(token), download_expires_at=ends))
    note(db, order.id, None, order.state, "system", f"ZIP of {len(finals)} files made")
    return token


def download_link(token: str) -> str:
    return f"{get_settings().public_url}/api/d/{token}"


def resend_link(db: Session, order: Order, item: OrderItem) -> str | None:
    """A new link replaces the old one. Same end date: the 7 days count from delivery."""
    final = current_file(db, item, "final")
    if item.state != "delivered" or final is None or final.download_expires_at is None:
        return None
    if final.download_expires_at < clock.now():
        return None
    token = crypto.new_token(32)
    final.download_hash = crypto.keyed_hash(token)
    note(db, order.id, item.id, item.state, "system", "download link sent again")
    return download_link(token)


def file_for_download(db: Session, token: str) -> File | None:
    f = db.scalar(select(File).where(File.download_hash == crypto.keyed_hash(token), File.deleted_at.is_(None)))
    if f is None or f.download_expires_at is None or f.download_expires_at < clock.now():
        return None
    return f


def delete_my_files(db: Session, order: Order) -> int:
    """The customer deletes every file now. Unpaid items go back to needing a file."""
    lock_order(db, order.id)
    if order.state == "paid":
        raise OrderError("Your order is being worked on. Wait for delivery, then delete, or ask staff.")
    if order.state in ("open", "awaiting_payment") and any(i.state == "checking" for i in order.items):
        raise OrderError("Wait until the current check finishes.")
    count = 0
    for z in db.scalars(select(File).where(File.order_id == order.id, File.deleted_at.is_(None))):
        delete_file(z)
        count += 1
    for item in order.items:
        removed = _delete_files(db, item, kinds=("original", "preview", "final"))
        count += removed
        if not removed:
            continue
        if order.state in ("open", "awaiting_payment") and item.state in ("ready", "needs_customer"):
            item.reason, item.waiting_for = "You deleted your file. Upload it again to go on.", "file"
            if item.state == "ready":
                move_item(db, item, "needs_customer", "customer", "customer deleted files")
            else:
                note(db, order.id, item.id, item.state, "customer", "customer deleted files")
        else:
            note(db, order.id, item.id, item.state, "customer", "customer deleted files")
    if order.state in ("open", "awaiting_payment"):
        _recompute(db, order, "customer")
    return count
