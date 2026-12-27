"""ID and certificate PDFs: straighten, clean, OCR, read fields, reject Aadhaar, A4 PDF under a KB limit.

Three modes branch off at the top of process(): a payment card photo that is masked (app.media.paycard), a
colour ID card JPEG (app.media.card) and a statement PDF that is checked but never changed (app.media.statement)."""
import io
import re

import cv2
import img2pdf
import numpy as np
import pikepdf
import pypdfium2 as pdfium
from PIL import Image

from app.media import card, jpeg, numbers, paycard, statement
from app.media.files import BadFile
from app.media.ocr import Line, get_ocr
from app.media.result import CheckResult, Outcome, fail, ok
from app.media.vision import get_vision

A4_PT = (595.28, 841.89)
WEAK_SCORE = 0.85
RENDER_DPI = 150

# ---------- Aadhaar (rule R10) ----------
_D = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
      [3, 4, 0, 1, 2, 8, 9, 5, 6, 7], [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
      [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3], [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
      [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]]
_P = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
      [8, 9, 1, 6, 0, 4, 3, 5, 2, 7], [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
      [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8]]


def verhoeff_ok(number: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(number)):
        c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


AADHAAR_WORDS = re.compile(r"AADHAAR|AADHAR|UIDAI|UNIQUE IDENTIFICATION|आधार")
TWELVE = re.compile(r"(?<!\d)([2-9]\d{3})\s?(\d{4})\s?(\d{4})(?!\d)")


def looks_like_aadhaar(text: str) -> bool:
    upper = text.upper()
    if AADHAAR_WORDS.search(upper) or AADHAAR_WORDS.search(text):
        return True
    return any(verhoeff_ok("".join(m.groups())) for m in TWELVE.finditer(upper))


# ---------- fields ----------
NAME = re.compile(r"NAME\s*[:\-]?\s*([A-Z][A-Z .']{2,40})")
DOB = re.compile(r"(\d{2}[/\-.]\d{2}[/\-.]\d{4})")
NUMBER = re.compile(r"(?:DOCUMENT|CERTIFICATE|ROLL|CARD|ID)?\s*(?:NO|NUMBER)\.?\s*[:\-]?\s*([A-Z0-9]{6,20})")
PAN = re.compile(r"\b([A-Z]{5}\d{4}[A-Z])\b")


def read_fields(lines: list[Line]) -> tuple[dict[str, str], float]:
    """Field values and the lowest score among the lines they came from."""
    values: dict[str, str] = {}
    scores: list[float] = []
    for line in lines:
        text = line.text.upper()
        for key, pattern in (("name", NAME), ("dob", DOB), ("number", NUMBER)):
            if key in values:
                continue
            m = pattern.search(text)
            if m and not (key == "name" and "BIRTH" in text):
                values[key] = m.group(1).strip(" .")
                scores.append(line.score)
        if "number" not in values and (m := PAN.search(text)):
            values["number"] = m.group(1)
            scores.append(line.score)
    if "name" in values:
        values["name"] = re.sub(r"\s+(DATE|DOB|FATHER).*$", "", values["name"]).strip()
    return values, (min(scores) if scores else 0.0)


# ---------- image steps ----------
def straighten(gray: np.ndarray) -> tuple[np.ndarray, float]:
    """Rotate so text lines are level. Only small angles; we do not guess at upside-down pages."""
    _, ink = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    ink = cv2.dilate(ink, np.ones((3, 25), np.uint8))
    lines = cv2.HoughLinesP(ink, 1, np.pi / 720, threshold=200, minLineLength=gray.shape[1] // 4, maxLineGap=20)
    if lines is None:
        return gray, 0.0
    angles = [np.degrees(np.arctan2(y2 - y1, x2 - x1)) for x1, y1, x2, y2 in lines.reshape(-1, 4)]
    angles = [a for a in angles if abs(a) <= 15]
    if not angles:
        return gray, 0.0
    angle = float(np.median(angles))
    if abs(angle) < 0.3:
        return gray, angle
    h, w = gray.shape
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(gray, m, (w, h), flags=cv2.INTER_CUBIC, borderValue=255), angle


def clean(gray: np.ndarray) -> np.ndarray:
    """Even out shadows: divide by a blurred copy of the page, then stretch contrast."""
    background = cv2.medianBlur(cv2.dilate(gray, np.ones((7, 7), np.uint8)), 31)
    even = cv2.divide(gray, background, scale=255)
    return cv2.normalize(even, None, 0, 255, cv2.NORM_MINMAX)


def pages_from(data: bytes, kind: str, max_pages: int, max_pixels: int, max_side: int = 0) -> list[Image.Image]:
    if kind != "pdf":
        from app.media.files import load_image

        return [load_image(data, max_pixels, max_side).image]
    try:
        with pikepdf.open(io.BytesIO(data)) as pdf:
            count = len(pdf.pages)
    except pikepdf.PasswordError as e:
        raise BadFile("This PDF has a password. Remove the password and upload it again.") from e
    except pikepdf.PdfError as e:
        raise BadFile("The PDF could not be read. It may be damaged.") from e
    if count > max_pages:
        raise BadFile(f"The PDF has {count} pages. The limit is {max_pages}.")
    doc = pdfium.PdfDocument(data)
    try:
        pages = []
        for i in range(count):
            scale = RENDER_DPI / 72
            if max_side:  # a PDF page can be metres wide
                scale = min(scale, max_side / max(doc[i].get_size()))
            pages.append(doc[i].render(scale=scale).to_pil().convert("RGB"))
        return pages
    finally:
        doc.close()


def build_pdf(pages: list[Image.Image], limit_kb: int) -> bytes | None:
    """A4 PDF under the limit: lower JPEG quality first, then lower resolution."""
    layout = img2pdf.get_layout_fun(tuple(img2pdf.mm_to_pt(v) for v in (210, 297)))
    for scale in (1.0, 0.75, 0.55, 0.4):
        sized = [p if scale == 1.0 else p.resize((round(p.width * scale), round(p.height * scale)), Image.LANCZOS)
                 for p in pages]
        lo, hi, best = 10, 90, None
        while lo <= hi:
            q = (lo + hi) // 2
            pdf = _strip(img2pdf.convert([jpeg.encode(p, q) for p in sized], layout_fun=layout,
                                         nodate=True, creationdate=None, moddate=None))
            if len(pdf) <= limit_kb * 1024:
                best, lo = pdf, q + 1
            else:
                hi = q - 1
        if best and lo > 30:  # readable quality reached at this scale
            return best
        if best and scale == 0.4:
            return best
    return None


def _strip(pdf_bytes: bytes) -> bytes:
    """Remove document info and XMP metadata."""
    with pikepdf.open(io.BytesIO(pdf_bytes)) as pdf:
        if "/Metadata" in pdf.Root:
            del pdf.Root.Metadata
        if "/Info" in pdf.trailer:
            del pdf.trailer.Info
        out = io.BytesIO()
        pdf.save(out, deterministic_id=True)
        return out.getvalue()


def measure_output(data: bytes, page_count: int, limit_kb: int) -> list[CheckResult]:
    kb = len(data) / 1024
    checks = [ok("format", "PDF") if data[:5] == b"%PDF-" else fail("format", "not a PDF")]
    checks.append(ok("kb", f"{kb:.1f} KB") if kb <= limit_kb else fail("kb", "over the size limit", f"{kb:.1f} KB"))
    doc = pdfium.PdfDocument(data)
    try:
        n = len(doc)
        checks.append(ok("pages", str(n)) if n == page_count else fail("pages", "page count changed", str(n)))
        sizes = [doc[i].get_size() for i in range(n)]
    finally:
        doc.close()
    a4 = all(abs(w - A4_PT[0]) < 2 and abs(h - A4_PT[1]) < 2 for w, h in sizes)
    checks.append(ok("a4", "A4") if a4 else fail("a4", "page is not A4", str(sizes[:1])))
    with pikepdf.open(io.BytesIO(data)) as pdf:
        clean_meta = "/Metadata" not in pdf.Root and "/Info" not in pdf.trailer
        checks.append(ok("no_hidden_data") if clean_meta and not pdf.is_encrypted else
                      fail("no_hidden_data", "metadata left in the PDF"))
    return checks


def _aadhaar_and_fields(o: Outcome, lines: list[Line], rules: dict) -> bool:
    """Rule R10 and the field read, shared by the A4 and card modes. False when the file must stop here."""
    text = " ".join(line.text for line in lines)
    if rules.get("reject_aadhaar") and looks_like_aadhaar(text):
        o.input_checks.append(fail("no_aadhaar", "This looks like an Aadhaar card. We do not take Aadhaar files. "
                                   "Your file has been deleted.", "Aadhaar found"))
        o.delete_now = True
        return False
    o.input_checks.append(ok("no_aadhaar"))
    if not lines:
        o.input_checks.append(fail("text_found", "We could not find any text. Take the photo straight on, "
                                   "in good light, with the whole page in view."))
        return False
    o.input_checks.append(ok("text_found", f"{len(lines)} lines"))
    return True


def _card(data: bytes, rules: dict, max_pixels: int, max_side: int) -> Outcome:
    from app.media.files import load_image

    o, gray = card.process(load_image(data, max_pixels, max_side).image, rules)
    lines = get_ocr().read(cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR))
    if rules.get("reject_aadhaar") and looks_like_aadhaar(" ".join(line.text for line in lines)):
        # Rule R10 comes first, whatever else failed: the customer sees this message and the file goes.
        o.input_checks.insert(0, fail("no_aadhaar", "This looks like an Aadhaar card. We do not take Aadhaar "
                                      "files. Your file has been deleted.", "Aadhaar found"))
        o.delete_now, o.output, o.output_checks, o.preview = True, None, [], None
        return o
    if not o.input_ok or not _aadhaar_and_fields(o, lines, rules):
        o.output, o.output_checks = None, []
        return o
    fields, score = read_fields(lines)
    wanted = rules.get("fields", [])
    o.weak = score < WEAK_SCORE or any(f not in fields for f in wanted)
    o.fields = {k: fields.get(k, "") for k in wanted}
    o.confidence = round(score, 3)
    number = fields.get("number", "")
    if numbers.PAN_RE.fullmatch(number):
        problem = numbers.pan_problem(number, fields.get("name", ""))
        if problem:  # a misread letter is far likelier than a fake card: a person looks, the file is not refused
            o.weak, o.staff_reason = True, problem
    return o


def process(data: bytes, kind: str, rules: dict, options: dict, is_sample: bool, max_pixels: int,
            max_side: int = 0) -> Outcome:
    if rules.get("check_only"):
        return statement.process(data, kind, rules, options)
    if rules.get("payment_card"):
        if kind == "pdf":
            raise BadFile("Upload a photo of the front of the card (JPG, PNG or HEIC), not a PDF.")
        from app.media.files import load_image
        return paycard.process(load_image(data, max_pixels, max_side).image, rules, options)
    if rules.get("output", {}).get("format") == "JPEG":
        if kind == "pdf":
            raise BadFile("Upload a photo of the card (JPG, PNG or HEIC), not a PDF.")
        return _card(data, rules, max_pixels, max_side)
    o = Outcome(provider="rapidocr")
    pages = pages_from(data, kind, rules.get("max_pages", 5), max_pixels, max_side)
    o.input_checks.append(ok("readable", f"{len(pages)} page(s)"))
    cleaned: list[Image.Image] = []
    all_lines: list[Line] = []
    for page in pages:
        page.thumbnail((1754, 1754))  # A4 at about 150 DPI is enough for OCR and print
        gray = cv2.cvtColor(np.array(page), cv2.COLOR_RGB2GRAY)
        gray, _angle = straighten(gray)
        gray = clean(gray)
        cleaned.append(Image.fromarray(gray).convert("RGB"))
        all_lines += get_ocr().read(cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR))
    if not _aadhaar_and_fields(o, all_lines, rules):
        return o

    fields, score = read_fields(all_lines)
    wanted = rules.get("fields", [])
    o.weak = score < WEAK_SCORE or any(f not in fields for f in wanted)
    if o.weak and is_sample:
        # Rule R1: only our own sample files may go to the vision model.
        second = get_vision().read_fields(jpeg.encode(cleaned[0], 80))
        if second:
            fields = {k: fields.get(k) or second.get(k, "") for k in wanted}
            o.provider, o.weak = f"rapidocr+{get_vision().name}", any(not fields.get(f) for f in wanted)
    o.fields = {k: fields.get(k, "") for k in wanted}
    o.confidence = round(score, 3)

    limit = int(options.get("size_limit_kb") or 200)
    pdf = build_pdf(cleaned, limit)
    o.preview = jpeg.preview(cleaned[0])
    if pdf is None:
        o.staff_reason = f"Could not make the PDF fit {limit} KB."
        return o
    o.output, o.output_mime = pdf, "application/pdf"
    o.output_checks = measure_output(pdf, len(cleaned), limit)
    return o
