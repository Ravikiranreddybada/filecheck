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


# ---------- Banking and KYC (debit and credit cards, loans, fintech accounts) ----------
# What an Indian card issuer or lender asks a customer to upload, and where each number comes from:
# - RBI KYC Directions: a live photo of the customer, and the PAN or ID card photographed "in proper light so
#   that they are clearly readable". Liveness and the face match are the lender's own SDK; we do not claim them.
# - CERSAI Central KYC Registry Operating Guidelines 2016 (Annex 3 of the SEBI circular of 21-07-2016):
#   photo 200 x 230 px, 20-50 KB; scans at 150-200 DPI; .jpg/.jpeg/.tif/.pdf; 350 KB a record at most.
# - HyperVerge India KYC API "Input Image Constraints": the ID card image at least 800 px wide, JPEG quality
#   above 80, and the card's own shape kept.
# - Protean (NSDL) PAN: 3.5 x 2.5 cm photo (197 x 276 px) and 2 x 4.5 cm signature (354 x 157 px) at 200 DPI,
#   50 KB at most. Only third-party pages give these, so both stay "needs_check" (not for sale) until
#   Protean's own page is read.
CKYC_SOURCE = "https://www.sebi.gov.in/sebi_data/commondocs/21072016_Annex3_p.pdf"
KYC_API_SOURCE = "https://github.com/hyperverge/kyc-india-rest-api#input-image-constraints"
SEED += [
    {
        "code": "kyc_selfie", "name": "KYC selfie, 3:4 (card or loan app)", "category": "kyc", "country": "India",
        "kind": "photo", "price_paise": 1900, "status": "our_rule", "checked_on": "2026-12-25",
        "source_url": "https://www.rbi.org.in/CommonPerson/english/scripts/notification.aspx?id=2607",
        # 3:4 portrait, the shape KYC selfie screens use. Any plain-enough scene: the face is what is checked.
        "rules": {"accept": PHOTO_IN, "allowed": ["crop", "resize", "compress"], "background": "any",
                  "head_ratio": [0.45, 0.60], "output": {"format": "JPEG", "width": 900, "height": 1200,
                                                         "min_kb": 60, "max_kb": 500}},
        "form_fields": [PERSON],
    },
    {
        "code": "ckyc_photo", "name": "CKYC photo (bank KYC record)", "category": "kyc", "country": "India",
        "kind": "photo", "price_paise": 1900, "status": "verified", "checked_on": "2026-12-25",
        "source_url": CKYC_SOURCE,
        # Size and KB from CERSAI; the head share is our passport-size rule (CERSAI gives none).
        "rules": {"accept": PHOTO_IN, "allowed": ["crop", "resize", "compress"], "background": "light",
                  "head_ratio": [0.70, 0.80], "output": {"format": "JPEG", "width": 200, "height": 230,
                                                         "min_kb": 20, "max_kb": 50}},
        "form_fields": [PERSON],
    },
    {
        "code": "pan_photo", "name": "PAN application photo (Protean)", "category": "kyc", "country": "India",
        "kind": "photo", "price_paise": 1900, "status": "needs_check", "checked_on": "2026-12-25",
        "source_url": "https://ilovephoto.in/blog/pan-card-photo-size.html",
        "rules": {"accept": PHOTO_IN, "allowed": ["crop", "resize", "compress"], "background": "white",
                  "head_ratio": [0.70, 0.80], "output": {"format": "JPEG", "width": 197, "height": 276,
                                                         "min_kb": 5, "max_kb": 50}},
        "form_fields": [PERSON],
    },
    {
        "code": "pan_signature", "name": "PAN application signature (Protean)", "category": "kyc",
        "country": "India", "kind": "signature", "price_paise": 1900, "status": "needs_check",
        "checked_on": "2026-12-25", "source_url": "https://ilovephoto.in/blog/pan-card-photo-size.html",
        "rules": {"accept": PHOTO_IN, "allowed": ["crop", "clean", "compress"], "ink_fill": [0.80, 0.90],
                  "signatures": 1, "output": {"format": "JPEG", "width": 354, "height": 157, "min_kb": 2,
                                              "max_kb": 50}},
        "form_fields": [PERSON],
    },
    {
        "code": "bank_signature", "name": "Signature for a card or bank form", "category": "kyc",
        "country": "India", "kind": "signature", "price_paise": 1900, "status": "our_rule",
        "checked_on": "2026-12-25", "source_url": CKYC_SOURCE,
        # CERSAI: the signature is cropped on its own; inside the 350 KB a KYC record may use.
        "rules": {"accept": PHOTO_IN, "allowed": ["crop", "clean", "compress"], "ink_fill": [0.80, 0.90],
                  "signatures": 1, "output": {"format": "JPEG", "max_width": 600, "min_kb": 5, "max_kb": 50}},
        "form_fields": [PERSON],
    },
    {
        "code": "kyc_id_card", "name": "PAN or ID card image, colour (KYC)", "category": "kyc", "country": "India",
        "kind": "document", "price_paise": 2900, "status": "our_rule", "checked_on": "2026-12-25",
        "source_url": KYC_API_SOURCE,
        # A colour JPEG of the card alone, flattened, at least 800 px wide, quality 80 or more. Aadhaar is
        # still refused (rule R10): lenders take it through Aadhaar OTP or offline XML, not from us.
        "rules": {"accept": PHOTO_IN, "allowed": ["crop", "straighten", "compress"],
                  "fields": ["name", "dob", "number"], "reject_aadhaar": True,
                  "output": {"format": "JPEG", "min_width": 800, "max_width": 1600, "min_quality": 80,
                             "min_kb": 40, "max_kb": 500}},
        "form_fields": [PERSON],
    },
    {
        "code": "kyc_statement_pdf", "name": "Bank statement or salary slip PDF (check only)", "category": "kyc",
        "country": "India", "kind": "document", "price_paise": 1900, "status": "our_rule",
        "checked_on": "2026-12-25", "source_url": "",
        # Check only: the lender's statement reader needs the original text PDF, so we never rebuild it.
        "rules": {"accept": ["pdf"], "allowed": [], "check_only": True, "max_pages": 50, "fields": [],
                  "output": {"format": "PDF", "max_kb": 5120}},
        "form_fields": [PERSON, {"name": "size_limit_kb", "label": "The lender's upload limit", "type": "select",
                                 "options": [1024, 2048, 5120, 10240], "default": 5120, "required": True}],
    },
]


