"""Card issuer and fintech specs (catalog "cards"): card art for the wallets, a custom card photo, and a photo
of a payment card for a card check (digits masked, original deleted: rule R13).

Research: docs/research/fintech-cards.md."""
import io

import cv2
import numpy as np
import pytest
from PIL import Image
from sqlalchemy import select

from app.core.db import session_scope
from app.jobs.queue import drain
from app.media import artwork, numbers, pipeline
from app.media.face import get_detector
from app.media.ocr import Line, get_ocr
from app.models import File
from app.specs.catalog import SEED
from tests.conftest import SAMPLES

SPECS = {s["code"]: s for s in SEED}


def run(code: str, file: str | bytes, options: dict | None = None):
    s = SPECS[code]
    data = file if isinstance(file, bytes) else (SAMPLES / file).read_bytes()
    return pipeline.process(s["kind"], s["rules"], data, options or {}, is_sample=True)


def failed(o) -> list[str]:
    return [c.rule for c in o.input_checks + o.output_checks if not c.passed]


def read(data: bytes) -> list[Line]:
    rgb = np.array(Image.open(io.BytesIO(data)).convert("RGB"))
    return get_ocr().read(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))


# ---------- reading numbers ----------
@pytest.mark.parametrize(("number", "good"), [("4111111111111111", True), ("4111111111111112", False),
                                             ("378282246310005", True), ("5555555555554444", True)])
def test_luhn(number, good):
    assert numbers.luhn_ok(number) is good


def _line(text: str, x: float, y: float, w: float, h: float = 40) -> Line:
    return Line(text, 0.99, ((x, y), (x + w, y), (x + w, y + h), (x, y + h)))


def test_a_card_number_split_into_four_boxes_is_found_and_a_phone_number_is_not():
    groups = [_line(g, 100 + i * 260, 500, 220) for i, g in enumerate(["4111", "1111", "1111", "1111"])]
    phone = _line("Call 1800 425 3800", 100, 800, 700)
    found, _ = numbers.scan(groups + [phone])
    assert len(found) == 1 and found[0].length == 16


def test_a_run_too_short_for_a_card_number_is_not_one_but_is_reported():
    # 12 digits: no card number is that short, but it is long enough that a person should look (LONG_RUN).
    found, longest = numbers.scan([_line("4111 1111 1111", 100, 500, 700)])
    assert found == [] and longest == 12 >= numbers.LONG_RUN


@pytest.mark.parametrize(("pan", "name", "problem"), [
    ("ABCPS4821K", "ASHA SPECIMEN", ""),
    ("ABCPA4821K", "ASHA SPECIMEN", ""),             # surname first or last: any part of the name may start it
    ("ABCCS4821K", "ASHA SPECIMEN", "not a person"),  # C: a company's PAN
    ("ABCPQ4821K", "ASHA SPECIMEN", "5th letter"),
    ("ABCXS4821K", "ASHA SPECIMEN", "holder type"),
])
def test_pan_problem(pan, name, problem):
    got = numbers.pan_problem(pan, name)
    assert (problem in got) if problem else got == ""


# ---------- card photo for a card check ----------
def test_card_front_is_masked_to_first_6_and_last_4():
    o = run("card_proof_photo", "pay_card_front.jpg")
    assert o.output_ok, failed(o)
    assert o.delete_original and not o.weak
    lines = read(o.output)
    assert numbers.scan(lines)[0] == []  # read again from what we deliver: no full card number
    text = "".join(line.text for line in lines).replace(" ", "")
    assert "411111" in text or "4111" in text
    img = Image.open(io.BytesIO(o.output))
    assert img.format == "JPEG" and img.mode == "RGB" and 800 <= img.width <= 1600


def test_check_only_refuses_a_full_number_and_takes_a_covered_one():
    o = run("card_proof_photo", "pay_card_front.jpg", {"mask_mode": "check_only"})
    assert failed(o) == ["number_hidden"] and o.output is None and "strip of paper" in o.customer_fix
    o = run("card_proof_photo", "pay_card_covered.jpg", {"mask_mode": "check_only"})
    assert o.output_ok, failed(o)


def test_the_back_of_the_card_is_refused_and_deleted():
    o = run("card_proof_photo", "pay_card_back.jpg")
    assert "front_only" in failed(o) and o.output is None and o.delete_original
    assert "CVV" in o.customer_fix


