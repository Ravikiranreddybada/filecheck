"""V2 (plan 3.2): auto-approve switch and audit, analytics and SLA report, bulk orders, ZIP result."""
import csv
import io
import zipfile

import pytest
from sqlalchemy import func, select

from app.core import alerts
from app.core.config import get_settings
from app.core.db import session_scope
from app.jobs import scheduler
from app.jobs.queue import drain
from app.models import Alert, Decision, File, Order
from app.orders import auto, calibrate
from tests.conftest import SAMPLES, WebOrder


def _mode(admin, mode: str, limit: float | None = None) -> None:
    r = admin.post("/auto", {"mode": mode, "limit": limit})
    assert r.status_code == 200, r.text


# ---------- the switch ----------
def test_only_an_admin_can_change_auto_approve(ops):
    operator = ops("operator")
    assert operator.get("/auto").json()["mode"] == "shadow"  # the safe start (plan 3.2)
    assert operator.post("/auto", {"mode": "on"}).status_code == 403
    admin = ops("admin")
    assert admin.post("/auto", {"mode": "sometimes"}).status_code == 422
    assert admin.post("/auto", {"mode": "on", "limit": 120}).status_code == 422
    _mode(admin, "on", 60)
    got = operator.get("/auto").json()
    assert (got["mode"], got["limit"], got["audit_percent"]) == ("on", 60.0, 10)


def test_auto_on_delivers_a_good_photo_with_no_staff_action(web, ops):
    admin = ops("admin")
    _mode(admin, "on")
    o = web()
    o.sample("photo_good")
    o.pay()
    drain()
    assert o.item()["state"] == "delivered"
    with session_scope() as db:
        d = db.scalar(select(Decision).where(Decision.action == "approve"))
        assert d.by_auto and d.score >= auto.get_limit(db)
    a = admin.get("/analytics").json()
    assert a["delivered"] == 1 and a["no_human"] == 1 and a["no_human_share"] == 1.0


def test_off_switch_stops_auto_approve_at_once(web, ops):
    admin = ops("admin")
    _mode(admin, "on")
    _mode(admin, "off")
    o = web()
    o.sample("photo_good")
    o.pay()
    assert o.item()["state"] == "in_review"


def test_shadow_records_and_staff_still_decide(web, ops):
    admin = ops("admin")
    o = web()
    item = o.sample("photo_good")
    o.pay()
    assert o.item()["state"] == "in_review"  # shadow: nothing moves by itself
    detail = admin.get(f"/items/{item['id']}").json()
    shadow = [d for d in detail["decisions"] if d["action"] == "shadow"]
    assert shadow and shadow[0]["reason"].startswith("would approve") and shadow[0]["by_auto"]
    assert admin.post(f"/items/{item['id']}/approve").status_code == 200
    sc = admin.get("/analytics").json()["auto"]["shadow_compare"]
    assert sc == {"compared": 1, "agree": 1, "agree_share": 1.0, "would_approve_staff_sent_back": 0,
                  "would_send_staff_approved": 0}


def test_audit_sample_is_listed_and_a_bad_audit_raises_an_alert(web, ops, monkeypatch):
    monkeypatch.setattr(get_settings(), "audit_percent", 100)
    admin = ops("admin")
    _mode(admin, "on")
    o = web()
    item = o.sample("photo_good")
    o.pay()
    drain()
    listed = admin.get("/audits").json()
    assert [r["item_id"] for r in listed] == [item["id"]] and listed[0]["score"] is not None
    assert admin.post(f"/items/{item['id']}/audit", {"ok": False}).status_code == 422  # needs a reason
    assert admin.post(f"/items/{item['id']}/audit", {"ok": False, "reason": "ears hidden"}).status_code == 200
    assert admin.post(f"/items/{item['id']}/audit", {"ok": True}).status_code == 409  # already done
    assert admin.get("/audits").json() == []
    with session_scope() as db:
        assert db.scalar(select(Alert).where(Alert.type == "audit")) is not None
    assert admin.get("/analytics").json()["audits"] == {"asked": 1, "ok": 0, "bad": 1, "open": 0}


# ---------- analytics and the SLA report ----------
def test_analytics_counts_failures_channels_and_steps(web, ops):
    admin = ops("admin")
    bad = web()
    bad.sample("photo_blurry")
    good = web()
    good.sample("photo_good")
    good.pay()
    admin.post(f"/items/{good.item()['id']}/approve")
    drain()
    a = admin.get("/analytics?days=7").json()
    assert a["orders"] == 2 and a["channels"] == {"web": 2}
    assert {"rule": "sharp", "items": 1} in a["failure_reasons"]
    assert a["steps"]["File check"]["count"] == 2 and a["steps"]["Review"]["count"] == 1
    assert a["steps"]["Paid to delivered"]["count"] == 1
    assert a["orders_per_day"][-1]["web"] == 2 and len(a["orders_per_day"]) == 8


