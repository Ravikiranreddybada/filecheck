"""Banking and KYC specs (catalog "kyc"): what a card issuer, lender or fintech app asks a customer to upload."""
import hashlib
import io

import numpy as np
import pikepdf
import pytest
from PIL import Image

from app.core.db import session_scope
from app.jobs.queue import drain
from app.media import card, pipeline
from app.media.face import get_detector
from app.media.photo import head_of
from app.orders import auto
from app.specs.catalog import SEED
from tests.conftest import GALLERY_FIELDS, SAMPLES

SPECS = {s["code"]: s for s in SEED}


def run(code: str, file: str, options: dict | None = None):
    s = SPECS[code]
    return pipeline.process(s["kind"], s["rules"], (SAMPLES / file).read_bytes(), options or {}, is_sample=True)


# ---------- pipeline ----------
@pytest.mark.parametrize("file", ["photo_good.jpg", "photo_busy_background.jpg"])
def test_kyc_selfie_is_3_by_4_and_takes_any_wall(file):
    o = run("kyc_selfie", file)
    assert o.output_ok, [c for c in o.input_checks + o.output_checks if not c.passed]
    img = Image.open(io.BytesIO(o.output))
    assert img.size == (900, 1200) and img.width * 4 == img.height * 3
    assert "background" not in {c.rule for c in o.input_checks}
    lo, hi = SPECS["kyc_selfie"]["rules"]["head_ratio"]
    r = head_of(get_detector().detect(np.array(img.convert("RGB")))[0]).height / img.height
    assert lo - 0.03 <= r <= hi + 0.03


def test_kyc_selfie_is_never_enlarged():
    o = run("kyc_selfie", "photo_too_small.jpg")
    assert not o.input_ok and "never enlarge" in o.customer_fix and o.output is None


def test_ckyc_photo_meets_the_cersai_numbers():
    o = run("ckyc_photo", "photo_good.jpg")
    assert o.output_ok
    img = Image.open(io.BytesIO(o.output))
    assert img.size == (200, 230) and 20 * 1024 <= len(o.output) <= 50 * 1024 and img.format == "JPEG"


@pytest.mark.parametrize(("code", "size"), [("pan_photo", (197, 276)), ("pan_signature", (354, 157))])
def test_pan_files_have_the_protean_pixel_size(code, size):
    o = run(code, "photo_good.jpg" if code == "pan_photo" else "signature_good.jpg")
    assert o.output_ok, [c for c in o.output_checks if not c.passed]
    assert Image.open(io.BytesIO(o.output)).size == size and len(o.output) <= 50 * 1024


def test_bank_signature_fits_its_box():
    o = run("bank_signature", "signature_good.jpg")
    assert o.output_ok
    assert Image.open(io.BytesIO(o.output)).width <= 600 and len(o.output) <= 50 * 1024


def test_id_card_is_flattened_kept_in_colour_and_read():
    o = run("kyc_id_card", "card_good.jpg")
    assert o.output_ok, [c for c in o.input_checks + o.output_checks if not c.passed]
    img = Image.open(io.BytesIO(o.output))
    assert img.mode == "RGB" and 800 <= img.width <= 1600
    assert abs(img.width / img.height - card.ID1_RATIO) < 0.02
    assert len(img.getexif()) == 0
    assert o.fields == GALLERY_FIELDS and not o.weak


@pytest.mark.parametrize(("file", "rule", "words"), [
    ("card_glare.jpg", "glare", "reflection"),
    ("card_far.jpg", "pixels", "closer"),
    ("photo_good.jpg", "card_found", "four corners"),
])
def test_bad_card_photos_get_a_fix(file, rule, words):
    o = run("kyc_id_card", file)
    failed = [c for c in o.input_checks if not c.passed]
    assert failed and failed[0].rule == rule and words in o.customer_fix and o.output is None


def test_aadhaar_is_refused_as_a_card_even_when_no_card_is_found():
    o = run("kyc_id_card", "aadhaar_specimen.jpg")
    assert o.delete_now and o.output is None and "Aadhaar" in o.customer_fix


def test_card_spec_refuses_a_pdf():
    o = run("kyc_id_card", "document_clean.pdf")
    assert not o.input_ok and o.input_checks[0].rule == "file_type"


