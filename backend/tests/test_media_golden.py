"""Golden files (plan 11): every gallery sample through the real pipeline. Outputs are measured, not viewed."""
import io
import json

import pytest
from PIL import Image

from app.media import pipeline
from app.media.files import has_exif
from app.specs.catalog import SEED
from tests.conftest import GALLERY_FIELDS, SAMPLES

SPEC_FOR = {"photo": "in_passport_photo", "signature": "in_passport_signature", "document": "id_certificate_pdf"}
GALLERY = json.loads((SAMPLES / "gallery.json").read_text())["samples"]
RULES = {s["code"]: s["rules"] for s in SEED}
SPEC_OF_SAMPLE = {"signature_three": "upsc_signature"}  # the UPSC rule wants three signatures


def spec_of(sample: dict) -> str:
    return (sample.get("specs") or [None])[0] or SPEC_OF_SAMPLE.get(sample["code"]) or SPEC_FOR[sample["for"]]


def run(sample: dict, spec_code: str | None = None, options: dict | None = None):
    rules = RULES[spec_code or spec_of(sample)]
    opts = options if options is not None else ({"size_limit_kb": 200} if sample["for"] == "document" else {})
    return pipeline.process(sample["for"], rules, (SAMPLES / sample["file"]).read_bytes(), opts, is_sample=True)


@pytest.mark.parametrize("sample", GALLERY, ids=[s["code"] for s in GALLERY])
def test_sample_gives_its_expected_result(sample):
    o = run(sample)
    if sample["expect"] == "fail":
        assert not o.input_ok, [c for c in o.input_checks]
        assert o.customer_fix, "a failed file must come with a clear fix for the customer"
        assert o.output is None
    elif sample["expect"] == "weak":
        assert o.input_ok
        assert o.weak or o.staff_reason, "a weak result must go to staff"
    else:
        assert o.input_ok, [c for c in o.input_checks if not c.passed]
        assert o.output_ok, [c for c in o.output_checks if not c.passed]


@pytest.mark.parametrize(("sample", "spec"), [(s, spec) for s in GALLERY for spec in s.get("expect_for", {})],
                         ids=[f"{s['code']}-{spec}" for s in GALLERY for spec in s.get("expect_for", {})])
def test_sample_gives_its_other_result_for_one_spec(sample, spec):
    o = run(sample, spec)
    assert o.output_ok == (sample["expect_for"][spec] == "pass"), [c for c in o.input_checks if not c.passed]


@pytest.mark.parametrize("code", ["photo_good", "photo_good_heic"])
def test_india_photo_output_meets_the_spec(code):
    o = run(next(s for s in GALLERY if s["code"] == code))
    out = RULES["in_passport_photo"]["output"]
    img = Image.open(io.BytesIO(o.output))
    assert img.format == "JPEG" and img.size == (out["width"], out["height"])
    assert out["min_kb"] * 1024 <= len(o.output) <= out["max_kb"] * 1024
    assert not has_exif(o.output), "hidden data such as location must be removed"
    assert o.preview and len(o.preview) < len(o.output)


def test_signature_output_meets_the_spec():
    o = run(next(s for s in GALLERY if s["code"] == "signature_good"))
    out = RULES["in_passport_signature"]["output"]
    img = Image.open(io.BytesIO(o.output))
    assert img.format == "JPEG" and img.width <= out["max_width"]
    assert len(o.output) <= out["max_kb"] * 1024


@pytest.mark.parametrize("limit", [100, 200, 500])
def test_document_pdf_fits_the_chosen_limit(limit):
    o = run(next(s for s in GALLERY if s["code"] == "document_clean"), options={"size_limit_kb": limit})
    assert o.output[:5] == b"%PDF-" and len(o.output) <= limit * 1024
    assert o.output_ok


@pytest.mark.parametrize("code", ["document_clean", "document_clean_pdf", "document_phone_photo"])
def test_ocr_reads_the_specimen_fields(code):
    o = run(next(s for s in GALLERY if s["code"] == code))
    assert o.fields == GALLERY_FIELDS


def test_aadhaar_is_rejected_and_marked_for_deletion():
    o = run(next(s for s in GALLERY if s["code"] == "aadhaar_specimen"))
    assert not o.input_ok and o.delete_now
    assert "aadhaar" in o.customer_fix.lower()


def test_uk_photo_is_check_only_and_not_cropped():
    sample = next(s for s in GALLERY if s["code"] == "photo_good")
    o = run(sample, "uk_passport_photo")
    assert o.input_ok
    src = Image.open(SAMPLES / sample["file"])
    assert Image.open(io.BytesIO(o.output)).size == src.size, "rule R2: UK photos are not cropped or resized"


def test_photo_too_small_is_never_enlarged():
    o = run(next(s for s in GALLERY if s["code"] == "photo_too_small"))
    assert not o.input_ok and o.output is None


def test_three_signatures_are_refused_for_a_one_signature_spec():
    o = run(next(s for s in GALLERY if s["code"] == "signature_three"), "in_passport_signature")
    assert not o.input_ok and "1 signature" in o.customer_fix
