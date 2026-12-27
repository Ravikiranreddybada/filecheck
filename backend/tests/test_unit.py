"""Unit tests: state moves, crypto, masking, compression, upload checks, settings safety."""
import io
from datetime import timedelta

import pytest
from PIL import Image

from app.agent.mask import mask
from app.core import crypto
from app.core.config import Settings
from app.media import jpeg
from app.media.files import BadFile, check_upload, load_image
from app.orders.states import ITEM_MOVES, ORDER_MOVES, IllegalMove, move_item, move_order
from tests.conftest import SAMPLES


class FakeItem:
    def __init__(self, state):
        self.state, self.order_id, self.id = state, "o1", "i1"


class FakeDb:
    def __init__(self):
        self.added = []

    def add(self, x):
        self.added.append(x)

    def execute(self, stmt, params=None):  # states.move_* announces the change (pg_notify)
        self.added.append(("execute", str(stmt), params))


def test_every_target_state_is_known():
    for moves in (ITEM_MOVES, ORDER_MOVES):
        for targets in moves.values():
            assert targets <= set(moves)


def test_legal_item_move_writes_an_event():
    db, item = FakeDb(), FakeItem("waiting_file")
    move_item(db, item, "checking", "customer", "file uploaded")
    assert item.state == "checking"
    assert db.added[0].from_state == "waiting_file" and db.added[0].to_state == "checking"
    assert db.added[1][0] == "execute" and "pg_notify" in db.added[1][1]  # live page told


@pytest.mark.parametrize("start,to", [("waiting_file", "approved"), ("delivered", "refunded"),
                                      ("ready", "delivered"), ("removed", "checking")])
def test_illegal_item_moves_are_refused(start, to):
    item = FakeItem(start)
    with pytest.raises(IllegalMove):
        move_item(FakeDb(), item, to, "x")
    assert item.state == start


def test_order_cannot_skip_payment():
    order = FakeItem("open")
    order.id = "o1"
    with pytest.raises(IllegalMove):
        move_order(FakeDb(), order, "paid", "x")
    move_order(FakeDb(), order, "awaiting_payment", "x")
    move_order(FakeDb(), order, "expired", "x")
    move_order(FakeDb(), order, "paid", "x")  # late payment still opens it
    assert order.state == "paid"


def test_encrypt_round_trip_and_hash_is_stable():
    enc = crypto.encrypt("9876543210")
    assert "9876543210" not in enc and crypto.decrypt(enc) == "9876543210"
    assert crypto.keyed_hash("a") == crypto.keyed_hash("a") != crypto.keyed_hash("b")
    assert crypto.decrypt_json(crypto.encrypt_json({"x": 1})) == {"x": 1}


def test_signed_token_ends_and_cannot_be_changed():
    t = crypto.sign({"cid": "c1"}, "secret", timedelta(minutes=1))
    assert crypto.unsign(t, "secret")["cid"] == "c1"
    with pytest.raises(Exception):  # noqa: B017 - any refusal is fine
        crypto.unsign(t, "other-secret")
    with pytest.raises(Exception):  # noqa: B017
        crypto.unsign(t[:-2] + ("AA" if t[-2:] != "AA" else "BB"), "secret")
    old = crypto.sign({"cid": "c1"}, "secret", timedelta(seconds=-1))
    with pytest.raises(Exception):  # noqa: B017
        crypto.unsign(old, "secret")


@pytest.mark.parametrize("raw,hidden", [
    ("my number is 9876543210", "9876543210"),
    ("mail me at asha@example.com", "asha@example.com"),
    ("aadhaar 1234 5678 9012", "1234 5678 9012"),
    ("PAN ABCDE1234F", "ABCDE1234F"),
])
def test_mask_hides_numbers_emails_and_ids(raw, hidden):
    assert hidden not in mask(raw)


def test_mask_keeps_ordinary_words():
    assert mask("I need an Indian passport photo") == "I need an Indian passport photo"


def _photo(w=1200, h=1500, noise=True) -> Image.Image:
    import numpy as np

    rng = np.random.default_rng(1)
    arr = rng.integers(0, 255, (h, w, 3), dtype=np.uint8) if noise else np.full((h, w, 3), 200, np.uint8)
    return Image.fromarray(arr)


def test_compress_lands_inside_the_kb_range():
    img = Image.open(SAMPLES / "photo_good.jpg").convert("RGB").resize((630, 810))
    data = jpeg.fit_jpeg(img, 50, 100)
    assert data is not None and 50 * 1024 <= len(data) <= 100 * 1024


