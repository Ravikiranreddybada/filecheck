"""ID card images for KYC (PAN card and other cards of the ID-1 size), in colour.

What KYC vendors ask for (HyperVerge's India KYC API, "Input Image Constraints"): the card at least 800 px wide,
JPEG quality above 80, and the card's own shape kept (ID-1 is 85.60 x 53.98 mm, so 1.586 wide for each 1 high).
Their fraud checks look at colour, so unlike our A4 PDFs we never turn a card grey.

We find the card, flatten it to a straight rectangle and cut the table away. We never enlarge, never edit the
card, and refuse glare and blur with a fix the customer can act on. Aadhaar is still refused (rule R10): the
caller runs OCR on the grey copy this returns.
"""
import io

import cv2
import numpy as np
from PIL import Image

from app.media import jpeg
from app.media.result import CheckResult, Outcome, fail, ok

ID1_RATIO = 85.60 / 53.98  # 1.586
RATIO_TOLERANCE = 0.12  # our output may be this far from ID-1 (a scan cropped a little tight)
FOUND_TOLERANCE = 0.40  # a found outline this far from ID-1 is not a card, or is shot at a steep angle
MIN_AREA = 0.04  # smaller outlines are noise; a card this small gets "move closer", not "not found"
OCR_SIDE = 1600  # the longest side of the grey copy for OCR: a full-size one costs hundreds of MB
GLARE_MAX = 0.02  # share of blown-out, colourless pixels on the card
BLUR_MIN = 60.0


def _order(pts: np.ndarray) -> np.ndarray:
    """Top-left, top-right, bottom-right, bottom-left."""
    s, d = pts.sum(axis=1), np.diff(pts, axis=1).ravel()
    return np.array([pts[s.argmin()], pts[d.argmin()], pts[s.argmax()], pts[d.argmax()]], dtype=np.float32)


def find_card(rgb: np.ndarray) -> np.ndarray | None:
    """The four corners of the largest card-shaped outline, in full-size pixels. None if there is none."""
    scale = min(1.0, 1000 / max(rgb.shape[:2]))
    small = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else rgb
    gray = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_RGB2GRAY), (5, 5), 0)
    found = _quad(cv2.Canny(gray, 40, 120), small)
    if found is None:
        # A dark card on a dark table can match it in brightness but not in colour (a navy debit card on a
        # brown desk): look for the edge in the two colour channels too.
        lab = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_RGB2LAB), (5, 5), 0)
        found = _quad(cv2.Canny(lab[..., 1], 10, 30) | cv2.Canny(lab[..., 2], 10, 30), small)
    return None if found is None else _order(found / scale)


def _quad(edges: np.ndarray, small: np.ndarray) -> np.ndarray | None:
    """The four corners of the largest four-sided outline in an edge map, or None."""
    edges = cv2.dilate(edges, np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    area = small.shape[0] * small.shape[1]
    for c in sorted(contours, key=cv2.contourArea, reverse=True)[:5]:
        if cv2.contourArea(c) < MIN_AREA * area:
            break
        approx = cv2.approxPolyDP(c, 0.02 * cv2.arcLength(c, True), True)
        if len(approx) == 4:
            return approx.reshape(4, 2).astype(np.float32)
    return None


def _flatten(rgb: np.ndarray, corners: np.ndarray) -> tuple[np.ndarray, float]:
    """Warp the card to a flat ID-1 rectangle, as phone document scanners do. Also the outline's own shape.

    A card shot a little off straight above never measures 1.586: the near edge looks longer. We know the
    card's real shape, so the long side sets the size and the short side follows ID-1."""
    tl, tr, br, bl = corners
    w = float(max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl)))
    h = float(max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr)))
    seen = _ratio(w, h)
    if w >= h:
        w, h = int(round(w)), int(round(w / ID1_RATIO))
    else:  # an upright card stays upright
        w, h = int(round(h / ID1_RATIO)), int(round(h))
    dst = np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], dtype=np.float32)
    return cv2.warpPerspective(rgb, cv2.getPerspectiveTransform(corners, dst), (w, h), flags=cv2.INTER_CUBIC), seen


