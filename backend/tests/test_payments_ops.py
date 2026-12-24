"""Payment safety (rule R9, plan 7.5) and the ops dashboard rules (plan 7.7, 10)."""
import json
from datetime import timedelta

from sqlalchemy import select

from app.core import clock, crypto
from app.core.config import get_settings
from app.core.db import session_scope
from app.jobs.queue import drain
from app.jobs.scheduler import expire_unpaid
from app.models import Alert, Order, Payment
from app.payments import service as payments
from app.payments.provider import get_payments
from tests.conftest import SAMPLES


def _event(provider_order_id: str, amount: int, event="payment.captured", pid="pay_t1", currency="INR") -> bytes:
    return json.dumps({"event": event, "payload": {"payment": {"entity": {
        "id": pid, "order_id": provider_order_id, "amount": amount, "currency": currency}}}}).encode()


def _post(client, body: bytes, event_id: str, secret: str | None = None):
    sig = crypto.hmac_sha256_hex(secret or get_settings().razorpay_webhook_secret, body)
    return client.post("/api/webhooks/razorpay", content=body,
                       headers={"x-razorpay-signature": sig, "x-razorpay-event-id": event_id})


def _ready(web):
    o = web()
    o.sample("photo_good")
    checkout = o.c.post(f"/api/orders/{o.id}/pay", headers=o.h).json()
    return o, checkout["order_id"]


# ---------------- payments ----------------
def test_bad_signature_is_refused_and_alerts(client, web):
    o, rzp = _ready(web)
    r = _post(client, _event(rzp, 4900), "evt_1", secret="wrong")
    assert r.status_code == 400
    with session_scope() as db:
        assert db.scalar(select(Alert).where(Alert.type == "webhook_signature")) is not None
        assert db.get(Order, o.id).state == "awaiting_payment"


def test_same_event_twice_moves_the_order_once(client, web):
    o, rzp = _ready(web)
    body = _event(rzp, 4900)
    assert _post(client, body, "evt_same").json()["status"] == "queued"
    assert _post(client, body, "evt_same").json()["status"] == "duplicate"
    drain()
    assert o.get()["state"] == "paid"
    assert _post(client, _event(rzp, 4900), "evt_other").json()["status"] == "queued"  # same payment, new id
    drain()
    assert o.get()["state"] == "paid" and o.item()["state"] == "in_review"


def test_wrong_amount_does_not_mark_paid(client, web):
    o, rzp = _ready(web)
    _post(client, _event(rzp, 100), "evt_low")
    drain()
    assert o.get()["state"] == "awaiting_payment"
    with session_scope() as db:
        assert db.scalar(select(Alert).where(Alert.type == "payment_mismatch")) is not None


def test_failed_payment_can_be_tried_again(web):
    o, _ = _ready(web)
    o.pay("fail")
    assert o.get()["state"] == "awaiting_payment"
    o.pay("pay")
    assert o.get()["state"] == "paid"


def test_failed_event_after_success_changes_nothing(client, web):
    o, rzp = _ready(web)
    _post(client, _event(rzp, 4900), "evt_ok")
    _post(client, _event(rzp, 4900, event="payment.failed", pid="pay_t2"), "evt_fail_late")
    drain()
    assert o.get()["state"] == "paid"


def test_late_payment_after_expiry_reopens_and_asks_for_a_new_file(client, web):
    o, rzp = _ready(web)
    clock.freeze(clock.now() + timedelta(hours=25))
    with session_scope() as db:
        assert expire_unpaid(db) == 1
    assert o.get()["state"] == "expired"
    _post(client, _event(rzp, 4900), "evt_late")
    drain()
    view = o.get()
    assert view["state"] == "paid" and view["items"][0]["state"] == "needs_customer"
    assert o.sample("photo_good")["state"] == "in_review", "a new upload goes to review with no second payment"


def test_reconcile_finds_a_missed_webhook(web):
    o, rzp = _ready(web)
    with session_scope() as db:
        get_payments().record(db, rzp, "pay_missed", "captured", 4900)
    clock.freeze(clock.now() + timedelta(minutes=5))
    with session_scope() as db:
        assert payments.reconcile(db) == 1
    assert o.get()["state"] == "paid"


def test_pay_reuses_the_provider_order(web):
    o, rzp = _ready(web)
    again = o.c.post(f"/api/orders/{o.id}/pay", headers=o.h).json()
    assert again["order_id"] == rzp
    with session_scope() as db:
        assert len(list(db.scalars(select(Payment).where(Payment.order_id == o.id)))) == 1


# ---------------- ops ----------------
def _paid(web, sample="photo_good"):
    o = web()
    o.sample(sample)
    o.pay()
    return o, o.item()["id"]


def test_wrong_password_and_login_limit(client, ops):
    ops("operator", "op@example.com")
    for _ in range(5):
        assert client.post("/api/ops/login", json={"email": "op@example.com", "password": "bad"}).status_code == 401
    r = client.post("/api/ops/login", json={"email": "op@example.com", "password": "a-long-password-1"})
    assert r.status_code == 429


def test_ops_routes_need_login(client):
    assert client.get("/api/ops/queue").status_code == 401


def test_actions_need_the_csrf_header(web, ops):
    _, item_id = _paid(web)
    staff = ops("operator")
    assert staff.c.post(f"/api/ops/items/{item_id}/approve").status_code == 403
    assert staff.post(f"/items/{item_id}/approve").status_code == 200


