"""Passport, visa, exam and KYC photos (plan 7.6 step 4, rules R2 and R3).

We only crop, resize, and compress. We never change a face or the background. A bad background,
a small photo, or a tilted head means "take a new photo". We never enlarge.
"""
import io
import math
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image

from app.media import jpeg, timing
from app.media.face import Face, get_detector
from app.media.files import strip_jpeg_metadata
from app.media.result import CheckResult, Outcome, fail, ok

HEAD_ABOVE_BOX = 0.45  # the head top sits about this much of the face box above the box
HEAD_FACTOR = 1.0 + HEAD_ABOVE_BOX  # head height (crown to chin) per face-box height
RATIO_TOLERANCE = 0.03  # allowed error when we measure our own output again
BLUR_MIN = 40.0
MAX_TILT_DEG = 8.0
BG_SIDE = 800  # the background check measures on a copy this size (long side, px)


@dataclass
class Head:
    top: float
    bottom: float
    cx: float

    @property
    def height(self) -> float:
        return self.bottom - self.top


def head_of(f: Face) -> Head:
    return Head(f.y - f.h * HEAD_ABOVE_BOX, f.y + f.h, f.x + f.w / 2)


def _face_checks(rgb: np.ndarray, faces: list[Face]) -> tuple[list[CheckResult], Face | None]:
    if not faces:
        return [fail("one_face", "No face found. Face the camera in good light.", "0 faces")], None
    if len(faces) > 1:
        return [fail("one_face", "More than one face found. Only one person can be in the photo.",
                     f"{len(faces)} faces")], None
    f = faces[0]
    checks = [ok("one_face", "1 face")]
    if f.right_eye and f.left_eye:
        dx, dy = f.left_eye[0] - f.right_eye[0], f.left_eye[1] - f.right_eye[1]
        tilt = abs(math.degrees(math.atan2(dy, dx)))
        tilt = min(tilt, abs(180 - tilt))
        checks.append(ok("head_straight", f"{tilt:.1f} deg") if tilt <= MAX_TILT_DEG else
                      fail("head_straight", "Your head is tilted. Keep it straight and look at the camera.",
                           f"{tilt:.1f} deg"))
    x0, y0 = max(0, int(f.x)), max(0, int(f.y))
    region = rgb[y0:int(f.y + f.h), x0:int(f.x + f.w)]
    if region.size == 0:
        return checks + [fail("face_visible", "The face is cut off at the edge of the photo.")], f
    gray = cv2.cvtColor(region, cv2.COLOR_RGB2GRAY)
    gray = cv2.resize(gray, (200, max(1, round(200 * gray.shape[0] / gray.shape[1]))),
                      interpolation=cv2.INTER_AREA)
    sharp = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    checks.append(ok("sharp", f"{sharp:.0f}") if sharp >= BLUR_MIN else
                  fail("sharp", "The photo is blurry. Hold the camera still and tap to focus.", f"{sharp:.0f}"))
    # Grain: noise makes the sharpness number go up, so it is measured on its own. A measurement for the
    # auto-approve score only (docs/auto-approve.md): it never rejects a file, so it always "passes".
    grain = float(np.abs(gray.astype(np.float32) - cv2.medianBlur(gray, 3).astype(np.float32)).mean())
    checks.append(ok("grain", f"{grain:.2f}"))
    mean = float(gray.mean())
    half = gray.shape[1] // 2
    side_gap = abs(float(gray[:, :half].mean()) - float(gray[:, half:].mean()))
    if mean < 70:
        checks.append(fail("light", "The face is too dark. Use more light, facing a window.", f"{mean:.0f}"))
    elif mean > 225:
        checks.append(fail("light", "The face is too bright. Avoid a flash or direct sun.", f"{mean:.0f}"))
    elif side_gap > 55:
        checks.append(fail("light", "There is a shadow on one side of the face. Use even light.",
                           f"gap {side_gap:.0f}"))
    else:
        checks.append(ok("light", f"{mean:.0f}"))
    return checks, f


