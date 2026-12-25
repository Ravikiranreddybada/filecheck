"""Card artwork: what a card issuer or fintech sends to the card network, and a cardholder's own card photo.

Three kinds of file, each with its own fixed shape (rules["artwork"]):
- "wallet": the card image Apple Pay, Google Pay and Samsung Pay show. Visa Token Service and Mastercard MDES
  take a 1536 x 969 px PNG (the ISO ID-1 card shape, 1.585 : 1), RGB, square corners (the wallet rounds them),
  no transparency, under 3 MB, and with no card number, name or expiry on it.
- "icon": the issuer's app icon sent with the card art, 100 x 100 px PNG (1 : 1).
- "card_photo": a cardholder's own photo for a custom debit or credit card (card design studios): at least
  840 x 840 px, 50 KB to 10 MB. We cut it to the card's own shape so the customer sees what will print, and
  refuse visible personal numbers, web or email addresses, which issuers reject.

Smart crop: the crop window has the target shape and is as large as the image allows. With faces in view it is
centred on them and keeps every face whole where it can; with none, it goes where the detail (edges) is, with a
small pull to the centre.
We crop and shrink only. We never enlarge and never paint anything in.
"""
import io
import re
from dataclasses import replace

import cv2
import numpy as np
from PIL import Image

from app.media import jpeg, numbers
from app.media.face import get_detector
from app.media.ocr import get_ocr
from app.media.result import CheckResult, Outcome, fail, ok

SHAPE_TOLERANCE = 0.01  # an upload this close to the target shape is resized, not cropped
OCR_SIDE = 1600
CARD_WORDS = re.compile(r"VALID\s*THRU|VALID\s*FROM|GOOD\s*THRU|EXPIR|\bEXP\b|\bCVV|\bCVC|MEMBER\s*SINCE")
EXPIRY = re.compile(r"(?<!\d)(0[1-9]|1[0-2])\s*/\s*\d{2}(?!\d)")
PERSONAL = re.compile(r"(?:\d[\s-]?){7,}|WWW\.|HTTPS?:|\.COM\b|\.IN\b|@")


def target_ratio(rules: dict) -> float:
    out = rules["output"]
    if out.get("width") and out.get("height"):
        return out["width"] / out["height"]
    return float(rules.get("ratio", 85.60 / 53.98))


def _moved(p, dx: float, dy: float):
    return None if p is None else (p[0] + dx, p[1] + dy)


def faces_in(rgb: np.ndarray) -> list:
    """Faces anywhere in the image. The detector squeezes its input into a small square, so in a wide or tall
    image (a landscape scene, a group) a face gets too small to find: look in overlapping square tiles too."""
    H, W = rgb.shape[:2]
    side = min(H, W)
    if max(H, W) <= 1.3 * side:
        return get_detector().detect(rgb)
    step, faces = side // 2, []
    for start in [*range(0, max(H, W) - side, step), max(H, W) - side]:
        tile = rgb[:, start:start + side] if W > H else rgb[start:start + side]
        dx, dy = (start, 0) if W > H else (0, start)
        for f in get_detector().detect(tile):
            f = replace(f, x=f.x + dx, y=f.y + dy, right_eye=_moved(f.right_eye, dx, dy),
                        left_eye=_moved(f.left_eye, dx, dy))
            cx, cy = f.x + f.w / 2, f.y + f.h / 2
            if not any(g.x <= cx <= g.x + g.w and g.y <= cy <= g.y + g.h for g in faces):  # seen in two tiles
                faces.append(f)
    return faces


