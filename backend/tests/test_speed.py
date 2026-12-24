"""docs/plan-ui-speed.md: step timings, browser-shrink rules, the fast server path, live updates, scale."""
import pytest
from sqlalchemy import select

from app.core.db import session_scope
from app.jobs.queue import drain
from app.media import bench, timing
from app.models import OrderItem

# ---------- phase 1: measure ----------


def test_timing_steps_add_up_and_cost_nothing_outside_a_run():
    with timing.step("decode"):  # no run open: must not fail or record
        pass
    with timing.run() as ms:
        for _ in range(2):
            with timing.step("decode"):
                pass
        timing.add("queue_wait", 12.5)
    assert set(ms) == {"decode", "queue_wait"} and ms["queue_wait"] == 12.5 and ms["decode"] >= 0
    with timing.step("decode"):  # closed again
        pass


def test_a_file_check_saves_its_step_times_and_analytics_shows_them(web, ops):
    o = web()
    o.sample("photo_good")
    with session_scope() as db:
        t = db.scalar(select(OrderItem.timings))
    assert {"queue_wait", "read", "decode", "face", "background", "encode", "pipeline"} <= set(t)
    assert t["pipeline"] >= t["decode"] + t["face"]
    a = ops("admin").get("/analytics?days=7").json()
    assert a["processing"]["pipeline"]["count"] == 1 and a["processing"]["decode"]["median_ms"] is not None
    assert list(a["processing"])[0] == "queue_wait"  # the order the steps run in


def test_bench_times_a_12_megapixel_photo():
    (r,) = bench.run(quick=True)
    assert r.passed and r.size[0] == 4032 and r.file_mb > 1
    assert {"decode", "face", "background", "encode"} <= set(r.steps)
    # §1.3: upload received → checks saved within 2.5 s. 3× that here, for slow CI machines (laptop: ~0.4 s).
    assert r.total_ms < 7500, f"the pipeline took {r.total_ms:.0f} ms"


# ---------- phase 2: browser shrink rules and safe retries ----------


def _upload(o, data: bytes, key: str | None):
    item_id = o.get()["items"][0]["id"]
    headers = dict(o.h) | ({"Idempotency-Key": key} if key else {})
    return o.c.post(f"/api/orders/{o.id}/items/{item_id}/file", headers=headers,
                    files={"file": ("f.jpg", data, "image/jpeg")})


def test_a_retried_upload_with_the_same_key_runs_once(web):
    from app.models import Job
    from tests.conftest import SAMPLES

    o = web()
    data = (SAMPLES / "photo_good.jpg").read_bytes()
    assert _upload(o, data, "k-1").status_code == 200
    # The retry arrives while the first check is still waiting: no "wait" error, no second job.
    r = _upload(o, data, "k-1")
    assert r.status_code == 200 and r.json()["items"][0]["state"] == "checking"
    with session_scope() as db:
        assert len(list(db.scalars(select(Job).where(Job.kind == "process_item")))) == 1
    # A new key is a new upload (the customer chose a file again).
    drain()
    assert _upload(o, data, "k-2").status_code == 200
    with session_scope() as db:
        assert len(list(db.scalars(select(Job).where(Job.kind == "process_item")))) == 2


def test_the_same_key_with_different_bytes_is_a_new_upload(web):
    from tests.conftest import SAMPLES

    o = web()
    assert _upload(o, (SAMPLES / "photo_good.jpg").read_bytes(), "k-1").status_code == 200
    drain()
    r = _upload(o, (SAMPLES / "photo_blurry.jpg").read_bytes(), "k-1")
    assert r.status_code == 200
    drain()
    assert o.item()["state"] == "needs_customer"  # the blurry file was checked, not skipped


def test_items_tell_the_browser_when_the_original_must_be_sent(web):
    assert web("uk_passport_photo").item()["spec"]["check_only"] is True
    assert web().item()["spec"]["check_only"] is False


# ---------- phase 3: instant queue and live updates ----------


def test_one_customer_file_goes_to_the_instant_queue_and_bulk_does_not(web, client):
    from app.models import Job
    from tests.conftest import SAMPLES

    web().sample("photo_good", run=False)
    csv = "file,spec_code,person_label\na.jpg,in_passport_photo,Asha\n"
    photo = ("a.jpg", (SAMPLES / "photo_good.jpg").read_bytes(), "image/jpeg")
    r = client.post("/api/bulk", files=[("csv", ("o.csv", csv, "text/csv")), ("files", photo)],
                    data={"consent": "true"})
    assert r.status_code == 201, r.text
    with session_scope() as db:
        queues = sorted(j.queue for j in db.scalars(select(Job).where(Job.kind == "process_item")))
    assert queues == ["instant", "media"]


def _events(raw: str) -> list[tuple[str, dict]]:
    import json

    out = []
    for block in raw.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line and not line.startswith(":"))
        if "event" in lines:
            out.append((lines["event"], json.loads(lines.get("data", "{}"))))
    return out


