"""A photo of a payment card (debit or credit) for an ownership check, a dispute or a payout.

Who asks: merchants and exchanges that verify the card used, and banks' dispute teams. What they ask: the front
of the card, with the name, the first 6 and the last 4 digits showing and everything else hidden, and never
the back (the CVV). PCI DSS sets that limit: at most the first 6 and last 4 digits may be shown or kept.

What we do, in this order:
1. Find the card and flatten it, with the ID card steps (app.media.card): glare, blur and size get a fix.
2. Refuse the back of the card: a signature panel or CVV label means the back.
3. Read the number with OCR and check it with Luhn, so we hide a real card number, not a phone number.
4. "we_mask" (the default): black out the middle digits ourselves. "check_only": the customer covered them
   with paper (some verifiers do not accept digital masking), so a readable full number is refused.
5. Read the result again. A full number still readable means no file.
6. Delete the original upload at once, pass or fail: it may hold the full card number, and we never keep one.

If we read no number at all, or a long run of digits that is not a valid number, a person looks before
delivery: OCR can miss embossed digits, and a missed number must never go out unmasked.
"""
import io

import cv2
import numpy as np
from PIL import Image

from app.media import card, jpeg, numbers
from app.media.ocr import get_ocr
from app.media.result import Outcome, fail, ok

BACK_WORDS = ("SIGNATURE", "AUTHORISED", "AUTHORIZED", "NOT VALID UNLESS", "CVV", "CVC", "SECURITY CODE")


def _read(img: Image.Image):
    return get_ocr().read(cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR))


def process(img: Image.Image, rules: dict, options: dict) -> Outcome:
    mode = options.get("mask_mode") or rules.get("mask_mode", "we_mask")
    o, _gray = card.process(img, rules)
    o.delete_original = True
    if not o.input_ok or o.output is None:
        o.output, o.output_checks, o.preview = None, [], None
        return o
    flat = Image.open(io.BytesIO(o.output)).convert("RGB")
    lines = _read(flat)
    text = " ".join(line.text.upper() for line in lines)
    if any(w in text for w in BACK_WORDS):
        o.input_checks.append(fail("front_only", "This is the back of the card. Send the front only. Never send "
                                   "a photo of the back: it shows the security code (CVV).", "back of card"))
        o.output, o.output_checks, o.preview = None, [], None
        return o
    o.input_checks.append(ok("front_only"))

    found, longest = numbers.scan(lines)
    if found and mode == "check_only":
        o.input_checks.append(fail("number_hidden", "Your photo shows the whole card number. Cover the middle "
                                   "digits with a strip of paper (keep the first 6 and last 4 showing) and take "
                                   "the photo again. Or choose \"We hide the digits for you\".",
                                   f"{found[0].length} digits readable"))
        o.output, o.output_checks, o.preview = None, [], None
        return o
    final = numbers.mask(flat, lines, found) if found else flat
    if found:
        o.input_checks.append(ok("number_found", f"{found[0].length}-digit card number, Luhn valid"))
    elif longest >= numbers.LONG_RUN:
        o.weak, o.staff_reason = True, ("A long number was read but it is not a valid card number. A person checks "
                                        "that no full card number shows before delivery.")
    elif longest < numbers.KEEP_LAST:  # a covered card still shows its last 4; an expiry (12/29) is not that
        o.weak, o.staff_reason = True, ("No card number was read (a numberless card, or OCR missed embossed "
                                        "digits). A person checks that no full number shows before delivery.")
    else:
        o.input_checks.append(ok("number_found", f"only {longest} digits showing: already covered"))

    out = rules["output"]
    data = jpeg.fit_jpeg(final, out["min_kb"], out["max_kb"], min_quality=out.get("min_quality", 80))
    if data is None:
        o.output, o.output_checks, o.preview = None, [], None
        o.staff_reason = f"No JPEG quality of {out.get('min_quality', 80)} or more fits the KB range."
        return o
    o.output, o.preview = data, jpeg.preview(final)
    again, _ = numbers.scan(_read(Image.open(io.BytesIO(data)).convert("RGB")))
    o.output_checks = card.measure_output(data, rules)
    o.output_checks.append(ok("number_hidden", f"first {numbers.KEEP_FIRST} and last {numbers.KEEP_LAST} at most")
                           if not again else fail("number_hidden", "a full card number is still readable"))
    if again:  # never deliver it, even after a person looks
        o.output, o.preview = None, None
        o.staff_reason = "Masking did not hide the whole card number. Ask the customer to cover it with paper."
    o.confidence = 1.0 if found else 0.0
    o.provider = "rapidocr"
    return o