def test_compress_never_pads_to_reach_a_minimum():
    flat = _photo(100, 100, noise=False)
    assert jpeg.fit_jpeg(flat, 50, 100) is None


def _jpeg_bytes(img: Image.Image) -> bytes:
    b = io.BytesIO()
    img.save(b, "JPEG", quality=90)
    return b.getvalue()


def test_fake_jpeg_is_rejected():
    with pytest.raises(BadFile):
        check_upload(b"\xff\xd8\xff" + b"<script>alert(1)</script>" * 10, ["jpeg"], 10_000_000)


def test_text_file_named_jpg_is_rejected():
    with pytest.raises(BadFile):
        check_upload(b"hello world, not an image", ["jpeg", "png"], 10_000_000)


def test_file_over_the_byte_limit_is_rejected():
    data = _jpeg_bytes(_photo(800, 800))
    with pytest.raises(BadFile):
        check_upload(data, ["jpeg"], len(data) - 1)


def test_type_not_allowed_by_spec_is_rejected():
    b = io.BytesIO()
    _photo(100, 100).save(b, "PNG")
    with pytest.raises(BadFile):
        check_upload(b.getvalue(), ["jpeg"], 10_000_000)


def test_huge_pixel_count_is_rejected():
    big = _jpeg_bytes(_photo(4000, 4000, noise=False))
    with pytest.raises(BadFile, match="too large"):
        check_upload(big, ["jpeg"], 50_000_000, max_pixels=10_000_000)
    with pytest.raises(BadFile):
        load_image(big, max_pixels=10_000_000)


def test_prod_refuses_dev_secrets():
    with pytest.raises(RuntimeError, match="secret_key"):
        Settings(env="prod").check_safe()


def test_prod_refuses_blank_secrets():
    """A copied .env.example with "SECRET_KEY=" left blank must not start in prod."""
    s = Settings(env="prod", secret_key="", pii_key=Settings().pii_key.replace("A", "B"),
                 agent_token_secret="y" * 40, razorpay_webhook_secret="w" * 20, whatsapp_app_secret="a" * 20,
                 whatsapp_verify_token="short")
    with pytest.raises(RuntimeError, match="secret_key, whatsapp_verify_token"):
        s.check_safe()


@pytest.mark.parametrize("given", ["postgres://u:p@h:5432/d", "postgresql://u:p@h:5432/d",
                                   "postgresql+psycopg://u:p@h:5432/d"])
def test_database_url_gets_psycopg_driver(given):
    """Render hands out postgres:// URLs (render.yaml); SQLAlchemy needs the psycopg driver named."""
    assert Settings(database_url=given).database_url == "postgresql+psycopg://u:p@h:5432/d"


def test_prod_refuses_live_razorpay_keys():
    s = Settings(env="prod", secret_key="x" * 40, pii_key=Settings().pii_key.replace("A", "B"),
                 agent_token_secret="y" * 40, razorpay_webhook_secret="w" * 20, whatsapp_app_secret="a" * 20,
                 whatsapp_verify_token="v" * 20, payment_provider="razorpay", razorpay_key_id="rzp_live_123")
    with pytest.raises(RuntimeError, match="TEST"):
        s.check_safe()


def _jpeg(size, orientation=None) -> bytes:
    img, exif, out = Image.new("RGB", size, "white"), Image.Exif(), io.BytesIO()
    if orientation:
        exif[0x0112] = orientation
    img.save(out, "JPEG", exif=exif)
    return out.getvalue()


@pytest.mark.parametrize("max_side,expected", [(0, (4000, 2000)), (1000, (1000, 500)), (5000, (4000, 2000))])
def test_decode_limit_shrinks_only_bigger_images(max_side, expected):
    assert load_image(_jpeg((4000, 2000)), 50_000_000, max_side).image.size == expected


def test_decode_limit_keeps_the_phone_rotation():
    loaded = load_image(_jpeg((4000, 2000), orientation=6), 50_000_000, 1000)
    assert loaded.image.size == (500, 1000) and loaded.had_rotation


def test_decode_limit_applies_to_a_huge_pdf_page():
    from app.media.document import pages_from

    out = io.BytesIO()
    Image.new("RGB", (6000, 3000), "white").save(out, "PDF", resolution=72)
    [page] = pages_from(out.getvalue(), "pdf", 1, 50_000_000, 3200)
    assert max(page.size) <= 3201