def _background(rgb: np.ndarray, head: Head, kind: str) -> CheckResult:
    """Look at everything above the chin that is outside an oval around the head.

    The caller passes a window a little wider than the final crop, so a tight passport crop
    (head 80% of the height) still has enough background to measure.
    """
    # Measure on a copy at most BG_SIDE px on the long side: the share of plain pixels and the wall level are
    # averages, so they barely move, and a 48 MP window drops from about 1 s to a few ms (plan-ui-speed ph. 3).
    scale = min(1.0, BG_SIDE / max(rgb.shape[:2]))
    if scale < 1.0:
        rgb = cv2.resize(rgb, (max(1, round(rgb.shape[1] * scale)), max(1, round(rgb.shape[0] * scale))),
                         interpolation=cv2.INTER_AREA)
        head = Head(head.top * scale, head.bottom * scale, head.cx * scale)
    h, w = rgb.shape[:2]
    ys, xs = np.mgrid[0:h, 0:w]
    cy = (head.top + head.bottom) / 2
    rx, ry = head.height * 0.62, head.height * 0.66  # wide enough for hair at the sides
    outside_head = ((xs - head.cx) / rx) ** 2 + ((ys - cy) / ry) ** 2 > 1.0
    above_shoulders = ys < head.top + head.height * 0.75
    pixels = rgb[outside_head & above_shoulders].astype(np.int16)
    if len(pixels) < 500:
        return fail("background", "Leave some plain background around your head.", "too little background")
    need = 200 if kind == "white" else 160
    plain = (pixels.mean(axis=1) >= need) & ((pixels.max(axis=1) - pixels.min(axis=1)) <= 30)
    share = float(plain.mean())
    level = float(pixels.mean())  # how light the wall is, 0 to 255; a grey wall can still count as "plain"
    measured = f"{share:.0%} plain {'white' if kind == 'white' else 'light'}, level {level:.0f}"
    if share >= 0.92:
        return ok("background", measured)
    word = "white" if kind == "white" else "light"
    return fail("background", f"The background must be plain {word}. Take a new photo in front of a "
                f"{'white' if kind == 'white' else 'light'} wall. We do not edit backgrounds.", measured)


def _crop_box(img_w: int, img_h: int, head: Head, ratio: float, out_w: int, out_h: int):
    """The crop that puts the head at the target share of the height. None and a fix if impossible."""
    crop_h = head.height / ratio
    crop_w = crop_h * out_w / out_h
    if crop_h < out_h or crop_w < out_w:
        return None, ("The photo is too small for this spec. Take it closer, or with a better camera. "
                      "We never enlarge photos.")
    if crop_h > img_h or crop_w > img_w:
        return None, "Your head is too close to the camera. Step back so your head and shoulders fit."
    top = head.top - (crop_h - head.height) * 0.4
    left = head.cx - crop_w / 2
    top = min(max(0.0, top), img_h - crop_h)
    left = min(max(0.0, left), img_w - crop_w)
    if head.top < top or head.bottom > top + crop_h:
        return None, "The top of your head is cut off. Leave space above your head."
    if abs((left + crop_w / 2) - head.cx) > crop_w * 0.12:
        return None, "Your face is too close to the edge of the photo. Stand in the middle."
    return (round(left), round(top), round(left + crop_w), round(top + crop_h)), ""


def measure_output(data: bytes, rules: dict) -> list[CheckResult]:
    """Open our own output again and measure it against the spec. Nothing else may be delivered."""
    out = rules["output"]
    checks: list[CheckResult] = []
    img = Image.open(io.BytesIO(data))
    kb = len(data) / 1024
    checks.append(ok("format", img.format) if img.format == out["format"] else
                  fail("format", "wrong format", str(img.format)))
    if "width" in out:
        size_ok = img.size == (out["width"], out["height"])
        checks.append(ok("pixels", f"{img.width}x{img.height}") if size_ok else
                      fail("pixels", "wrong pixel size", f"{img.width}x{img.height}"))
    if "min_width" in out:
        size_ok = img.width >= out["min_width"] and img.height >= out.get("min_height", 0)
        checks.append(ok("pixels", f"{img.width}x{img.height}") if size_ok else
                      fail("pixels", "below the minimum pixel size", f"{img.width}x{img.height}"))
    kb_ok = out["min_kb"] <= kb <= out["max_kb"]
    checks.append(ok("kb", f"{kb:.1f} KB") if kb_ok else fail("kb", "file size outside the KB range", f"{kb:.1f} KB"))
    checks.append(ok("no_hidden_data") if len(img.getexif()) == 0 else
                  fail("no_hidden_data", "the file still has hidden data"))
    rgb = np.array(img.convert("RGB"))
    faces = get_detector().detect(rgb)
    if len(faces) != 1:
        checks.append(fail("one_face", "output does not show exactly one face", f"{len(faces)} faces"))
    else:
        checks.append(ok("one_face", "1 face"))
        if "head_ratio" in rules:
            lo, hi = rules["head_ratio"]
            r = head_of(faces[0]).height / img.height
            inside = lo - RATIO_TOLERANCE <= r <= hi + RATIO_TOLERANCE
            checks.append(ok("head_ratio", f"{r:.2f}") if inside else
                          fail("head_ratio", "head size outside the spec", f"{r:.2f}"))
    return checks


