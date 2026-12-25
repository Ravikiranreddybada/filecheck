"""Signatures: find the ink, check colour, paper, and count, crop so the ink fills the box, compress."""
import io

import cv2
import numpy as np
from PIL import Image, ImageOps

from app.media import jpeg
from app.media.result import CheckResult, Outcome, fail, ok


def _ink_mask(gray: np.ndarray) -> np.ndarray:
    _, mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    # Drop specks: keep components with a real size.
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    keep = np.zeros_like(mask)
    min_area = max(4, gray.size // 40000)
    for i in range(1, n):
        if stats[i, cv2.CC_STAT_AREA] >= min_area:
            keep[labels == i] = 255
    return keep


def count_bands(mask: np.ndarray) -> int:
    """Signatures stacked one below the other show as bands of ink rows with blank rows between.

    A gap smaller than 40% of the tallest band is part of one signature (an underline, a dot).
    """
    rows = (mask > 0).sum(axis=1) > max(1, mask.shape[1] // 200)
    bands: list[list[int]] = []  # [start, end] row ranges
    for y, has_ink in enumerate(rows):
        if has_ink:
            if bands and bands[-1][1] == y - 1:
                bands[-1][1] = y
            else:
                bands.append([y, y])
    if not bands:
        return 0
    tallest = max(e - s + 1 for s, e in bands)
    merged = [bands[0]]
    for s, e in bands[1:]:
        if s - merged[-1][1] < tallest * 0.4:
            merged[-1][1] = e
        else:
            merged.append([s, e])
    return len(merged)


def measure_output(data: bytes, rules: dict) -> list[CheckResult]:
    out = rules["output"]
    img = Image.open(io.BytesIO(data))
    kb = len(data) / 1024
    checks = [ok("format", img.format) if img.format == "JPEG" else fail("format", "wrong format", str(img.format))]
    if "width" in out:
        w_ok = img.size == (out["width"], out["height"])
    else:
        w_ok = out.get("min_width", 0) <= img.width <= out.get("max_width", 10**6)
    checks.append(ok("pixels", f"{img.width}x{img.height}") if w_ok else
                  fail("pixels", "pixel size outside the spec", f"{img.width}x{img.height}"))
    checks.append(ok("kb", f"{kb:.1f} KB") if out["min_kb"] <= kb <= out["max_kb"] else
                  fail("kb", "file size outside the KB range", f"{kb:.1f} KB"))
    checks.append(ok("no_hidden_data") if len(img.getexif()) == 0 else fail("no_hidden_data", "hidden data"))
    gray = np.array(img.convert("L"))
    mask = _ink_mask(gray)
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return checks + [fail("ink_fill", "no ink in output")]
    fill = max((xs.max() - xs.min() + 1) / img.width, (ys.max() - ys.min() + 1) / img.height)
    lo, hi = rules["ink_fill"]
    checks.append(ok("ink_fill", f"{fill:.2f}") if lo - 0.03 <= fill <= hi + 0.03 else
                  fail("ink_fill", "signature does not fill the box as the spec asks", f"{fill:.2f}"))
    return checks


def process(img: Image.Image, rules: dict) -> Outcome:
    o = Outcome(provider="opencv")
    rgb = np.array(img)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    mask = _ink_mask(gray)
    ink = mask > 0
    share = float(ink.mean())
    if share < 0.001:
        o.input_checks.append(fail("ink_found", "No signature found. Sign on white paper and take the photo again."))
        return o
    if share > 0.35:
        o.input_checks.append(fail("ink_found", "The paper looks dark or busy. Sign on plain white paper.",
                                   f"{share:.2f}"))
        return o
    o.input_checks.append(ok("ink_found", f"{share:.3f}"))
    ink_px = rgb[ink].astype(np.float32)
    r, g, b = ink_px.mean(axis=0)
    dark = (r + g + b) / 3 < 110
    blueish_or_black = b >= r - 10 and g <= b + 25
    o.input_checks.append(ok("ink_colour", f"rgb {r:.0f},{g:.0f},{b:.0f}") if dark and blueish_or_black else
                          fail("ink_colour", "Sign with a black or dark blue pen.", f"rgb {r:.0f},{g:.0f},{b:.0f}"))
    paper = rgb[~ink].astype(np.float32)
    paper_ok = float(paper.mean()) > 170 and float((paper.max(axis=1) - paper.min(axis=1)).mean()) < 35
    o.input_checks.append(ok("paper", f"{paper.mean():.0f}") if paper_ok else
                          fail("paper", "Use plain white paper with no lines, and even light.", f"{paper.mean():.0f}"))
    ys, xs = np.nonzero(mask)
    x0, x1, y0, y1 = int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1
    bands = count_bands(mask[y0:y1, x0:x1])
    need = rules.get("signatures", 1)
    o.input_checks.append(ok("signature_count", str(bands)) if bands == need else
                          fail("signature_count", f"This spec needs {need} signature{'s' if need > 1 else ''}, one "
                               f"below the other. We found {bands}.", str(bands)))
    if not o.input_ok:
        return o

    fill = sum(rules["ink_fill"]) / 2
    ink_w, ink_h = x1 - x0, y1 - y0
    out = rules["output"]
    box_w, box_h = ink_w / fill, ink_h / fill
    # Keep a normal signature box shape: at least 2.5 wide for each 1 high for one signature.
    if need == 1:
        box_w, box_h = max(box_w, box_h * 2.5), max(box_h, box_w / 5)
    if "width" in out:  # a fixed box (PAN: 354x157): widen the short side with paper, never squash the ink
        want = out["width"] / out["height"]
        box_w, box_h = max(box_w, box_h * want), max(box_h, box_w / want)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    if "clean" in rules.get("allowed", []):
        # Clean: paper pixels become pure white. The ink is untouched.
        clean = rgb.copy()
        clean[~ink & (gray > 150)] = 255
        source = Image.fromarray(clean)
    else:
        source = img
    # The box can reach past the photo edge: pad with white paper first, then crop.
    pad = int(max(box_w, box_h)) + 1
    padded = ImageOps.expand(source, border=pad, fill="white")
    canvas = padded.crop((round(cx - box_w / 2) + pad, round(cy - box_h / 2) + pad,
                          round(cx + box_w / 2) + pad, round(cy + box_h / 2) + pad))
    if "width" in out:
        if canvas.width < out["width"]:
            o.input_checks.append(fail("pixels", "The signature photo is too small. Take it closer, filling the "
                                       "screen with the paper.", f"{canvas.width} px wide"))
            return o
        final = canvas.resize((out["width"], out["height"]), Image.LANCZOS)
        return _encode(o, final, rules)
    width = canvas.width
    if "max_width" in out and width > out["max_width"]:
        width = out["max_width"]
    if "min_width" in out and width < out["min_width"]:
        o.input_checks.append(fail("pixels", "The signature photo is too small. Take it closer, filling the "
                                   "screen with the paper.", f"{canvas.width} px wide"))
        return o
    final = canvas if width == canvas.width else canvas.resize(
        (width, round(canvas.height * width / canvas.width)), Image.LANCZOS)
    return _encode(o, final, rules)


def _encode(o: Outcome, final: Image.Image, rules: dict) -> Outcome:
    out = rules["output"]
    o.preview = jpeg.preview(final)
    data = jpeg.fit_jpeg(final, out["min_kb"], out["max_kb"])
    if data is None:
        o.staff_reason = f"No JPEG quality fits {out['min_kb']}-{out['max_kb']} KB."
        return o
    o.output, o.output_mime = data, "image/jpeg"
    o.output_checks = measure_output(data, rules)
    return o