def test_demo_role_analytics_see_sample_orders_only(web, ops):
    web().sample("photo_good")
    own = web()
    assert own.upload((SAMPLES / "photo_good.jpg").read_bytes()).status_code == 200  # a visitor's own file
    drain()
    assert ops("admin").get("/analytics").json()["orders"] == 2
    demo = ops("demo")
    assert demo.get("/analytics").json()["orders"] == 1
    assert len(list(csv.reader(io.StringIO(demo.get("/analytics.csv").text)))) == 2  # header and one row


def test_sla_csv_has_one_row_per_item_and_no_personal_data(client, ops):
    o = _labelled_order(client, "in_passport_photo", "Asha")
    r = o.c.post(f"/api/orders/{o.id}/items", headers=o.h,
                 json={"spec_code": "in_passport_signature", "person_label": "Ravi"})
    assert r.status_code == 201
    o.sample("photo_good", 0)
    o.sample("signature_good", 1)
    r = ops("admin").get("/analytics.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert [x["spec"] for x in rows] == ["in_passport_photo", "in_passport_signature"]
    assert rows[0]["order_code"] == o.code and rows[0]["item_state"] == "ready"
    assert "Asha" not in r.text and "Ravi" not in r.text


def test_daily_report_goes_to_telegram_with_the_sla_numbers(web, ops, alerts_sent):
    _mode(ops("admin"), "on")
    o = web()
    o.sample("photo_good")
    o.pay()
    drain()
    with session_scope() as db:
        text = scheduler.report(db)
        alerts.send_pending(db)  # the minute job sends it
    assert text.startswith("Daily SLA report") and "with no staff work: 1 (100%)" in text
    assert any("Daily SLA report" in m for m in alerts_sent.sent)


# ---------- bulk order ----------
def _bulk(client, rows: list[list[str]], files: dict[str, bytes], consent: bool = True):
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    parts = [("csv", ("order.csv", buf.getvalue().encode(), "text/csv"))]
    parts += [("files", (name, data, "application/octet-stream")) for name, data in files.items()]
    return client.post("/api/bulk", files=parts, data={"consent": "true" if consent else "false"})


def test_bulk_order_lists_bad_rows_and_good_rows_go_on(client):
    photo = (SAMPLES / "photo_good.jpg").read_bytes()
    sig = (SAMPLES / "signature_good.jpg").read_bytes()
    r = _bulk(client, [["file", "spec", "name"],
                       ["asha.jpg", "in_passport_photo", "Asha"],
                       ["ravi_sign.jpg", "in_passport_signature", "Ravi"],
                       ["missing.jpg", "in_passport_photo", ""],
                       ["asha.jpg", "no_such_spec", ""],
                       ["broken.jpg", "in_passport_photo", ""]],
              {"asha.jpg": photo, "ravi_sign.jpg": sig, "broken.jpg": b"\xff\xd8\xffnope" * 40, "extra.jpg": photo})
    assert r.status_code == 201, r.text
    body = r.json()
    assert [a["row"] for a in body["added"]] == [2, 3]
    assert {e["row"]: e["error"] for e in body["errors"]} == {
        4: "No uploaded file has this name.", 5: "This spec is not available.",
        6: "The image could not be read. It may be damaged."}
    assert body["unused_files"] == ["broken.jpg", "extra.jpg"]
    drain()
    view = client.get(f"/api/orders/{body['id']}", headers={"X-Order-Token": body["token"]}).json()
    assert [i["label"] for i in view["items"]] == ["Asha", "Ravi"]
    assert view["total_paise"] == 2 * 4900 and view["state"] == "awaiting_payment"


def test_bulk_with_no_good_row_leaves_no_order(client):
    r = _bulk(client, [["file", "spec"], ["a.jpg", "no_such_spec"]], {"a.jpg": b"x"})
    assert r.status_code == 422
    assert r.json()["detail"]["errors"][0]["row"] == 2
    with session_scope() as db:
        assert db.scalar(select(func.count()).select_from(Order)) == 0
        assert db.scalar(select(func.count()).select_from(File)) == 0


def test_bulk_needs_consent_and_the_right_columns(client):
    photo = (SAMPLES / "photo_good.jpg").read_bytes()
    assert _bulk(client, [["file", "spec"], ["a.jpg", "in_passport_photo"]], {"a.jpg": photo},
                 consent=False).status_code == 422
    r = _bulk(client, [["photo", "type"], ["a.jpg", "in_passport_photo"]], {"a.jpg": photo})
    assert r.status_code == 422 and "'file' column" in r.json()["detail"]


def test_bulk_document_rows_take_the_size_limit_option(client):
    doc = (SAMPLES / "document_clean.jpg").read_bytes()
    r = _bulk(client, [["file", "spec", "size_limit_kb"], ["cert.jpg", "id_certificate_pdf", "500"],
                       ["cert2.jpg", "id_certificate_pdf", "7"]], {"cert.jpg": doc, "cert2.jpg": doc})
    assert r.status_code == 201, r.text
    assert [e["row"] for e in r.json()["errors"]] == [3]  # 7 KB is not one of the choices


# ---------- ZIP result and part failure ----------
def _labelled_order(client, spec: str, person: str) -> WebOrder:
    """WebOrder with a person label (the helper sends options only)."""
    o = WebOrder.__new__(WebOrder)
    o.c = client
    r = client.post("/api/orders", json={"spec_code": spec, "consent": True, "person_label": person})
    assert r.status_code == 201, r.text
    o.id, o.code, o.token = r.json()["id"], r.json()["code"], r.json()["token"]
    return o


def _family(client):
    o = _labelled_order(client, "in_passport_photo", "Asha K")
    r = o.c.post(f"/api/orders/{o.id}/items", headers=o.h,
                 json={"spec_code": "in_passport_signature", "person_label": "Asha K"})
    assert r.status_code == 201
    o.sample("photo_good", 0)
    o.sample("signature_good", 1)
    return o


def test_family_order_gets_one_zip_with_clear_names(client, ops):
    admin = ops("admin")
    o = _family(client)
    o.pay()
    for it in o.get()["items"]:
        assert admin.post(f"/items/{it['id']}/approve").status_code == 200
    drain()
    view = o.get()
    assert view["state"] == "complete" and view["zip"]["files"] == 2
    r = o.c.get(f"/api/orders/{o.id}/zip", headers=o.h)
    assert r.status_code == 200 and r.headers["content-disposition"].endswith(f'{o.code}.zip"')
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert names == ["01_Asha-K_in_passport_photo.jpg", "02_Asha-K_in_passport_signature.jpg"]
    assert o.c.delete(f"/api/orders/{o.id}/files", headers=o.h).status_code == 200
    assert o.get()["zip"] is None and o.c.get(f"/api/orders/{o.id}/zip", headers=o.h).status_code == 404


def test_one_bad_file_does_not_stop_the_others(client, ops):
    """Part failure: staff send one file back; the other is delivered, and the customer replaces only that one."""
    admin = ops("admin")
    o = _family(client)
    o.pay()
    photo, sig = (i["id"] for i in o.get()["items"])
    assert admin.post(f"/items/{sig}/reject", {"reason": "Sign again in black ink."}).status_code == 200
    assert admin.post(f"/items/{photo}/approve").status_code == 200
    drain()
    view = o.get()
    assert [i["state"] for i in view["items"]] == ["delivered", "needs_customer"] and view["zip"] is None
    o.sample("signature_good", 1)
    assert o.item(1)["state"] == "in_review"  # no second payment
    assert admin.post(f"/items/{sig}/approve").status_code == 200
    drain()
    assert o.get()["zip"]["files"] == 2


def test_single_item_order_has_no_zip(web, ops):
    o = web()
    item = o.sample("photo_good")
    o.pay()
    ops("admin").post(f"/items/{item['id']}/approve")
    drain()
    assert o.get()["state"] == "complete" and o.get()["zip"] is None


def test_the_zip_private_link_works(client, ops, monkeypatch):
    from app.orders import notify

    sent = []
    monkeypatch.setattr(notify, "send", lambda db, order, text, file_id=None: sent.append(text))
    admin = ops("admin")
    o = _family(client)
    o.pay()
    for it in o.get()["items"]:
        admin.post(f"/items/{it['id']}/approve")
    drain()
    link = next(t for t in sent if "one ZIP" in t).rsplit(" ", 1)[-1]
    r = o.c.get(link.split(get_settings().public_url, 1)[1])
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"


# ---------- the score and the limit ----------
def test_grain_and_a_grey_wall_lower_the_photo_score():
    from app.media.result import ok

    clean = {"sharp": ok("sharp", "90"), "grain": ok("grain", "0.80"),
             "background": ok("background", "100% plain white, level 251"),
             "head_straight": ok("head_straight", "1.0 deg")}
    assert auto.photo_score(clean) > 85
    grainy = clean | {"grain": ok("grain", "2.40")}
    grey = clean | {"background": ok("background", "100% plain white, level 196")}
    assert auto.photo_score(grainy) < 40 and auto.photo_score(grey) < 20
    # A light (not white) wall is fine where the spec asks for "light", e.g. the UK check-only photo.
    assert auto.photo_score(grey, {"check_only": True}) > 85


def test_upper_bound_matches_the_plan():
    assert calibrate.upper_bound(0, 20) == pytest.approx(0.139, abs=0.002)  # "up to about 14%"
    assert calibrate.upper_bound(1, 20) == pytest.approx(0.216, abs=0.002)  # one-sided, as for 0 of 20
    assert calibrate.upper_bound(0, 0) == 1.0


def test_choose_limit_is_the_lowest_with_no_bad_file_approved():
    row = calibrate.Row
    rows = [row("g", True, "", True, 80, True), row("b1", False, "soft", True, 61.5, True),
            row("b2", False, "soft", False, 95, True)]  # b2 failed a hard check, so its score does not count
    assert calibrate.choose_limit(rows) == 62.0
    assert calibrate.choose_limit([rows[0]]) == 0.0


def test_calibrated_limit_is_the_config_default_and_holds_on_the_report_half():
    """About 30 seconds: 100 files through the real pipeline (docs/auto-approve.md)."""
    result = calibrate.run()
    assert result.limit == get_settings().auto_approve_threshold
    assert result.tune.bad_approved == 0 and result.report.bad_approved == 0
    assert result.report.good_approved >= result.report.good // 2  # saves staff work on at least half