# ---------- Card issuers and fintechs (docs/research/fintech-cards.md) ----------
# Each card file has its own fixed shape:
# - Wallet card art: 1536 x 969 px PNG (ID-1, 1.585 : 1), RGB, square corners, no transparency, under 3 MB, no
#   card number, name or expiry (the wallet adds the last 4). The same spec at Visa (VTS), Mastercard (MDES),
#   Lithic, Cross River, Increase and Mbanq.
# - App icon sent with it: 100 x 100 px PNG (1 : 1).
# - Custom card photo (card design studios): 840 x 840 px at least, 50 KB to 10 MB, cut to the card shape.
#   Banks differ in detail, so it is our rule.
# - Card photo for an ownership check: front only, first 6 and last 4 digits at most (PCI DSS). We mask the
#   middle digits, or check the customer covered them. The original is deleted at once (rule R13).
WALLET_SOURCE = "https://docs.lithic.com/docs/about-digital-wallets"
SEED += [
    {
        "code": "card_wallet_art", "name": "Card art for Apple Pay and Google Pay (1536 x 969 PNG)",
        "category": "cards", "country": "", "kind": "image", "price_paise": 4900, "status": "verified",
        "checked_on": "2026-12-25", "source_url": WALLET_SOURCE,
        "rules": {"accept": ["png", "jpeg"], "allowed": ["crop", "resize"], "artwork": "wallet",
                  "forbid_card_data": True,
                  "output": {"format": "PNG", "width": 1536, "height": 969, "max_kb": 3072, "no_alpha": True}},
        "form_fields": [],
    },
    {
        "code": "card_app_icon", "name": "App icon for card art (100 x 100 PNG)", "category": "cards",
        "country": "", "kind": "image", "price_paise": 1900, "status": "verified", "checked_on": "2026-12-25",
        "source_url": "https://docs.crossriver.com/concepts/cards/issuing-models/integrated-issuing/"
                      "digital-wallet-tokenization/digital-card-art",
        "rules": {"accept": ["png", "jpeg"], "allowed": ["crop", "resize"], "artwork": "icon",
                  "output": {"format": "PNG", "width": 100, "height": 100, "max_kb": 512, "no_alpha": True}},
        "form_fields": [],
    },
    {
        "code": "custom_card_photo", "name": "Photo for a custom debit or credit card", "category": "cards",
        "country": "", "kind": "image", "price_paise": 1900, "status": "our_rule", "checked_on": "2026-12-25",
        "source_url": "https://www.wellsfargo.com/help/credit-cards/card-design-studio-faqs/",
        "rules": {"accept": PHOTO_IN, "allowed": ["crop", "resize", "compress"], "artwork": "card_photo",
                  "ratio": 85.60 / 53.98, "forbid_personal_text": True,
                  "output": {"format": "JPEG", "min_side": 840, "max_side": 2400, "min_kb": 50, "max_kb": 10240}},
        "form_fields": [PERSON],
    },
    {
        "code": "card_proof_photo", "name": "Photo of your card, digits hidden (card check)", "category": "cards",
        "country": "", "kind": "document", "price_paise": 2900, "status": "our_rule", "checked_on": "2026-12-25",
        # PCI SSC FAQ 1091: first 6 and last 4 is the format every card brand accepts.
        "source_url": "https://blog.pcisecuritystandards.org/8-digit-bins-and-pci-dss-what-you-need-to-know",
        "rules": {"accept": PHOTO_IN, "allowed": ["crop", "straighten", "mask", "compress"], "payment_card": True,
                  "fields": [], "mask_mode": "we_mask",
                  "output": {"format": "JPEG", "min_width": 800, "max_width": 1600, "min_quality": 80,
                             "min_kb": 30, "max_kb": 500}},
        "form_fields": [PERSON, {"name": "mask_mode", "label": "Card number", "type": "select",
                                 "options": ["we_mask", "check_only"], "default": "we_mask", "required": True,
                                 "option_labels": {"we_mask": "We hide the middle digits for you",
                                                   "check_only": "I covered them with paper (check only)"}}],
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
