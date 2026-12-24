"""Make fake documents with known answers. No real person's data."""
import random
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
NAMES = ["ASHA SPECIMEN", "RAVI SAMPLE", "MEENA TESTER", "KIRAN EXAMPLE", "DEEPA MOCKUP"]
PAGE = (1240, 1754)  # A4 at 150 DPI


def fields(i):
    rng = random.Random(i)
    return {
        "name": NAMES[i % len(NAMES)],
        "dob": f"{rng.randint(1, 28):02d}/{rng.randint(1, 12):02d}/{rng.randint(1975, 2006)}",
        "number": "ZZZPZ" + str(rng.randint(1000, 9999)) + "Z",
    }


def clean_page(values):
    page = Image.new("RGB", PAGE, "white")
    draw = ImageDraw.Draw(page)
    big, mid = ImageFont.truetype(FONT, 44), ImageFont.truetype(FONT, 30)
    draw.text((330, 120), "SPECIMEN CERTIFICATE", font=big, fill="black")
    lines = [f"Name: {values['name']}", f"Date of Birth: {values['dob']}",
             f"Document No: {values['number']}", "Board: Sample Board of Education"]
    lines += [f"Subject {n}    Marks {60 + n * 3}    Grade A" for n in range(1, 9)]
    for n, line in enumerate(lines):
        draw.text((140, 320 + n * 90), line, font=mid, fill=(25, 25, 25))
    return cv2.cvtColor(np.array(page), cv2.COLOR_RGB2BGR)


def phone_photo(img, angle, blur, shadow, noise, seed):
    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 0.92)
    out = cv2.warpAffine(img, m, (w, h), borderValue=(110, 120, 130)).astype(np.float32)
    out *= np.linspace(1.0, 1.0 - shadow, w, dtype=np.float32)[None, :, None]
    if blur:
        out = cv2.GaussianBlur(out, (0, 0), blur)
    out += np.random.default_rng(seed).normal(0, noise, out.shape)
    return np.clip(out, 0, 255).astype(np.uint8)


LEVELS = {"clean": (0, 0, 0, 0), "medium": (2.5, 1.2, 0.35, 8), "poor": (6, 2.6, 0.6, 18)}


def dataset(per_level=5):
    for level, args in LEVELS.items():
        for i in range(per_level):
            values = fields(i)
            yield level, values, phone_photo(clean_page(values), *args, seed=i)
