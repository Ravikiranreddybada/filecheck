"""Time-based triggers (plan 8.3). Every task reads app.core.clock, so tests move time with clock.freeze().

run_due() runs what is due and records the last run in settings_kv; the scheduler process calls it each minute.
"""
import logging
import time
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import alerts, clock, ratelimit
from app.core.config import get_settings
from app.core.db import session_scope
from app.core.storage import get_storage
from app.jobs.queue import requeue_stuck
from app.models import Alert, File, KeyValue, Order, OrderItem, Spec, WebhookEvent
from app.orders import notify, service
from app.orders.states import lock_order, move_order

log = logging.getLogger("scheduler")
EVERY = {"minute": timedelta(minutes=1), "five": timedelta(minutes=5), "daily": timedelta(days=1)}


# ---------- every minute ----------
def check_sla(db: Session) -> int:
    """Warn at 70% of the step's time, alert at 100%. Solve the alert when the item leaves the step."""
    s = get_settings()
    now = clock.now()
    raised = 0
    for item in db.scalars(select(OrderItem).where(OrderItem.sla_deadline.is_not(None))):
        total = (item.sla_deadline - item.sla_started).total_seconds() or 1
        used = (now - item.sla_started).total_seconds() / total
        order = db.get(Order, item.order_id)
        where = f"Order {order.code}, {item.spec.name}, step {item.sla_step}"
        if used >= 1 and alerts.raise_alert(db, "sla_late", f"sla_late:{item.id}:{item.sla_step}",
                                            f"LATE: {where}. Deadline was {item.sla_deadline:%H:%M:%S}.", order.id):
            raised += 1
        elif s.sla_warn_fraction <= used < 1 and alerts.raise_alert(
                db, "sla_warn", f"sla_warn:{item.id}:{item.sla_step}",
                f"Warning: {where} has used {used:.0%} of its time.", order.id):
            raised += 1
    for a in db.scalars(select(Alert).where(Alert.solved_at.is_(None), Alert.type.in_(("sla_late", "sla_warn")))):
        _, item_id, step = a.key.split(":", 2)
        item = db.get(OrderItem, item_id)
        if item is None or item.sla_step != step:
            a.solved_at = now
    return raised


def remind_unpaid(db: Session) -> int:
    cutoff = clock.now() - timedelta(minutes=get_settings().payment_reminder_minutes)
    sent = 0
    for order in db.scalars(select(Order).where(Order.state == "awaiting_payment", Order.awaiting_since < cutoff,
                                                Order.reminder_sent_at.is_(None))):
        order.reminder_sent_at = clock.now()
        notify.reminder(db, order)
        sent += 1
    return sent


def expire_unpaid(db: Session) -> int:
    """24 hours unpaid: the order expires and its files are deleted. A late payment can still open it."""
    cutoff = clock.now() - timedelta(hours=get_settings().order_expiry_hours)
    ids = list(db.scalars(select(Order.id).where(Order.state.in_(("open", "awaiting_payment")),
                                                 Order.created_at < cutoff)))
    for order_id in ids:
        order = lock_order(db, order_id)
        if order.state not in ("open", "awaiting_payment"):
            continue
        for item in order.items:
            service._delete_files(db, item, kinds=("original", "preview", "final"))
        move_order(db, order, "expired", "system", "24 hours unpaid; files deleted")
    return len(ids)


def delete_due_files(db: Session) -> int:
    count = 0
    for f in db.scalars(select(File).where(File.deleted_at.is_(None), File.delete_after < clock.now()).limit(500)):
        service.delete_file(f)
        count += 1
    return count


def minute(db: Session) -> None:
    check_sla(db)
    stuck = requeue_stuck(db)
    if stuck:
        alerts.raise_alert(db, "stuck", f"stuck:{clock.now():%Y%m%d%H%M}", f"{stuck} stuck job(s) were queued again.")
    remind_unpaid(db)
    expire_unpaid(db)
    delete_due_files(db)
    alerts.send_pending(db)


# ---------- every 5 minutes ----------
def five(db: Session) -> None:
    from app.payments import service as payments

    payments.reconcile(db)
    ratelimit.drop_ended()


