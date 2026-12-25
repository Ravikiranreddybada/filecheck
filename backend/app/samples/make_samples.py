"""Make the sample gallery. Run once: uv run python -m app.samples.make_samples

Documents and signatures are made up and marked SPECIMEN. The photo is the public-domain NASA
portrait that ships with scikit-image, placed on a white background (see docs/risks.md, item P1).
The sample photo is upscaled here because we make the sample; we never enlarge a customer's photo.
"""
import io
import json
import random
from pathlib import Path

import cv2
import img2pdf
import numpy as np
import pillow_heif
from PIL import Image, ImageDraw, ImageFilter, ImageFont

pillow_heif.register_heif_opener()
OUT = Path(__file__).with_name("files")
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def astronaut() -> Image.Image:
    from skimage import data

    return Image.fromarray(data.astronaut())


def astronaut_on_white(scale: int) -> Image.Image:
    img = astronaut()
    # Face box found by MediaPipe on this image: x 177, y 82, w 95, h 95.
    cx, top, fw = 224, 82, 95
    mask = Image.new("L", img.size, 0)
    d = ImageDraw.Draw(mask)
    d.ellipse((cx - fw * 0.85, top - fw * 0.62, cx + fw * 0.85, top + fw * 1.25), fill=255)
    d.polygon([(cx - fw * 0.5, top + fw * 1.05), (cx + fw * 0.5, top + fw * 1.05),
               (cx + fw * 1.9, 512), (cx - fw * 1.9, 512)], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(2))
    out = Image.composite(img, Image.new("RGB", img.size, (252, 252, 252)), mask)
    return out.resize((512 * scale, 512 * scale), Image.LANCZOS)


def signature(count: int, ink=(20, 30, 110)) -> Image.Image:
    w, h = 1400, 380 * count + 120
    page = Image.new("RGB", (w, h), (246, 246, 244))
    d = ImageDraw.Draw(page)
    for n in range(count):
        rng = random.Random(7 + n)
        base = 200 + n * 380
        pts = []
        for i in range(260):
            x = 260 + i * 3.4
            y = base + 70 * np.sin(i / 9 + rng.random() * 0.1) * np.cos(i / 31) + 20 * np.sin(i / 3.5)
            pts.append((x, y))
        d.line(pts, fill=ink, width=7, joint="curve")
        d.line([(300, base + 110), (1080, base + 95)], fill=ink, width=6)
    return page.filter(ImageFilter.GaussianBlur(0.6))


def certificate(values: dict, aadhaar: bool = False) -> Image.Image:
    page = Image.new("RGB", (1240, 1754), "white")
    d = ImageDraw.Draw(page)
    big, mid = ImageFont.truetype(BOLD, 44), ImageFont.truetype(FONT, 30)
    d.text((300, 120), "SPECIMEN AADHAAR CARD" if aadhaar else "SPECIMEN CERTIFICATE", font=big, fill="black")
    lines = [f"Name: {values['name']}", f"Date of Birth: {values['dob']}", f"Document No: {values['number']}",
             "Board: Sample Board of Education"]
    if aadhaar:
        lines = [f"Name: {values['name']}", f"Date of Birth: {values['dob']}", "2345 6789 0124",
                 "Made-up card for testing. Not real."]
    lines += [f"Subject {n}    Marks {60 + n * 3}    Grade A" for n in range(1, 7)]
    for n, line in enumerate(lines):
        d.text((140, 320 + n * 90), line, font=mid, fill=(25, 25, 25))
    d.text((380, 1500), "SPECIMEN - NOT A REAL DOCUMENT", font=mid, fill=(150, 0, 0))
    return page