def test_queue_is_sorted_by_deadline(web, ops):
    first, _ = _paid(web)
    clock.freeze(clock.now() + timedelta(minutes=1))
    second, _ = _paid(web)
    rows = ops("operator").get("/queue").json()
    assert [r["order_id"] for r in rows] == [first.id, second.id]


def test_demo_role_sees_only_sample_orders(client, web, ops):
    _, sample_item = _paid(web)
    visitor = web()
    visitor.upload((SAMPLES / "photo_good.jpg").read_bytes())  # a visitor's own upload: not a sample
    drain()
    visitor.pay()
    visitor_item = visitor.item()["id"]
    demo = ops("demo")
    ids = {r["item_id"] for r in demo.get("/queue").json()}
    assert sample_item in ids and visitor_item not in ids
    assert demo.get(f"/items/{visitor_item}").status_code == 404
    assert demo.post(f"/items/{visitor_item}/approve").status_code == 404
    assert demo.post(f"/items/{sample_item}/approve").status_code == 200
    assert ops("operator").get(f"/items/{visitor_item}").status_code == 200


def test_item_detail_has_original_output_checks_and_history(web, ops):
    _, item_id = _paid(web)
    d = ops("operator").get(f"/items/{item_id}").json()
    kinds = {f["kind"] for f in d["files"]}
    assert {"original", "preview", "final"} <= kinds
    assert d["checks"] and d["events"]
    f = next(f for f in d["files"] if f["kind"] == "final")
    assert ops("admin").c.get(f["url"]).status_code == 200


def test_approve_is_refused_when_an_output_check_failed(web, ops):
    _, item_id = _paid(web)
    from app.models import Check

    with session_scope() as db:
        c = db.scalar(select(Check).where(Check.item_id == item_id, Check.stage == "output").limit(1))
        c.passed = False
    r = ops("operator").post(f"/items/{item_id}/approve")
    assert r.status_code == 409 and "passed every check" in r.json()["detail"]


def test_reject_needs_a_reason_and_a_new_file_needs_no_second_payment(web, ops):
    o, item_id = _paid(web)
    staff = ops("operator")
    assert staff.post(f"/items/{item_id}/reject", {"reason": " "}).status_code == 422
    assert staff.post(f"/items/{item_id}/reject", {"reason": "Ears are hidden. Take a new photo."}).status_code == 200
    item = o.item()
    assert item["state"] == "needs_customer" and "Ears" in item["reason"]
    assert o.sample("photo_good")["state"] == "in_review"
    with session_scope() as db:
        assert len(list(db.scalars(select(Payment).where(Payment.order_id == o.id)))) == 1


def test_redo_runs_the_pipeline_again(web, ops):
    o, item_id = _paid(web)
    assert ops("operator").post(f"/items/{item_id}/redo").status_code == 200
    assert o.item()["state"] == "checking"
    drain()
    assert o.item()["state"] == "in_review"


def test_two_staff_cannot_work_on_one_item(web, ops):
    _, item_id = _paid(web)
    a, b = ops("operator", "a@example.com"), ops("operator", "b@example.com")
    assert a.post(f"/items/{item_id}/claim").status_code == 200
    assert b.post(f"/items/{item_id}/claim").status_code == 409
    assert b.post(f"/items/{item_id}/approve").status_code == 409
    clock.freeze(clock.now() + timedelta(minutes=6))
    assert b.post(f"/items/{item_id}/approve").status_code == 200


def test_refund_is_admin_only_and_for_one_item(web, ops):
    o = web()
    o.add("in_passport_photo")
    o.sample("photo_good", 0)
    o.sample("photo_good", 1)
    o.pay()
    first, second = (i["id"] for i in o.get()["items"])
    assert ops("operator").post(f"/items/{first}/refund", {"reason": "x"}).status_code == 403
    admin = ops("admin")
    assert admin.post(f"/items/{first}/refund", {"reason": "cannot fix"}).status_code == 200
    assert admin.post(f"/items/{second}/approve").status_code == 200
    drain()
    view = o.get()
    assert [i["state"] for i in view["items"]] == ["refunded", "delivered"] and view["state"] == "complete"
    assert get_payments().refunds[-1][1] == 4900


def test_failed_jobs_can_be_retried_by_admin(web, ops):
    from app.models import Job

    with session_scope() as db:
        db.add(Job(queue="media", kind="deliver_item", payload={"item_id": "none"}, status="failed", attempts=5,
                   last_error="boom", finished_at=clock.now()))
    admin = ops("admin")
    rows = admin.get("/jobs/failed").json()
    assert rows and rows[0]["error"] == "boom"
    assert ops("operator").get("/jobs/failed").status_code == 403
    assert admin.post(f"/jobs/{rows[0]['id']}/retry").status_code == 200


def test_admin_can_verify_a_spec_and_it_becomes_sellable(client, ops):
    admin = ops("admin")
    spec = next(s for s in admin.get("/specs").json() if s["code"] == "us_visa_photo")
    assert not spec["sellable"]
    assert ops("operator").post(f"/specs/{spec['id']}/status", {"status": "verified"}).status_code == 403
    r = admin.post(f"/specs/{spec['id']}/status", {"status": "verified", "checked_on": "2026-12-24"})
    assert r.json()["sellable"]
    assert "us_visa_photo" in {s["code"] for s in client.get("/api/specs").json()}