def test_statement_is_delivered_byte_for_byte():
    data = (SAMPLES / "statement_text.pdf").read_bytes()
    o = run("kyc_statement_pdf", "statement_text.pdf", {"size_limit_kb": 1024})
    assert o.output_ok and o.output == data and o.fields == {}
    assert auto.judge_outcome("document", SPECS["kyc_statement_pdf"]["rules"], o).would_approve(90)


def test_scanned_statement_is_refused():
    o = run("kyc_statement_pdf", "statement_scanned.pdf")
    assert not o.input_ok and "net banking" in o.customer_fix


def test_statement_over_the_lenders_limit_is_not_squeezed():
    o = run("kyc_statement_pdf", "statement_scanned.pdf", {"size_limit_kb": 100})
    kb = next(c for c in o.input_checks if c.rule == "kb")
    assert not kb.passed and "cannot shrink" in kb.message


def test_password_statement_gets_the_unlock_fix():
    buf = io.BytesIO()
    with pikepdf.open(SAMPLES / "statement_text.pdf") as pdf:
        pdf.save(buf, encryption=pikepdf.Encryption(owner="o", user="1234"))
    s = SPECS["kyc_statement_pdf"]
    o = pipeline.process(s["kind"], s["rules"], buf.getvalue(), {})
    assert not o.input_ok and "password" in o.customer_fix.lower()


# ---------- the web order ----------
def test_kyc_specs_are_on_sale_but_unchecked_pan_specs_are_not(client):
    by_code = {s["code"]: s for s in client.get("/api/specs").json()}
    assert {"kyc_selfie", "ckyc_photo", "bank_signature", "kyc_id_card", "kyc_statement_pdf"} <= set(by_code)
    assert "pan_photo" not in by_code and "pan_signature" not in by_code  # needs_check: not for sale
    assert all(by_code[c]["category"] == "kyc" for c in ("kyc_selfie", "kyc_statement_pdf"))


def test_samples_made_for_one_spec_are_refused_on_another(web):
    o = web("id_certificate_pdf", {"size_limit_kb": 200})
    item_id = o.get()["items"][0]["id"]
    r = o.c.post(f"/api/orders/{o.id}/items/{item_id}/sample/card_good", headers=o.h)
    assert r.status_code == 422


def test_card_order_confirms_fields_then_delivers_a_colour_jpeg(client, web, ops):
    o = web("kyc_id_card")
    item = o.sample("card_good")
    assert item["state"] == "needs_customer" and item["waiting_for"] == "fields"
    assert o.confirm(GALLERY_FIELDS).status_code == 200
    o.pay()
    assert ops("admin").post(f"/items/{item['id']}/approve").status_code == 200
    drain()
    r = client.get(f"/api/orders/{o.id}/items/{item['id']}/download", headers=o.h)
    assert r.status_code == 200
    img = Image.open(io.BytesIO(r.content))
    assert img.format == "JPEG" and img.mode == "RGB" and img.width >= 800


def test_statement_order_skips_field_confirm_and_returns_the_same_bytes(client, web, ops):
    o = web("kyc_statement_pdf", {"size_limit_kb": 2048})
    item = o.sample("statement_text")
    assert item["state"] == "ready", item
    assert o.get()["state"] == "awaiting_payment"
    o.pay()
    assert ops("admin").post(f"/items/{item['id']}/approve").status_code == 200
    drain()
    r = client.get(f"/api/orders/{o.id}/items/{item['id']}/download", headers=o.h)
    assert r.status_code == 200
    original = (SAMPLES / "statement_text.pdf").read_bytes()
    assert hashlib.sha256(r.content).digest() == hashlib.sha256(original).digest()


def test_statement_is_auto_approved_when_auto_approve_is_on(web):
    with session_scope() as db:
        auto.set_mode(db, "on", 90)
    try:
        o = web("kyc_statement_pdf", {"size_limit_kb": 2048})
        o.sample("statement_text")
        o.pay()
        assert o.item()["state"] in ("approved", "delivered")
    finally:
        with session_scope() as db:
            auto.set_mode(db, "off")


def test_kyc_selfie_web_order(web):
    o = web("kyc_selfie")
    item = o.sample("photo_busy_background")
    assert item["state"] == "ready", item["reason"]