def id_card(values: dict) -> Image.Image:
    """A made-up colour ID card of the ID-1 shape (1.586 wide for each 1 high). Not any real card's design."""
    w, h = 1712, 1080
    grad = np.linspace(0, 1, w, dtype=np.float32)[None, :, None]
    base = (np.array([214, 232, 247], np.float32) * (1 - grad) + np.array([244, 226, 205], np.float32) * grad)
    card = Image.fromarray(np.repeat(base, h, axis=0).astype(np.uint8))
    d = ImageDraw.Draw(card)
    big, mid = ImageFont.truetype(BOLD, 64), ImageFont.truetype(FONT, 48)
    d.rectangle((36, 36, w - 36, 170), fill=(28, 66, 120))  # a light border all round, as real cards have
    d.text((80, 66), "SPECIMEN ID CARD", font=big, fill="white")
    face = astronaut().crop((150, 40, 300, 230)).resize((300, 380), Image.LANCZOS)
    card.paste(face, (w - 380, 260))
    for n, line in enumerate([f"Name: {values['name']}", f"Date of Birth: {values['dob']}",
                              f"Card No: {values['number']}", "Made up for testing. Not real."]):
        d.text((70, 280 + n * 120), line, font=mid, fill=(20, 20, 30))
    d.text((70, 900), "SPECIMEN - NOT A REAL DOCUMENT", font=mid, fill=(150, 0, 0))
    return card


def card_on_table(card: Image.Image, size=(3200, 2400), card_w=2300, tilt=0.04, glare=False,
                  seed=4, table_rgb=(62, 48, 40)) -> Image.Image:
    """The card photographed from a little off straight above, on a dark wooden-ish table (or table_rgb)."""
    W, H = size
    rng = np.random.default_rng(seed)
    table = np.full((H, W, 3), table_rgb, np.float32) + rng.normal(0, 6, (H, W, 3))
    ch = round(card_w / card.width * card.height)
    src = np.array([[0, 0], [card.width, 0], [card.width, card.height], [0, card.height]], np.float32)
    x0, y0 = (W - card_w) / 2, (H - ch) / 2
    k = tilt * card_w
    dst = np.array([[x0 + k, y0], [x0 + card_w - k * 0.3, y0 + k * 0.5], [x0 + card_w, y0 + ch],
                    [x0, y0 + ch - k * 0.4]], np.float32)
    m = cv2.getPerspectiveTransform(src, dst)
    warped = cv2.warpPerspective(np.array(card), m, (W, H), flags=cv2.INTER_CUBIC)
    mask = cv2.warpPerspective(np.full((card.height, card.width), 255, np.uint8), m, (W, H)) > 0
    out = table.copy()
    out[mask] = warped[mask]
    if glare:
        yy, xx = np.mgrid[0:H, 0:W]
        blob = np.exp(-(((xx - W * 0.45) / (W * 0.09)) ** 2 + ((yy - H * 0.45) / (H * 0.09)) ** 2))
        out = out + 400 * blob[..., None] * mask[..., None]
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))


def payment_card(back: bool = False, covered: bool = False) -> Image.Image:
    """A made-up debit card, ID-1 shape. The number is Visa's public test number (4111 1111 1111 1111): it passes
    the Luhn check but no bank issues it. back: the signature panel and CVV side. covered: paper over the middle
    digits, as a customer does for a "check only" card check."""
    w, h = 1712, 1080
    grad = np.linspace(0, 1, w, dtype=np.float32)[None, :, None]
    base = np.array([24, 58, 96], np.float32) * (1 - grad) + np.array([12, 110, 120], np.float32) * grad
    card = Image.fromarray(np.repeat(base, h, axis=0).astype(np.uint8))
    d = ImageDraw.Draw(card)
    big, mid, num = ImageFont.truetype(BOLD, 70), ImageFont.truetype(FONT, 52), ImageFont.truetype(BOLD, 112)
    if back:
        d.rectangle((0, 90, w, 290), fill=(18, 18, 18))  # the magnetic stripe
        d.rectangle((90, 380, 1150, 520), fill=(236, 236, 228))
        d.text((100, 330), "AUTHORISED SIGNATURE - NOT VALID UNLESS SIGNED", font=ImageFont.truetype(FONT, 36),
               fill="white")
        d.text((1200, 420), "CVV 123", font=mid, fill="white")
        d.text((90, 900), "SPECIMEN BANK - made up for testing", font=mid, fill="white")
        return card
    d.text((90, 80), "SPECIMEN BANK", font=big, fill="white")
    d.rounded_rectangle((120, 300, 330, 460), 24, fill=(212, 175, 90))  # the chip
    d.text((110, 560), "4111  1111  1111  1111", font=num, fill="white")
    d.text((900, 760), "VALID THRU 12/29", font=mid, fill="white")
    d.text((110, 880), "ASHA SPECIMEN", font=mid, fill="white")
    if covered:  # a strip of paper over digits 7 to 12, as a customer would hold it
        d.rectangle((640, 540, 1290, 700), fill=(246, 244, 236))
    return card


