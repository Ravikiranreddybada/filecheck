"""Time-based triggers with a fake clock (plan 8.3), retries and failure handling (plan 8.1), alerts (8.4)."""
from datetime import timedelta

from sqlalchemy import select

from app.core import alerts, clock
from app.core.db import session_scope
from app.jobs import queue, scheduler
from app.jobs.queue import drain, enqueue, handler, run_one
from app.models import Alert, File, Job, KeyValue, Order


def _open_alerts(type_: str) -> list[Alert]:
    with session_scope() as db:
        return list(db.scalars(select(Alert).where(Alert.type == type_, Alert.solved_at.is_(None))))


def _paid(web):
    o = web()
    o.sample("photo_good")
    o.pay()
    return o


def test_review_sla_warns_at_70_percent_then_alerts_late(web, alerts_sent):
    o = _paid(web)
    start = clock.now()
    clock.freeze(start + timedelta(minutes=22))  # 73% of 30 minutes
    with session_scope() as db:
        scheduler.check_sla(db)
        alerts.send_pending(db)
    assert len(_open_alerts("sla_warn")) == 1
    clock.freeze(start + timedelta(minutes=31))
    with session_scope() as db:
        scheduler.check_sla(db)
        scheduler.check_sla(db)  # no repeat for the same open alert
        alerts.send_pending(db)
    assert len(_open_alerts("sla_late")) == 1
    assert any("LATE" in t and o.code in t for t in alerts_sent.sent)


def test_sla_alert_is_solved_when_the_item_moves_on(web, ops):
    o = _paid(web)
    clock.freeze(clock.now() + timedelta(minutes=31))
    with session_scope() as db:
        scheduler.check_sla(db)
    ops("operator").post(f"/items/{o.item()['id']}/approve")
    with session_scope() as db:
        scheduler.check_sla(db)
    assert _open_alerts("sla_late") == []


def test_sla_clock_stops_while_waiting_for_the_customer(web):
    o = web()
    o.sample("photo_blurry")
    clock.freeze(clock.now() + timedelta(hours=2))
    with session_scope() as db:
        scheduler.check_sla(db)
    assert _open_alerts("sla_late") == []
    assert o.item()["state"] == "needs_customer"


def test_one_reminder_after_30_minutes_unpaid(web):
    o = web()
    o.sample("photo_good")
    clock.freeze(clock.now() + timedelta(minutes=31))
    with session_scope() as db:
        assert scheduler.remind_unpaid(db) == 1
        assert scheduler.remind_unpaid(db) == 0


def test_unpaid_order_expires_at_24_hours_and_files_are_deleted(web):
    o = web()
    item = o.sample("photo_good")
    clock.freeze(clock.now() + timedelta(hours=23))
    with session_scope() as db:
        assert scheduler.expire_unpaid(db) == 0
    clock.freeze(clock.now() + timedelta(hours=2))
    with session_scope() as db:
        assert scheduler.expire_unpaid(db) == 1
        assert all(f.deleted_at for f in db.scalars(select(File).where(File.item_id == item["id"])))
    assert o.get()["state"] == "expired"


def test_delivered_files_are_deleted_after_7_days_and_the_link_ends(client, web, ops):
    o = _paid(web)
    item_id = o.item()["id"]
    ops("operator").post(f"/items/{item_id}/approve")
    drain()
    assert client.get(f"/api/orders/{o.id}/items/{item_id}/download", headers=o.h).status_code == 200
    clock.freeze(clock.now() + timedelta(days=7, minutes=1))
    assert client.get(f"/api/orders/{o.id}/items/{item_id}/download", headers=o.h).status_code == 404
    with session_scope() as db:
        assert scheduler.delete_due_files(db) >= 3
        assert scheduler.close_old_orders(db) == 1
        assert db.get(Order, o.id).state == "closed"