def test_live_updates_need_the_order_token(web, client):
    o = web()
    assert client.get(f"/api/orders/{o.id}/events?t=wrong").status_code == 404
    assert client.get(f"/api/orders/{o.id}/events").status_code == 404


def test_live_updates_send_the_real_steps_then_the_change(web, client, monkeypatch):
    import threading
    import time

    from fastapi.testclient import TestClient

    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "sse_max_seconds", 4)
    o = web()
    item_id = o.item()["id"]
    other = web()  # another order's changes must not reach this page

    def act():
        time.sleep(1.0)
        o.c = TestClient(client.app)
        o.sample("photo_good")  # upload, then the worker checks it
        other.c = TestClient(client.app)
        other.sample("photo_good")

    t = threading.Thread(target=act)
    t.start()
    r = client.get(f"/api/orders/{o.id}/events?t={o.token}")
    t.join()
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    ev = _events(r.text)
    assert ev[0][0] == "ready"
    steps = [d["s"] for k, d in ev if k == "step"]
    assert steps[:3] == ["read", "decode", "face"] and "encode" in steps
    changes = [d for k, d in ev if k == "order"]
    assert changes and all(d.get("i") in (item_id, None) for d in changes)
    assert all(d.get("i") == item_id for k, d in ev if k == "step")  # nothing from the other order


def test_a_checked_photo_carries_ruler_numbers_for_the_preview(web, client):
    o = web()
    o.sample("photo_good")
    ov = o.item()["overlay"]
    assert ov["w"] > 0 and ov["h"] > 0
    assert 0 <= ov["head_top_pct"] < ov["head_bottom_pct"] <= 100


# ---------- phase 4: limits shared by API copies, early refusal of big bodies ----------


def test_request_limits_are_shared_through_postgres(web, client):
    from app.core import ratelimit

    for _ in range(3):
        assert ratelimit.hit("t|1.2.3.4", 3)
    assert not ratelimit.hit("t|1.2.3.4", 3)  # a second API copy sees the same count
    assert ratelimit.count("t|1.2.3.4", 60) == 4
    ratelimit.clear("t|1.2.3.4")
    assert ratelimit.count("t|1.2.3.4", 60) == 0


def test_login_lockout_counts_in_postgres(client):
    from app.core import ratelimit

    for _ in range(5):
        r = client.post("/api/ops/login", json={"email": "nobody@x.in", "password": "wrong-password-1"})
        assert r.status_code == 401
    assert ratelimit.count("login|testclient|nobody@x.in", 15 * 60) == 5
    r = client.post("/api/ops/login", json={"email": "nobody@x.in", "password": "wrong-password-1"})
    assert r.status_code == 429


def test_a_declared_big_body_is_refused_before_it_is_read(web, client):
    from app.core.config import get_settings

    o = web()
    big = str(get_settings().max_upload_bytes + 2 * 1024 * 1024)
    r = client.post(f"/api/orders/{o.id}/items/{o.item()['id']}/file", headers={
        "X-Order-Token": o.token, "Content-Length": big, "Content-Type": "multipart/form-data; boundary=x"},
        content=b"--x--")
    assert r.status_code == 413 and "too big" in r.json()["detail"]


def test_a_chunked_big_body_is_stopped_while_it_streams(web, client):
    from app.core.config import get_settings

    o = web()
    chunk, n = b"\0" * (1024 * 1024), get_settings().max_upload_bytes // (1024 * 1024) + 3
    sent = 0

    def body():
        nonlocal sent
        for _ in range(n):
            sent += 1
            yield chunk

    r = client.post(f"/api/orders/{o.id}/items/{o.item()['id']}/file", content=body(), headers={
        "X-Order-Token": o.token, "Content-Type": "multipart/form-data; boundary=x"})
    assert r.status_code == 413


class FakeS3:
    """Just the 3 calls S3Storage makes, with the shapes boto3 returns."""

    def __init__(self):
        self.objects: dict[tuple[str, str], bytes] = {}

    def put_object(self, Bucket, Key, Body):  # noqa: N803 - boto3 argument names
        self.objects[(Bucket, Key)] = bytes(Body)

    def get_object(self, Bucket, Key):  # noqa: N803
        import io

        return {"Body": io.BytesIO(self.objects[(Bucket, Key)])}

    def delete_object(self, Bucket, Key):  # noqa: N803
        self.objects.pop((Bucket, Key), None)


def test_files_can_live_in_an_s3_type_store(web, client):
    from app.core.storage import S3Storage, set_storage

    s3 = FakeS3()
    set_storage(S3Storage("fc", client=s3))
    o = web()
    o.sample("photo_good")
    assert o.item()["state"] == "ready"
    assert len(s3.objects) >= 2  # the original and the result
    assert client.get(f"/api/orders/{o.id}/items/{o.item()['id']}/preview?t={o.token}").status_code == 200
    with pytest.raises(ValueError):
        S3Storage("fc", client=s3).get("../x")
