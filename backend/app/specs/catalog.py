"""Seed data for the spec records (plan section 4). Specs live in the database; this only fills it once.

Only status "verified" or "our_rule" can be sold. A rule change makes a new version, so an old order
keeps the rules it was sold with.
"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Spec

PERSON = {"name": "person_label", "label": "Whose file is this? (first name only)", "type": "text",
          "required": False, "max_length": 40}
PHOTO_IN = ["jpeg", "png", "heic", "webp"]

SEED: list[dict] = [
    {
        "code": "in_passport_photo", "name": "India passport photo", "category": "passport_visa",
        "country": "India", "kind": "photo", "price_paise": 4900, "status": "verified", "checked_on": "2026-12-23",
        "source_url": "https://eoiyerevan.gov.in/pdf/Guidelines%20for%20ICAO%20Compliant%20Photographs%20for%20Passport%20Applications.pdf",
        "rules": {"accept": PHOTO_IN, "allowed": ["crop", "resize", "compress"], "background": "white",
                  "head_ratio": [0.80, 0.85], "output": {"format": "JPEG", "width": 630, "height": 810,
                                                         "min_kb": 50, "max_kb": 100}},
        "form_fields": [PERSON],
    },
    {
        "code": "in_passport_signature", "name": "India passport signature", "category": "passport_visa",
        "country": "India", "kind": "signature", "price_paise": 4900, "status": "verified",
        "checked_on": "2026-12-23",
        "source_url": "https://www.eoiparis.gov.in/content/Practical_Guidelines_Uploading_Photo_Signature_29_April_26.pdf",
        "rules": {"accept": PHOTO_IN, "allowed": ["crop", "clean", "compress"], "ink_fill": [0.80, 0.85],
                  "signatures": 1, "output": {"format": "JPEG", "max_width": 600, "min_kb": 1, "max_kb": 100}},
        "form_fields": [PERSON],
    },
    {
        "code": "us_visa_photo", "name": "US visa photo", "category": "passport_visa", "country": "United States",
        "kind": "photo", "price_paise": 4900, "status": "needs_check", "checked_on": "2026-12-23",
        "source_url": "https://travel.state.gov/content/travel/en/us-visas/visa-information-resources/photos/digital-image-requirements.html",
        "rules": {"accept": PHOTO_IN, "allowed": ["crop", "resize", "compress"], "background": "white",
                  "head_ratio": [0.50, 0.69], "output": {"format": "JPEG", "width": 600, "height": 600,
                                                         "min_kb": 1, "max_kb": 240}},
        "form_fields": [PERSON],
    },
    {
        "code": "uk_passport_photo", "name": "UK passport photo (check only)", "category": "passport_visa",
        "country": "United Kingdom", "kind": "photo", "price_paise": 4900, "status": "verified",
        "checked_on": "2026-12-23", "source_url": "https://www.gov.uk/photos-for-passports/rules-for-digital-photos",
        "rules": {"accept": PHOTO_IN, "allowed": [], "check_only": True, "background": "light",
                  "output": {"format": "JPEG", "min_width": 600, "min_height": 750, "min_kb": 50,
                             "max_kb": 10240}},
        "form_fields": [PERSON],
    },
    {
        "code": "upsc_photo", "name": "UPSC exam photo", "category": "exam", "country": "India", "kind": "photo",
        "price_paise": 2900, "status": "needs_check", "checked_on": "2026-12-23",
        "source_url": "https://www.sanskritiias.com/uploaded_files/pdf/instruction-photo-signature-upload-upsc.pdf",
        "rules": {"accept": PHOTO_IN, "allowed": ["crop", "resize", "compress"], "background": "white",
                  "head_ratio": [0.75, 0.85], "output": {"format": "JPEG", "width": 413, "height": 531,
                                                         "min_kb": 20, "max_kb": 200}},
        "form_fields": [PERSON],
    },
    {
        "code": "upsc_signature", "name": "UPSC exam signature (three signatures)", "category": "exam",
        "country": "India", "kind": "signature", "price_paise": 2900, "status": "needs_check",
        "checked_on": "2026-12-23",
        "source_url": "https://www.sanskritiias.com/uploaded_files/pdf/instruction-photo-signature-upload-upsc.pdf",
        "rules": {"accept": PHOTO_IN, "allowed": ["crop", "resize", "compress"], "ink_fill": [0.80, 0.90],
                  "signatures": 3, "output": {"format": "JPEG", "min_width": 350, "max_width": 500,
                                              "min_kb": 20, "max_kb": 100}},
        "form_fields": [PERSON],
    },
    {
        "code": "ssc_signature", "name": "SSC exam signature", "category": "exam", "country": "India",
        "kind": "signature", "price_paise": 2900, "status": "unverified", "checked_on": "",
        "source_url": "",
        "rules": {"accept": PHOTO_IN, "allowed": ["crop", "resize", "compress"], "ink_fill": [0.80, 0.90],
                  "signatures": 1, "output": {"format": "JPEG", "max_width": 500, "min_kb": 10, "max_kb": 20}},
        "form_fields": [PERSON],
    },
    {
        "code": "id_certificate_pdf", "name": "ID or certificate PDF (A4)", "category": "document",
        "country": "India", "kind": "document", "price_paise": 3900, "status": "our_rule",
        "checked_on": "2026-12-23", "source_url": "",
        "rules": {"accept": ["jpeg", "png", "heic", "webp", "pdf"], "allowed": ["straighten", "clean", "compress"],
                  "fields": ["name", "dob", "number"], "reject_aadhaar": True, "max_pages": 5,
                  "output": {"format": "PDF", "page": "A4"}},
        "form_fields": [PERSON, {"name": "size_limit_kb", "label": "PDF size limit", "type": "select",
                                 "options": [100, 200, 500, 1024], "default": 200, "required": True}],
    },
]


def seed(db: Session) -> int:
    """Insert seed specs that are missing. Never overwrites a spec staff changed."""
    added = 0
    for row in SEED:
        if db.scalar(select(Spec).where(Spec.code == row["code"])) is None:
            db.add(Spec(**row))
            added += 1
    db.flush()
    return added
