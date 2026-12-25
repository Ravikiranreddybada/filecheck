"""Bank statements, salary slips and ITR PDFs for a loan or card application: check only, never changed.

Lenders read these with statement analysers that need the PDF's own text layer, and their fraud checks look at
the file's producer and metadata to spot edited statements. So, like the UK photo (rule R2), we change nothing:
we check the file, say exactly what to fix, and deliver the same bytes. A PDF over the limit cannot be squeezed
without making it a picture, so the fix is a shorter date range, never compression.
"""
import hashlib
import io

import pikepdf
import pypdfium2 as pdfium

from app.media import jpeg
from app.media.files import BadFile
from app.media.result import CheckResult, Outcome, fail, ok

MIN_CHARS = 20  # a page with fewer characters than this has no real text layer


def _page_chars(data: bytes) -> list[int]:
    doc = pdfium.PdfDocument(data)
    try:
        counts = []
        for i in range(len(doc)):
            tp = doc[i].get_textpage()
            counts.append(len(tp.get_text_range().strip()))
            tp.close()
        return counts
    finally:
        doc.close()


def measure_output(data: bytes, original: bytes, limit_kb: int) -> list[CheckResult]:
    kb = len(data) / 1024
    same = hashlib.sha256(data).digest() == hashlib.sha256(original).digest()
    return [ok("format", "PDF") if data[:5] == b"%PDF-" else fail("format", "not a PDF"),
            ok("unchanged", "same bytes as uploaded") if same else fail("unchanged", "the file was changed"),
            ok("kb", f"{kb:.1f} KB") if kb <= limit_kb else fail("kb", "over the size limit", f"{kb:.1f} KB")]


def process(data: bytes, kind: str, rules: dict, options: dict) -> Outcome:
    o = Outcome(provider="pdfium", confidence=1.0)  # nothing is read by OCR, so there is nothing to be unsure of
    if kind != "pdf":
        o.input_checks.append(fail("text_pdf", "Upload the PDF you downloaded from net banking or your employer's "
                                   "portal. A photo or scan of a statement is refused by most lenders."))
        return o
    try:
        with pikepdf.open(io.BytesIO(data)) as pdf:
            count = len(pdf.pages)
    except pikepdf.PasswordError as e:
        raise BadFile("This PDF has a password. Most bank statements do: open it, use Print → Save as PDF, "
                      "and upload the copy without the password. Lenders need it unlocked.") from e
    except pikepdf.PdfError as e:
        raise BadFile("The PDF could not be read. It may be damaged.") from e
    most = rules.get("max_pages", 50)
    o.input_checks.append(ok("readable", f"{count} page(s)") if count <= most else
                          fail("readable", f"The PDF has {count} pages. The limit is {most}. Download a shorter date "
                               "range.", f"{count} pages"))
    chars = _page_chars(data)
    scanned = [i + 1 for i, n in enumerate(chars) if n < MIN_CHARS]
    o.input_checks.append(ok("text_pdf", f"text on all {len(chars)} page(s)") if not scanned else
                          fail("text_pdf", "Page " + ", ".join(map(str, scanned[:5])) + " has no text: it looks "
                               "scanned or printed to an image. Download the original PDF from net banking; "
                               "lenders' statement readers refuse scans.", f"{len(scanned)} page(s) without text"))
    limit = int(options.get("size_limit_kb") or rules.get("output", {}).get("max_kb", 5120))
    kb = len(data) / 1024
    o.input_checks.append(ok("kb", f"{kb:.0f} KB") if kb <= limit else
                          fail("kb", f"The PDF is {kb:.0f} KB; the limit is {limit} KB. We cannot shrink a statement "
                               "without breaking it for the lender. Download fewer months, or split it by month.",
                               f"{kb:.0f} KB"))
    if not o.input_ok:
        return o
    o.output, o.output_mime = data, "application/pdf"
    o.output_checks = measure_output(data, data, limit)
    try:
        doc = pdfium.PdfDocument(data)
        try:
            o.preview = jpeg.preview(doc[0].render(scale=1).to_pil().convert("RGB"))
        finally:
            doc.close()
    except Exception:  # a preview is a nice-to-have; the check result stands without it
        o.preview = None
    return o