def smart_crop(rgb: np.ndarray, ratio: float) -> tuple[int, int, int, int]:
    """(x, y, w, h) of the largest window of this shape, placed on faces, else on detail."""
    H, W = rgb.shape[:2]
    if abs(W / H - ratio) <= SHAPE_TOLERANCE * ratio:
        return 0, 0, W, H
    if W / H > ratio:
        cw, ch, axis = round(H * ratio), H, 1
    else:
        cw, ch, axis = W, round(W / ratio), 0
    span = (W if axis == 1 else H) - (cw if axis == 1 else ch)
    length = cw if axis == 1 else ch
    faces = faces_in(rgb)
    if faces:  # centre the window on the faces (head and hair too), keeping every face inside when it can
        lo = min((f.x if axis == 1 else f.y - 0.5 * f.h) for f in faces)
        hi = max((f.x + f.w if axis == 1 else f.y + 1.2 * f.h) for f in faces)
        start = round((lo + hi) / 2 - length / 2)
        if hi - lo <= length:
            start = min(max(start, round(hi) - length), round(lo))
    else:  # no face: the window with the most detail (edges), with a small pull to the centre
        k = min(1.0, 400 / max(H, W))
        small = cv2.resize(rgb, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else rgb
        gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY).astype(np.float32)
        energy = np.hypot(cv2.Sobel(gray, cv2.CV_32F, 1, 0), cv2.Sobel(gray, cv2.CV_32F, 0, 1))
        profile = energy.sum(axis=0 if axis == 1 else 1)
        sums = np.convolve(profile, np.ones(max(1, round(length * k))), mode="valid")
        centre = np.abs(np.linspace(-1, 1, len(sums)))
        start = round(int(np.argmax(sums * (1 - 0.15 * centre))) / k)
    start = min(max(0, start), span)
    return (start, 0, cw, ch) if axis == 1 else (0, start, cw, ch)


def has_transparency(data: bytes) -> bool:
    with Image.open(io.BytesIO(data)) as img:
        if img.mode in ("RGBA", "LA", "PA") or "transparency" in img.info:
            return img.convert("RGBA").getchannel("A").getextrema()[0] < 255
    return False


def _text(img: Image.Image) -> tuple[str, list]:
    small = img.copy()
    small.thumbnail((OCR_SIDE, OCR_SIDE))
    lines = get_ocr().read(cv2.cvtColor(np.array(small), cv2.COLOR_RGB2BGR))
    return " ".join(line.text.upper() for line in lines), lines


def _encode(img: Image.Image, out: dict) -> bytes | None:
    if out["format"] == "PNG":
        buf = io.BytesIO()
        img.save(buf, "PNG", optimize=True, dpi=(72, 72))  # no text chunks: no hidden data
        data = buf.getvalue()
        return data if len(data) <= out["max_kb"] * 1024 else None
    return jpeg.fit_jpeg(img, out.get("min_kb", 1), out["max_kb"], min_quality=out.get("min_quality", 85))


def measure_output(data: bytes, rules: dict) -> list[CheckResult]:
    out = rules["output"]
    img = Image.open(io.BytesIO(data))
    w, h = img.size
    kb = len(data) / 1024
    checks = [ok("format", img.format) if img.format == out["format"] else
              fail("format", "wrong format", str(img.format))]
    if out.get("width"):
        checks.append(ok("pixels", f"{w}x{h}") if (w, h) == (out["width"], out["height"]) else
                      fail("pixels", "not the exact pixel size", f"{w}x{h}"))
    else:
        checks.append(ok("pixels", f"{w}x{h}") if min(w, h) >= out["min_side"] else
                      fail("pixels", "smaller than the minimum", f"{w}x{h}"))
        r = max(w, h) / min(w, h)
        want = target_ratio(rules)
        checks.append(ok("card_shape", f"{r:.3f}") if abs(r - want) <= 0.02 else
                      fail("card_shape", "not the card's shape", f"{r:.3f}"))
    checks.append(ok("colour", img.mode) if img.mode == "RGB" else fail("colour", "must be RGB", img.mode))
    checks.append(ok("kb", f"{kb:.0f} KB") if out.get("min_kb", 0) <= kb <= out["max_kb"] else
                  fail("kb", "file size outside the range", f"{kb:.0f} KB"))
    checks.append(ok("no_hidden_data") if len(img.getexif()) == 0 else fail("no_hidden_data", "hidden data"))
    return checks


