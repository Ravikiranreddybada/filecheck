"""Web order path against real Postgres and the real job queue (plan 3.1 and 7.3)."""
import hashlib
import io

from PIL import Image
from sqlalchemy import func, select

from app.core.db import session_scope
from app.jobs.queue import drain
from app.models import File, Job, Order
from tests.conftest import GALLERY_FIELDS, SAMPLES


def test_spec_list_shows_only_sellable_specs(client):
    codes = {s["code"] for s in client.get("/api/specs").json()}
    assert {"in_passport_photo", "id_certificate_pdf", "uk_passport_photo"} <= codes
    assert "ssc_signature" not in codes and "us_visa_photo" not in codes  # unverified or needs a check


def test_form_is_built_from_the_spec_record(client):
    doc = next(s for s in client.get("/api/specs").json() if s["code"] == "id_certificate_pdf")
    limit = next(f for f in doc["form_fields"] if f["name"] == "size_limit_kb")
    assert limit["type"] == "select" and 200 in limit["options"]


def test_spec_list_gives_the_shape_and_background_for_the_chooser(client):
    by_code = {s["code"]: s for s in client.get("/api/specs").json()}
    assert abs(by_code["in_passport_photo"]["ratio"] - 630 / 810) < 1e-9
    assert by_code["in_passport_photo"]["background"] == "white"
    assert abs(by_code["kyc_id_card"]["ratio"] - 85.60 / 53.98) < 1e-9  # the card cropper keeps ID-1
    assert by_code["id_certificate_pdf"]["ratio"] is None  # a PDF keeps its own shape


def test_heic_sample_has_a_jpeg_view_for_browsers(client):
    raw = client.get("/api/samples/photo_good_heic")
    assert raw.headers["content-type"] == "image/heic"
    view = client.get("/api/samples/photo_good_heic?view=jpg")
    assert view.status_code == 200 and view.headers["content-type"] == "image/jpeg"
    img = Image.open(io.BytesIO(view.content))
    assert img.format == "JPEG" and max(img.size) <= 600
    same = client.get("/api/samples/photo_good?view=jpg")  # a JPEG sample is served as it is
    assert same.content == (SAMPLES / "photo_good.jpg").read_bytes()


def test_consent_is_required(client):
    r = client.post("/api/orders", json={"spec_code": "in_passport_photo"})
    assert r.status_code == 422


def test_wrong_token_cannot_read_an_order(client, web):
    o = web()
    assert client.get(f"/api/orders/{o.id}", headers={"X-Order-Token": "nope"}).status_code == 404
    assert client.get(f"/api/orders/{o.id}").status_code == 404


def test_photo_order_from_upload_to_download(client, web, ops):
    o = web()
    item = o.sample("photo_good")
    assert item["state"] == "ready" and item["has_preview"]
    assert all(c["passed"] for c in item["checks"])
    assert o.get()["state"] == "awaiting_payment" and o.get()["total_paise"] == 4900
    assert client.get(f"/api/orders/{o.id}/items/{item['id']}/preview", headers=o.h).status_code == 200

    o.pay()
    assert o.get()["state"] == "paid" and o.item()["state"] == "in_review"

    admin = ops("admin")
    assert admin.post(f"/items/{item['id']}/approve").status_code == 200
    drain()
    view = o.get()
    assert view["state"] == "complete" and view["items"][0]["state"] == "delivered"
    r = client.get(f"/api/orders/{o.id}/items/{item['id']}/download", headers=o.h)
    assert r.status_code == 200
    with session_scope() as db:
        final = db.scalar(select(File).where(File.item_id == item["id"], File.kind == "final"))
        assert hashlib.sha256(r.content).hexdigest() == final.sha256 == r.headers["x-content-sha256"]
    img = Image.open(io.BytesIO(r.content))
    assert img.size == (630, 810) and 50 * 1024 <= len(r.content) <= 100 * 1024


def test_heic_upload_works_on_the_web(web):
    o = web()
    r = o.upload((SAMPLES / "photo_good.heic").read_bytes(), "IMG_0001.HEIC")
    assert r.status_code == 200
    drain()
    assert o.item()["state"] == "ready"


def test_fake_jpeg_upload_is_rejected_at_once(web):
    o = web()
    r = o.upload(b"\xff\xd8\xff" + b"not really a jpeg" * 50)
    assert r.status_code == 422 and "could not be read" in r.json()["detail"]
    assert o.item()["state"] == "waiting_file"