def wallet_art(size=(2000, 1200), number: bool = False) -> Image.Image:
    """Made-up card art: soft shapes and a bank name, no card details. number: a design that wrongly prints a
    card number and expiry, which the card networks refuse."""
    w, h = size
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    r = 40 + 120 * xx / w
    g = 60 + 80 * yy / h
    b = 140 + 80 * np.sin(xx / w * 3.1)
    img = Image.fromarray(np.clip(np.dstack([r, g, b]), 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(img)
    for i, (cx, cy, rad) in enumerate([(0.75, 0.3, 0.35), (0.85, 0.8, 0.25), (0.15, 0.9, 0.2)]):
        d.ellipse((w * cx - h * rad, h * cy - h * rad, w * cx + h * rad, h * cy + h * rad),
                  outline=(255, 255, 255), width=6 + 2 * i)
    k = h / 969
    d.text((90 * k, 80 * k), "SPECIMEN BANK", font=ImageFont.truetype(BOLD, round(80 * k)), fill="white")
    if number:
        d.text((90 * k, 520 * k), "4111 1111 1111 1111", font=ImageFont.truetype(BOLD, round(96 * k)), fill="white")
        d.text((90 * k, 700 * k), "VALID THRU 12/29", font=ImageFont.truetype(FONT, round(56 * k)), fill="white")
    return img


def rounded_png(img: Image.Image, radius: int = 80) -> bytes:
    """The same art exported with rounded, see-through corners: the wallet wants square ones."""
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, img.width - 1, img.height - 1), radius, fill=255)
    rgba = img.convert("RGBA")
    rgba.putalpha(mask)
    return png(rgba)


def png(img: Image.Image) -> bytes:
    b = io.BytesIO()
    img.save(b, "PNG")
    return b.getvalue()


def custom_photo(text: str = "") -> Image.Image:
    """A landscape photo for a custom card: the astronaut off to one side of a wide scene, so the crop has to
    find the face. text: a web address painted on, which card issuers refuse."""
    face = astronaut().resize((1500, 1500), Image.LANCZOS)
    yy, xx = np.mgrid[0:1500, 0:3200].astype(np.float32)
    scene = Image.fromarray(np.clip(np.dstack([40 + 30 * xx / 3200, 52 + 40 * yy / 1500,
                                               70 + 0 * xx]), 0, 255).astype(np.uint8))
    scene.paste(face, (1650, 0))
    if text:
        ImageDraw.Draw(scene).text((120, 1250), text, font=ImageFont.truetype(BOLD, 110), fill="white")
    return scene


def text_pdf(lines_per_page: list[list[str]]) -> bytes:
    """A PDF with a real text layer, like a statement downloaded from net banking."""
    import pikepdf

    pdf = pikepdf.new()
    font = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1,
                                                BaseFont=pikepdf.Name.Helvetica))
    for lines in lines_per_page:
        ops = ["BT", "/F1 11 Tf", "50 790 Td", "14 TL"]
        for line in lines:
            ops.append("(" + line.replace("\\", "").replace("(", "[").replace(")", "]") + ") '")
        ops.append("ET")
        page = pdf.add_blank_page(page_size=(595, 842))
        page.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font))
        page.Contents = pdf.make_stream("\n".join(ops).encode("latin-1"))
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


def statement_lines(month: int) -> list[str]:
    rows = ["SPECIMEN BANK - ACCOUNT STATEMENT (made up for testing, not real)",
            f"Account holder: ASHA SPECIMEN    Period: 01/{month:02d}/2026 to 28/{month:02d}/2026", ""]
    rng = random.Random(month)
    bal = 52000
    for day in range(1, 29):
        amt = rng.choice([-1, -1, 1]) * rng.randint(200, 9000)
        bal += amt
        rows.append(f"{day:02d}/{month:02d}/2026   UPI/SPECIMEN/{rng.randint(10**5, 10**6)}   "
                    f"{'Dr' if amt < 0 else 'Cr'} {abs(amt):>8}.00   Bal {bal:>9}.00")
    return rows