def test_a_card_with_no_readable_number_goes_to_a_person():
    flat = np.array(Image.open(io.BytesIO(run("card_proof_photo", "pay_card_front.jpg").output)).convert("RGB"))
    h, w = flat.shape[:2]
    flat[int(0.48 * h):int(0.68 * h), :] = flat[int(0.3 * h), int(0.6 * w)]  # a numberless card
    b = io.BytesIO()
    Image.fromarray(flat).save(b, "JPEG", quality=92)
    o = run("card_proof_photo", b.getvalue())
    assert o.output_ok and o.weak and "person checks" in o.staff_reason


def test_card_proof_refuses_a_pdf():
    o = run("card_proof_photo", (SAMPLES / "document_clean.pdf").read_bytes())
    assert failed(o) == ["file_type"]


def test_card_proof_order_keeps_no_original(web, ops, client):
    o = web("card_proof_photo")
    item = o.sample("pay_card_front")
    assert item["state"] == "ready", item
    with session_scope() as db:
        kinds = {f.kind: f.deleted_at for f in db.scalars(select(File).where(File.item_id == item["id"]))}
    assert kinds["original"] is not None and kinds["final"] is None  # rule R13: original gone, masked copy kept
    o.pay()
    assert o.item()["state"] == "in_review"  # paying does not ask for the deleted original again
    assert ops("admin").post(f"/items/{item['id']}/approve").status_code == 200
    drain()
    r = client.get(f"/api/orders/{o.id}/items/{item['id']}/download", headers=o.h)
    assert r.status_code == 200
    assert numbers.scan(read(r.content))[0] == []


# ---------- card art ----------
def test_wallet_art_is_cut_to_1536_by_969_png_with_no_alpha():
    o = run("card_wallet_art", "art_good.png")
    assert o.output_ok, failed(o)
    img = Image.open(io.BytesIO(o.output))
    assert img.size == (1536, 969) and img.format == "PNG" and img.mode == "RGB"
    assert len(o.output) <= 3 * 1024 * 1024 and o.output_mime == "image/png"


@pytest.mark.parametrize(("file", "rule"), [("art_number.png", "no_card_data"),
                                            ("art_rounded.png", "no_transparency"), ("art_small.png", "pixels")])
def test_bad_wallet_art_is_refused_with_a_fix(file, rule):
    o = run("card_wallet_art", file)
    assert failed(o) == [rule] and o.output is None and o.customer_fix


def test_wallet_art_is_never_enlarged():
    assert "never enlarge" in run("card_wallet_art", "art_small.png").customer_fix


def test_app_icon_is_100_square():
    o = run("card_app_icon", "art_good.png")
    assert o.output_ok and Image.open(io.BytesIO(o.output)).size == (100, 100)


def test_custom_card_photo_keeps_the_face_whole_in_the_card_shape():
    o = run("custom_card_photo", "custom_photo.jpg")
    assert o.output_ok, failed(o)
    img = Image.open(io.BytesIO(o.output))
    assert abs(img.width / img.height - 85.60 / 53.98) < 0.01 and min(img.size) >= 840
    faces = get_detector().detect(np.array(img.convert("RGB")))
    assert len(faces) == 1
    f = faces[0]
    assert f.x > 0 and f.x + f.w < img.width and f.y > 0


def test_custom_card_photo_with_a_web_address_is_refused():
    assert failed(run("custom_card_photo", "custom_photo_url.jpg")) == ["no_personal_text"]


def test_smart_crop_follows_detail_when_there_is_no_face():
    canvas = np.full((1000, 3000, 3), 128, np.uint8)
    canvas[300:700, 2300:2800] = np.random.default_rng(1).integers(0, 255, (400, 500, 3))  # detail on the right
    x, y, w, h = artwork.smart_crop(canvas, 85.60 / 53.98)
    assert y == 0 and h == 1000 and x + w >= 2800


def test_card_specs_are_on_sale_in_their_own_category(client):
    by_code = {s["code"]: s for s in client.get("/api/specs").json()}
    codes = ("card_wallet_art", "card_app_icon", "custom_card_photo", "card_proof_photo")
    assert all(by_code[c]["category"] == "cards" for c in codes)
    assert by_code["card_proof_photo"]["payment_card"] is True