def process(original: bytes, img: Image.Image, kind: str, rules: dict) -> Outcome:
    with timing.step("face"):
        rgb = np.array(img)
        o = Outcome(provider="mediapipe")
        face_checks, face = _face_checks(rgb, get_detector().detect(rgb))
    o.input_checks += face_checks
    if face is None or not o.input_ok:
        return o
    head = head_of(face)
    out = rules["output"]

    if rules.get("check_only"):
        size_ok = img.width >= out["min_width"] and img.height >= out["min_height"]
        o.input_checks.append(ok("pixels", f"{img.width}x{img.height}") if size_ok else
                              fail("pixels", f"The photo must be at least {out['min_width']}x{out['min_height']} "
                                   f"pixels. Yours is {img.width}x{img.height}.", f"{img.width}x{img.height}"))
        o.input_checks.append(_background(rgb, head, rules.get("background", "light")))
        if not o.input_ok:
            return o
        # Rule R2: change nothing. A JPEG keeps its pixels; only hidden data is removed.
        # HEIC, PNG, WebP: format change only, at top quality.
        data = strip_jpeg_metadata(original) if kind == "jpeg" else jpeg.encode(img, 95, subsampling=0)
        if len(data) / 1024 < out["min_kb"]:
            o.input_checks.append(fail("kb", f"The file is too small ({len(data) / 1024:.0f} KB). The minimum is "
                                       f"{out['min_kb']} KB. Use the original photo from your camera.",
                                       f"{len(data) / 1024:.0f} KB"))
            return o
        o.output, o.output_mime = data, "image/jpeg"
        o.output_checks = measure_output(data, rules)
        o.preview = jpeg.preview(img)
        o.overlay = {"w": img.width, "h": img.height, "head_top_pct": round(head.top / img.height * 100, 1),
                     "head_bottom_pct": round(head.bottom / img.height * 100, 1)}
        return o

    ratio = sum(rules["head_ratio"]) / 2
    box, problem = _crop_box(img.width, img.height, head, ratio, out["width"], out["height"])
    if box is None:
        o.input_checks.append(fail("head_size", problem, f"head {head.height:.0f}px in {img.width}x{img.height}"))
        return o
    o.input_checks.append(ok("head_size", f"head {head.height:.0f}px"))
    box_h = box[3] - box[1]
    o.overlay = {"w": out["width"], "h": out["height"],
                 "head_top_pct": round((head.top - box[1]) / box_h * 100, 1),
                 "head_bottom_pct": round((head.bottom - box[1]) / box_h * 100, 1)}
    cropped = img.crop(box)
    # Background: measure on a window 30% wider than the crop, cut to the photo.
    bw, bh = (box[2] - box[0]) * 0.15, (box[3] - box[1]) * 0.15
    win = (max(0, round(box[0] - bw)), max(0, round(box[1] - bh)),
           min(img.width, round(box[2] + bw)), box[3])
    win_head = Head(head.top - win[1], head.bottom - win[1], head.cx - win[0])
    # A KYC selfie ("background": "any") is checked for the face only: lenders take any plain-enough scene.
    if rules.get("background", "white") != "any":
        with timing.step("background"):
            o.input_checks.append(_background(rgb[win[1]:win[3], win[0]:win[2]], win_head,
                                              rules.get("background", "white")))
    if not o.input_ok:
        return o
    with timing.step("resize"):
        final = cropped.resize((out["width"], out["height"]), Image.LANCZOS)
    with timing.step("encode"):
        data = jpeg.fit_jpeg(final, out["min_kb"], out["max_kb"])
    with timing.step("preview"):
        o.preview = jpeg.preview(final)
    if data is None:
        o.staff_reason = f"No JPEG quality fits {out['min_kb']}-{out['max_kb']} KB."
        return o
    o.output, o.output_mime = data, "image/jpeg"
    with timing.step("measure"):
        o.output_checks = measure_output(data, rules)
    return o
