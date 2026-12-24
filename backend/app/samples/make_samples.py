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
]


def main() -> None:
    OUT.mkdir(exist_ok=True)
    good = astronaut_on_white(6)
    person = {"name": "ASHA SPECIMEN", "dob": "14/08/1996", "number": "ZZZPZ4821Z"}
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
    heic = io.BytesIO()
    good.save(heic, "HEIF", quality=85)
    files["photo_good.heic"] = heic.getvalue()
    files["document_clean.pdf"] = img2pdf.convert([files["document_clean.jpg"]])
    for name, data in files.items():
        (OUT / name).write_bytes(data)
    samples = [{"code": c, "file": f, "title": t, "for": k, "expect": e} for c, f, t, k, e in GALLERY]
    (OUT / "gallery.json").write_text(json.dumps({"fields": person, "samples": samples}, indent=1) + "\n")
    for name in sorted(files):
        print(f"{name}: {len(files[name]) // 1024} KB")


if __name__ == "__main__":
    main()