def test_huge_image_is_rejected_at_once(web):
    o = web()
    b = io.BytesIO()
    Image.new("RGB", (8000, 7000), "white").save(b, "JPEG", quality=10)
    r = o.upload(b.getvalue())
    assert r.status_code == 422 and "too large" in r.json()["detail"]


def test_bad_photo_gets_a_clear_fix_and_no_pay_button(web):
    o = web()
    item = o.sample("photo_too_small")
    assert item["state"] == "needs_customer" and item["reason"]
    assert o.get()["state"] == "open"
    assert o.c.post(f"/api/orders/{o.id}/pay", headers=o.h).status_code == 409


def test_replacing_a_bad_file_moves_on(web):
    o = web()
    o.sample("photo_blurry")
    assert o.item()["state"] == "needs_customer"
    assert o.sample("photo_good")["state"] == "ready"


def test_family_order_has_one_payment_and_removal_lowers_the_price(web):
    o = web()
    o.add("in_passport_signature")
    o.add("in_passport_photo")
    assert o.get()["total_paise"] == 3 * 4900
    o.sample("photo_good", 0)
    o.sample("signature_good", 1)
    o.sample("photo_busy_background", 2)
    assert o.get()["state"] == "open"  # one item is not ready
    third = o.get()["items"][2]["id"]
    assert o.c.delete(f"/api/orders/{o.id}/items/{third}", headers=o.h).status_code == 200
    view = o.get()
    assert view["total_paise"] == 2 * 4900 and view["state"] == "awaiting_payment"
    o.pay()
    with session_scope() as db:
        assert db.get(Order, o.id).state == "paid"


def test_sample_must_match_the_item_kind(web):
    o = web()
    item_id = o.get()["items"][0]["id"]
    r = o.c.post(f"/api/orders/{o.id}/items/{item_id}/sample/signature_good", headers=o.h)
    assert r.status_code == 422


def test_document_needs_field_confirm_before_payment(web):
    o = web("id_certificate_pdf", {"size_limit_kb": 200})
    item = o.sample("document_clean")
    assert item["state"] == "needs_customer" and item["waiting_for"] == "fields"
    assert item["fields"] == GALLERY_FIELDS
    assert o.confirm({"name": "", "dob": "x", "number": "y"}).status_code == 422
    assert o.confirm(GALLERY_FIELDS).status_code == 200
    assert o.item()["state"] == "ready" and o.get()["state"] == "awaiting_payment"


def test_changed_fields_are_flagged_for_staff(web, ops):
    o = web("id_certificate_pdf", {"size_limit_kb": 200})
    o.sample("document_clean")
    o.confirm(GALLERY_FIELDS | {"name": "SOMEONE ELSE"})
    o.pay()
    row = next(r for r in ops("admin").get("/queue").json() if r["order_id"] == o.id)
    assert row["needs_staff_check"]


def test_document_option_must_be_one_of_the_choices(client):
    r = client.post("/api/orders", json={"spec_code": "id_certificate_pdf", "consent": True,
                                         "options": {"size_limit_kb": 7}})
    assert r.status_code == 422


def test_aadhaar_is_rejected_and_its_file_deleted(web):
    o = web("id_certificate_pdf", {"size_limit_kb": 200})
    item = o.sample("aadhaar_specimen")
    assert item["state"] == "needs_customer" and "aadhaar" in item["reason"].lower()
    with session_scope() as db:
        live = db.scalar(select(func.count()).select_from(File).where(File.item_id == item["id"],
                                                                      File.deleted_at.is_(None)))
        assert live == 0


def test_delete_my_files_now(web):
    o = web()
    o.sample("photo_good")
    r = o.c.delete(f"/api/orders/{o.id}/files", headers=o.h)
    assert r.status_code == 200 and r.json()["deleted"] >= 2
    item = o.item()
    assert item["state"] == "needs_customer" and not item["has_preview"]
    assert o.get()["state"] == "open"


def test_upload_and_job_save_together(web):
    o = web()
    o.sample("photo_good", run=False)
    with session_scope() as db:
        assert db.scalar(select(func.count()).select_from(Job).where(Job.kind == "process_item")) == 1
    assert o.item()["state"] == "checking"


def test_browser_cannot_set_the_price(client, web):
    o = web()
    o.sample("photo_good")
    r = client.post(f"/api/orders/{o.id}/pay", headers=o.h, json={"amount": 1})
    assert r.json()["amount"] == 4900


def test_security_headers_are_set(client):
    r = client.get("/api/healthz")
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["referrer-policy"] == "no-referrer"


def test_ready_check(client):
    assert client.get("/api/readyz").json()["ok"] is True