def phone_photo(img: Image.Image, angle: float, blur: float, shadow: float, noise: float, seed: int) -> Image.Image:
    a = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
    h, w = a.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 0.92)
    out = cv2.warpAffine(a, m, (w, h), borderValue=(110, 120, 130)).astype(np.float32)
    out *= np.linspace(1.0, 1.0 - shadow, w, dtype=np.float32)[None, :, None]
    if blur:
        out = cv2.GaussianBlur(out, (0, 0), blur)
    out += np.random.default_rng(seed).normal(0, noise, out.shape)
    return Image.fromarray(cv2.cvtColor(np.clip(out, 0, 255).astype(np.uint8), cv2.COLOR_BGR2RGB))


def jpg(img: Image.Image, q: int = 90) -> bytes:
    b = io.BytesIO()
    img.save(b, "JPEG", quality=q)
    return b.getvalue()


GALLERY = [
    ("photo_good", "photo_good.jpg", "Good photo (JPG)", "photo", "pass"),
    ("photo_good_heic", "photo_good.heic", "Good photo (iPhone HEIC)", "photo", "pass"),
    ("photo_busy_background", "photo_busy_background.jpg", "Busy background", "photo", "fail"),
    ("photo_too_small", "photo_too_small.jpg", "Too small", "photo", "fail"),
    ("photo_blurry", "photo_blurry.jpg", "Blurry", "photo", "fail"),
    ("signature_good", "signature_good.jpg", "Signature, blue ink", "signature", "pass"),
    ("signature_three", "signature_three.jpg", "Three signatures (UPSC)", "signature", "pass"),
    ("signature_red_ink", "signature_red_ink.jpg", "Red ink", "signature", "fail"),
    ("document_clean", "document_clean.jpg", "Clean scan", "document", "pass"),
    ("document_clean_pdf", "document_clean.pdf", "Clean scan (PDF)", "document", "pass"),
    ("document_phone_photo", "document_phone_photo.jpg", "Phone photo of a page", "document", "pass"),
    ("document_poor", "document_poor.jpg", "Poor phone photo", "document", "pass"),
    ("document_unclear", "document_unclear.jpg", "Very unclear photo", "document", "weak"),
    ("aadhaar_specimen", "aadhaar_specimen.jpg", "Aadhaar (made up)", "document", "fail"),
    ("card_good", "card_good.jpg", "ID card on a table", "document", "pass"),
    ("card_glare", "card_glare.jpg", "ID card with flash glare", "document", "fail"),
    ("card_far", "card_far.jpg", "ID card too far away", "document", "fail"),
    ("pay_card_front", "pay_card_front.jpg", "Debit card, front (test number)", "document", "pass"),
    ("pay_card_covered", "pay_card_covered.jpg", "Debit card, digits covered with paper", "document", "pass"),
    ("pay_card_back", "pay_card_back.jpg", "Debit card, back (CVV showing)", "document", "fail"),
    ("art_good", "art_good.png", "Card art, wider than the card", "image", "pass"),
    ("art_number", "art_number.png", "Card art with a card number on it", "image", "fail"),
    ("art_rounded", "art_rounded.png", "Card art with see-through rounded corners", "image", "fail"),
    ("art_small", "art_small.png", "Card art too small", "image", "fail"),
    ("custom_photo", "custom_photo.jpg", "Wide photo, face to one side", "image", "pass"),
    ("custom_photo_url", "custom_photo_url.jpg", "Photo with a web address on it", "image", "fail"),
    ("statement_text", "statement_text.pdf", "Statement PDF from net banking", "document", "pass"),
    ("statement_scanned", "statement_scanned.pdf", "Scanned statement", "document", "fail"),
]
# Samples made for one spec only. A spec with its own samples shows only those; the rest show the samples
# that have no list here. EXPECT_FOR: a sample whose result differs for one spec (a KYC selfie takes any wall).
ONLY_FOR = {"card_good": ["kyc_id_card"], "card_glare": ["kyc_id_card"], "card_far": ["kyc_id_card"],
            "statement_text": ["kyc_statement_pdf"], "statement_scanned": ["kyc_statement_pdf"],
            "pay_card_front": ["card_proof_photo"], "pay_card_covered": ["card_proof_photo"],
            "pay_card_back": ["card_proof_photo"],
            "art_good": ["card_wallet_art", "card_app_icon"], "art_number": ["card_wallet_art"],
            "art_rounded": ["card_wallet_art", "card_app_icon"], "art_small": ["card_wallet_art"],
            "custom_photo": ["custom_card_photo"], "custom_photo_url": ["custom_card_photo"]}