def process(data: bytes, image: Image.Image, rules: dict) -> Outcome:
    kind, out = rules["artwork"], rules["output"]
    o = Outcome(provider="local")
    if out.get("no_alpha") and has_transparency(data):
        o.input_checks.append(fail("no_transparency", "The image has see-through parts, often rounded corners. "
                                   "Export it with square corners and a solid background: the wallet rounds the "
                                   "corners itself.", "transparent pixels"))
        return o
    if out.get("no_alpha"):
        o.input_checks.append(ok("no_transparency"))
    rgb = np.array(image.convert("RGB"))
    ratio = target_ratio(rules)
    x, y, w, h = smart_crop(rgb, ratio)
    cut = abs(rgb.shape[1] / rgb.shape[0] - ratio) > SHAPE_TOLERANCE * ratio
    o.input_checks.append(ok("shape", f"cut to {ratio:.3f} at x={x}, y={y}" if cut else "already the right shape"))
    crop = Image.fromarray(rgb[y:y + h, x:x + w])

    need_w, need_h = (out["width"], out["height"]) if out.get("width") else (None, None)
    if need_w:
        small = w < need_w or h < need_h
        want = f"{need_w} x {need_h} px"
    else:
        small = min(w, h) < out["min_side"]
        want = f"at least {out['min_side']} px on the short side"
    if small:
        o.input_checks.append(fail("pixels", f"After cutting to the card's shape your image is {w} x {h} px. It "
                                   f"needs {want}. Upload a larger original. We never enlarge.", f"{w}x{h}"))
        return o
    o.input_checks.append(ok("pixels", f"{w}x{h}"))

    if rules.get("forbid_card_data") or rules.get("forbid_personal_text"):
        text, lines = _text(crop)
        pans, _ = numbers.scan(lines)
        if rules.get("forbid_card_data") and (pans or CARD_WORDS.search(text) or EXPIRY.search(text)):
            o.input_checks.append(fail("no_card_data", "Card art must not show a card number, an expiry date or "
                                       "the cardholder's name: the wallet adds the last 4 digits itself. Remove "
                                       "them from the design.", "card number or expiry found"))
            return o
        if rules.get("forbid_personal_text") and (pans or PERSONAL.search(text)):
            o.input_checks.append(fail("no_personal_text", "Your photo shows a number, web address or email. Card "
                                       "issuers refuse photos with phone or account numbers, websites or "
                                       "addresses. Choose a photo without them.", "number or address found"))
            return o
        o.input_checks.append(ok("no_card_data" if rules.get("forbid_card_data") else "no_personal_text"))
    if kind == "card_photo" and len(faces_in(np.array(crop))) > 1:
        o.staff_reason = ("More than one person is in the photo. Issuers need consent from everyone shown; "
                          "a person checks before delivery.")

    if need_w:
        final = crop.resize((need_w, need_h), Image.LANCZOS)
    else:
        final = crop
        if max(w, h) > out["max_side"]:
            k = out["max_side"] / max(w, h)
            final = crop.resize((round(w * k), round(h * k)), Image.LANCZOS)
    o.preview = jpeg.preview(final)
    data_out = _encode(final, out)
    if data_out is None:
        o.input_checks.append(fail("fits_size", f"Your design has too much fine detail (grain, noise or texture) to "
                                   f"fit {out['max_kb'] // 1024} MB as a {out['format']}. Remove the grain or flatten "
                                   "the texture and upload it again.", "over the size limit"))
        o.preview = None
        return o
    o.output, o.output_mime = data_out, "image/png" if out["format"] == "PNG" else "image/jpeg"
    o.output_checks = measure_output(data_out, rules)
    return o