# ---------- daily ----------
def close_old_orders(db: Session) -> int:
    cutoff = clock.now() - timedelta(days=get_settings().file_keep_days)
    n = 0
    for order in db.scalars(select(Order).where(Order.state == "complete", Order.completed_at < cutoff)):
        live = db.scalar(select(func.count()).select_from(File).join(OrderItem, OrderItem.id == File.item_id)
                         .where(OrderItem.order_id == order.id, File.deleted_at.is_(None)))
        if not live:
            move_order(db, order, "closed", "system", "files deleted after 7 days")
            n += 1
    return n


def drop_old_webhook_bodies(db: Session) -> int:
    cutoff = clock.now() - timedelta(days=7)
    rows = list(db.scalars(select(WebhookEvent).where(WebhookEvent.received_at < cutoff,
                                                      WebhookEvent.body_enc.is_not(None))))
    for ev in rows:
        ev.body_enc = None
    return len(rows)


def check_token_end(db: Session) -> None:
    """Rule R7: the WhatsApp token lasts 60 days. Alert 7 days before it ends."""
    end = get_settings().whatsapp_token_expires_on
    if not end:
        return
    days = (date.fromisoformat(end) - clock.now().date()).days
    if days <= 7:
        alerts.raise_alert(db, "token", f"watoken:{end}", f"The WhatsApp token ends in {days} day(s) ({end}).")


def check_disk(db: Session) -> None:
    used = get_storage().usage_fraction()
    if used >= get_settings().disk_warn_fraction:
        alerts.raise_alert(db, "disk", "disk:warn", f"Disk is {used:.0%} full. Uploads stop at 90%.")
    else:
        alerts.solve(db, "disk:warn")
        alerts.solve(db, "disk:block")


def check_backup(db: Session) -> None:
    kv = db.get(KeyValue, "backup:last")
    last = datetime.fromisoformat(kv.value) if kv else None
    if last is None or last < clock.now() - timedelta(hours=26):
        alerts.raise_alert(db, "backup", f"backup:{clock.now():%Y%m%d}",
                           "No database backup in the last 26 hours. Run infra/backup.sh and check its log.")


def check_spec_sources(db: Session) -> None:
    """Every 90 days, ask staff to open each spec's official page again."""
    cutoff = (clock.now() - timedelta(days=90)).date().isoformat()
    for spec in db.scalars(select(Spec).where(Spec.is_current.is_(True), Spec.checked_on < cutoff)):
        alerts.raise_alert(db, "spec_recheck", f"spec:{spec.code}:{spec.checked_on}",
                           f"Check the source for '{spec.name}' again (last checked {spec.checked_on or 'never'}): "
                           f"{spec.source_url}")


def report(db: Session) -> str:
    """The daily SLA report to Telegram (plan 3.2). The same numbers, per item, are in the ops CSV."""
    from app.ops.analytics import report_text

    text = report_text(db)
    a = alerts.raise_alert(db, "report", f"report:{clock.now():%Y%m%d}", text)
    if a:
        a.solved_at = clock.now()  # information only; still sent once
    return text


def daily(db: Session) -> None:
    close_old_orders(db)
    drop_old_webhook_bodies(db)
    check_token_end(db)
    check_disk(db)
    check_backup(db)
    check_spec_sources(db)
    report(db)


TASKS = {"minute": minute, "five": five, "daily": daily}


def run_due(db: Session) -> list[str]:
    ran = []
    now = clock.now()
    for name, every in EVERY.items():
        kv = db.get(KeyValue, f"sched:{name}")
        last = datetime.fromisoformat(kv.value) if kv else None
        if last is not None and now - last < every:
            continue
        TASKS[name](db)
        if kv:
            kv.value = now.isoformat()
        else:
            db.add(KeyValue(key=f"sched:{name}", value=now.isoformat()))
        ran.append(name)
    return ran


def run_forever() -> None:
    log.info("scheduler started")
    while True:
        try:
            with session_scope() as db:
                run_due(db)
        except Exception:  # noqa: BLE001 - keep the scheduler alive; the error is in the log
            log.exception("scheduler run failed")
        time.sleep(20)