EXPECT_FOR = {"photo_busy_background": {"kyc_selfie": "pass"}}


def main() -> None:
    OUT.mkdir(exist_ok=True)
    good = astronaut_on_white(6)
    person = {"name": "ASHA SPECIMEN", "dob": "14/08/1996", "number": "ABCPS4821K"}
    files = {
        "photo_good.jpg": jpg(good),
        "photo_too_small.jpg": jpg(astronaut_on_white(1)),
        "photo_busy_background.jpg": jpg(astronaut().resize((3072, 3072), Image.LANCZOS)),
        "photo_blurry.jpg": jpg(good.filter(ImageFilter.GaussianBlur(18))),
        "signature_good.jpg": jpg(signature(1)),
        "signature_three.jpg": jpg(signature(3)),
        "signature_red_ink.jpg": jpg(signature(1, ink=(190, 20, 20))),
        "document_clean.jpg": jpg(certificate(person)),
        "document_phone_photo.jpg": jpg(phone_photo(certificate(person), 2.5, 1.2, 0.35, 8, 1)),
        "document_poor.jpg": jpg(phone_photo(certificate(person), 6, 2.6, 0.6, 18, 2), 70),
        "document_unclear.jpg": jpg(phone_photo(certificate(person), 4, 4.2, 0.55, 30, 3), 40),
        "aadhaar_specimen.jpg": jpg(certificate(person, aadhaar=True)),
    }
    card = id_card(person)
    files["card_good.jpg"] = jpg(card_on_table(card))
    files["card_glare.jpg"] = jpg(card_on_table(card, glare=True))
    files["card_far.jpg"] = jpg(card_on_table(card, size=(1600, 1200), card_w=600))
    files["pay_card_front.jpg"] = jpg(card_on_table(payment_card(), seed=6))
    files["pay_card_covered.jpg"] = jpg(card_on_table(payment_card(covered=True), seed=7))
    files["pay_card_back.jpg"] = jpg(card_on_table(payment_card(back=True), seed=8,
                                                           table_rgb=(206, 200, 188)))
    art = wallet_art()
    files["art_good.png"] = png(art)
    files["art_number.png"] = png(wallet_art(number=True))
    files["art_rounded.png"] = rounded_png(art.resize((1536, 969), Image.LANCZOS))
    files["art_small.png"] = png(wallet_art(size=(800, 505)))
    files["custom_photo.jpg"] = jpg(custom_photo())
    files["custom_photo_url.jpg"] = jpg(custom_photo("www.example.com"))
    files["statement_text.pdf"] = text_pdf([statement_lines(m) for m in (9, 10, 11)])
    heic = io.BytesIO()
    good.save(heic, "HEIF", quality=85)
    files["photo_good.heic"] = heic.getvalue()
    files["document_clean.pdf"] = img2pdf.convert([files["document_clean.jpg"]])
    files["statement_scanned.pdf"] = img2pdf.convert([jpg(phone_photo(certificate(person), 1, 0.8, 0.2, 5, 5))])
    for name, data in files.items():
        (OUT / name).write_bytes(data)
    samples = [{"code": c, "file": f, "title": t, "for": k, "expect": e}
               | ({"specs": ONLY_FOR[c]} if c in ONLY_FOR else {})
               | ({"expect_for": EXPECT_FOR[c]} if c in EXPECT_FOR else {}) for c, f, t, k, e in GALLERY]
    (OUT / "gallery.json").write_text(json.dumps({"fields": person, "samples": samples}, indent=1) + "\n")
    for name in sorted(files):
        print(f"{name}: {len(files[name]) // 1024} KB")


if __name__ == "__main__":
    main()