def _ocr_copy(gray: np.ndarray) -> np.ndarray:
    k = min(1.0, OCR_SIDE / max(gray.shape))
    return cv2.resize(gray, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else gray


def _ratio(w: int, h: int) -> float:
    return max(w, h) / min(w, h)


def measure_output(data: bytes, rules: dict) -> list[CheckResult]:
    out = rules["output"]
    img = Image.open(io.BytesIO(data))
    kb = len(data) / 1024
    checks = [ok("format", img.format) if img.format == "JPEG" else fail("format", "wrong format", str(img.format))]
    checks.append(ok("colour", img.mode) if img.mode == "RGB" else
                  fail("colour", "the card must stay in colour", img.mode))
    long_side = max(img.size)
    w_ok = out["min_width"] <= long_side <= out.get("max_width", 10**6)
    checks.append(ok("pixels", f"{img.width}x{img.height}") if w_ok else
                  fail("pixels", "card width outside the spec", f"{img.width}x{img.height}"))
    r = _ratio(*img.size)
    checks.append(ok("card_shape", f"{r:.3f}") if abs(r - ID1_RATIO) <= RATIO_TOLERANCE else
                  fail("card_shape", "the card's shape changed", f"{r:.3f}"))
    checks.append(ok("kb", f"{kb:.1f} KB") if out["min_kb"] <= kb <= out["max_kb"] else
                  fail("kb", "file size outside the KB range", f"{kb:.1f} KB"))
    checks.append(ok("no_hidden_data") if len(img.getexif()) == 0 else fail("no_hidden_data", "hidden data"))
    return checks


def process(img: Image.Image, rules: dict) -> tuple[Outcome, np.ndarray]:
    """The checks and the colour JPEG, plus a grey copy for OCR: the flat card, or the whole photo when no card
    passed (the caller still reads it, so an Aadhaar photo is refused and deleted whatever else is wrong)."""
    o = Outcome(provider="rapidocr")
    rgb = np.array(img.convert("RGB"))
    whole = _ocr_copy(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY))
    corners = find_card(rgb)
    if corners is not None:
        card, seen = _flatten(rgb, corners)
        if abs(seen - ID1_RATIO) > FOUND_TOLERANCE:
            o.input_checks.append(fail("card_shape", "The card looks bent or photographed at an angle. Take the "
                                       "photo straight from above.", f"{seen:.2f}"))
            return o, whole
        o.input_checks.append(ok("card_found", f"edges found, outline {seen:.2f}, flattened"))
    elif abs(_ratio(*img.size) - ID1_RATIO) <= RATIO_TOLERANCE:
        card = rgb  # already a scan or a tight crop of the card
        o.input_checks.append(ok("card_found", "the whole photo is the card"))
    else:
        o.input_checks.append(fail("card_found", "We could not find the card's edges. Put the card on a plain table "
                                   "of a different colour from the card (a dark card on a light table, a light "
                                   "card on a dark one) and take the photo from above, with all four corners "
                                   "in view."))
        return o, whole
    h, w = card.shape[:2]
    o.input_checks.append(ok("card_shape", f"{_ratio(w, h):.3f}"))
    out = rules["output"]
    if max(w, h) < out["min_width"]:
        o.input_checks.append(fail("pixels", f"The card is only {max(w, h)} px wide in your photo; KYC needs "
                                   f"{out['min_width']}. Move the camera closer so the card fills the screen. "
                                   "We never enlarge.", f"{w}x{h}"))
        return o, whole
    o.input_checks.append(ok("pixels", f"{w}x{h}"))
    hsv = cv2.cvtColor(card, cv2.COLOR_RGB2HSV)
    blown = ((hsv[..., 2] >= 250) & (hsv[..., 1] <= 25)).astype(np.uint8)
    # A reflection is one wide patch; white print (a card number, a name) is thin strokes. Opening with a
    # window about 2% of the card's width keeps the patch and drops the print.
    k = max(3, round(0.02 * max(w, h)))
    glare = float(cv2.morphologyEx(blown, cv2.MORPH_OPEN, np.ones((k, k), np.uint8)).mean())
    o.input_checks.append(ok("glare", f"{glare:.1%}") if glare <= GLARE_MAX else
                          fail("glare", "There is a bright reflection on the card. Turn off the flash and tilt the "
                               "card away from the light.", f"{glare:.1%}"))
    gray = cv2.cvtColor(card, cv2.COLOR_RGB2GRAY)
    probe = cv2.resize(gray, (1000, max(1, round(1000 * h / w))), interpolation=cv2.INTER_AREA)
    sharp = float(cv2.Laplacian(probe, cv2.CV_64F).var())
    o.input_checks.append(ok("sharp", f"{sharp:.0f}") if sharp >= BLUR_MIN else
                          fail("sharp", "The card is blurry. Hold the phone still and tap the card to focus.",
                               f"{sharp:.0f}"))
    if not o.input_ok:
        return o, whole

    final = Image.fromarray(card)
    if "max_width" in out and max(w, h) > out["max_width"]:
        k = out["max_width"] / max(w, h)
        final = final.resize((round(w * k), round(h * k)), Image.LANCZOS)
    o.preview = jpeg.preview(final)
    q = out.get("min_quality", 80)
    data = jpeg.fit_jpeg(final, out["min_kb"], out["max_kb"], min_quality=q)
    if data is None:
        o.staff_reason = f"No JPEG quality of {q} or more fits {out['min_kb']}-{out['max_kb']} KB."
        return o, _ocr_copy(gray)
    o.output, o.output_mime = data, "image/jpeg"
    o.output_checks = measure_output(data, rules)
    return o, _ocr_copy(gray)