def test_failed_job_retries_with_longer_waits_then_alerts(alerts_sent):
    calls = []

    @handler("always_fails_test")
    def boom(db, p):
        calls.append(1)
        raise RuntimeError("disk on fire")

    with session_scope() as db:
        enqueue(db, "always_fails_test", {"order_id": None}, max_attempts=3)
    t = clock.now()
    for n in range(3):
        clock.freeze(t + timedelta(hours=n + 1))
        assert run_one("media")
    with session_scope() as db:
        job = db.scalar(select(Job).where(Job.kind == "always_fails_test"))
        assert job.status == "failed" and job.attempts == 3 and "disk on fire" in job.last_error
        alerts.send_pending(db)
    assert len(calls) == 3
    assert any("always_fails_test" in t for t in alerts_sent.sent)
    assert queue.backoff(1) < queue.backoff(2) < queue.backoff(3)


def test_stuck_job_is_found_and_runs_again(web):
    o = web()
    o.sample("photo_good", run=False)
    with session_scope() as db:  # a worker took the job and died
        job = db.scalar(select(Job).where(Job.kind == "process_item"))
        job.status, job.locked_at, job.attempts = "running", clock.now(), 1
    assert drain() == 0
    clock.freeze(clock.now() + timedelta(minutes=11))
    with session_scope() as db:
        scheduler.minute(db)
    drain()
    assert o.item()["state"] == "ready", "the order still finishes after a worker stops"


def test_a_job_that_keeps_killing_the_worker_is_given_up(web):
    o = web()
    o.sample("photo_good", run=False)
    with session_scope() as db:  # the last allowed attempt also died, as an out-of-memory kill does
        job = db.scalar(select(Job).where(Job.kind == "process_item"))
        job.status, job.locked_at, job.attempts = "running", clock.now(), job.max_attempts
    clock.freeze(clock.now() + timedelta(minutes=11))
    with session_scope() as db:
        scheduler.minute(db)
    assert drain() == 0
    with session_scope() as db:
        assert db.scalar(select(Job).where(Job.kind == "process_item")).status == "failed"


def test_process_job_is_safe_to_run_twice(web):
    o = web()
    o.sample("photo_good", run=False)
    with session_scope() as db:
        payload = db.scalar(select(Job).where(Job.kind == "process_item")).payload
        enqueue(db, "process_item", payload)  # the same job again
    drain()
    assert o.item()["state"] == "ready"
    with session_scope() as db:
        assert len(list(db.scalars(select(File).where(File.kind == "final", File.deleted_at.is_(None))))) == 1


def test_whatsapp_token_end_warning(monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "whatsapp_token_expires_on",
                        (clock.now() + timedelta(days=6)).date().isoformat())
    with session_scope() as db:
        scheduler.check_token_end(db)
    assert len(_open_alerts("token")) == 1


def test_missing_backup_alerts_and_a_fresh_one_does_not():
    with session_scope() as db:
        scheduler.check_backup(db)
    assert len(_open_alerts("backup")) == 1
    with session_scope() as db:
        for a in db.scalars(select(Alert)):
            a.solved_at = clock.now()
        db.add(KeyValue(key="backup:last", value=clock.now().isoformat()))
    with session_scope() as db:
        scheduler.check_backup(db)
    assert _open_alerts("backup") == []


def test_disk_full_blocks_uploads(web, monkeypatch):
    from app.core.storage import get_storage

    monkeypatch.setattr(get_storage(), "usage_fraction", lambda: 0.95)
    o = web()
    item_id = o.get()["items"][0]["id"]
    r = o.c.post(f"/api/orders/{o.id}/items/{item_id}/sample/photo_good", headers=o.h)
    assert r.status_code == 503
    assert len(_open_alerts("disk")) == 1


def test_spec_recheck_after_90_days():
    clock.freeze(clock.now() + timedelta(days=120))
    with session_scope() as db:
        scheduler.check_spec_sources(db)
    assert len(_open_alerts("spec_recheck")) >= 1


def test_scheduler_runs_each_task_when_due():
    with session_scope() as db:
        assert scheduler.run_due(db) == ["minute", "five", "daily"]
    with session_scope() as db:
        assert scheduler.run_due(db) == []
    clock.freeze(clock.now() + timedelta(minutes=6))
    with session_scope() as db:
        assert scheduler.run_due(db) == ["minute", "five"]


def test_staff_offline_message_after_30_minutes(web):
    o = _paid(web)
    assert o.item()["staff_offline"] is False
    clock.freeze(clock.now() + timedelta(minutes=31))
    assert o.item()["staff_offline"] is True
