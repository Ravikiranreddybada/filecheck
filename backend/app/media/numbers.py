"""Reading numbers on cards: payment card numbers (Luhn), and the PAN's own structure.

A payment card number (PAN) is 13 to 19 digits, and its last digit is a Luhn check digit (ISO/IEC 7812).
PCI DSS lets a business show at most the first 6 and the last 4 digits. So when a merchant, an exchange or a
bank's dispute team asks for "a photo of your card", the middle digits must be hidden. We find the number
with OCR, check it with Luhn so we hide a real card number and not a phone number, and black out the middle.

An Indian PAN is AAAAA9999A: five letters, four digits, a letter. The 4th letter says who holds it (P is a
person), and for a person the 5th letter is the first letter of the surname (Income Tax Department).
"""
import re
from dataclasses import dataclass

from PIL import Image, ImageDraw

from app.media.ocr import Line

KEEP_FIRST, KEEP_LAST = 6, 4  # PCI DSS: the most of a card number that may be shown
PAN_LENGTHS = range(13, 20)
LONG_RUN = 11  # a row with this many digits and no valid card number may be a misread number: a person looks


def luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


@dataclass
class Digit:
    line: int  # index into the lines list
    pos: int  # character index in that line's text


@dataclass
class CardNumber:
    digits: list[Digit]

    @property
    def length(self) -> int:
        return len(self.digits)


def _cy(line: Line) -> float:
    return sum(p[1] for p in line.box) / 4


def _rows(lines: list[Line]) -> list[list[int]]:
    """Line indexes grouped into rows (same height on the card), each row left to right."""
    boxed = sorted((i for i, ln in enumerate(lines) if ln.box), key=lambda i: _cy(lines[i]))
    rows: list[list[int]] = []
    for i in boxed:
        b = lines[i].box
        h = abs(b[3][1] - b[0][1]) or 1.0
        if rows and abs(_cy(lines[i]) - _cy(lines[rows[-1][-1]])) < 0.6 * h:
            rows[-1].append(i)
        else:
            rows.append([i])
    return [sorted(r, key=lambda i: lines[i].box[0][0]) for r in rows]


def _runs(lines: list[Line], row: list[int]) -> list[list[Digit]]:
    """Runs of digits in one row. Spaces, dashes and the gap between two boxes do not break a run;
    a letter or another sign does (so "12/29" after the number is a run of its own)."""
    runs: list[list[Digit]] = [[]]
    for i in row:
        for pos, ch in enumerate(lines[i].text):
            if ch.isdigit():
                runs[-1].append(Digit(i, pos))
            elif ch not in " -" and runs[-1]:
                runs.append([])
    return [r for r in runs if r]


def scan(lines: list[Line]) -> tuple[list[CardNumber], int]:
    """Card numbers that pass Luhn, and the longest run of digits on any row (to spot a misread number)."""
    found: list[CardNumber] = []
    longest = 0
    for row in _rows(lines):
        for run in _runs(lines, row):
            longest = max(longest, len(run))
            text = "".join(lines[d.line].text[d.pos] for d in run)
            hit = None
            for n in sorted(PAN_LENGTHS, reverse=True):  # OCR may add a stray digit at either end
                for start in range(0, len(text) - n + 1):
                    if luhn_ok(text[start:start + n]):
                        hit = run[start:start + n]
                        break
                if hit:
                    break
            if hit:
                found.append(CardNumber(hit))
    return found, longest


def _lerp(a, b, t):
    return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t


def _out(p, q, pad):
    """p moved away from q by pad times their distance (grows the box a little up or down)."""
    return p[0] + (p[0] - q[0]) * pad, p[1] + (p[1] - q[1]) * pad


def mask(img: Image.Image, lines: list[Line], numbers: list[CardNumber]) -> Image.Image:
    """Black out all but the first 6 and the last 4 digits of each number. Each line's box is split evenly
    across its characters (card numbers are printed in a fixed-width face), with a margin either side."""
    out = img.copy()
    draw = ImageDraw.Draw(out)
    for num in numbers:
        by_line: dict[int, list[int]] = {}
        for d in num.digits[KEEP_FIRST:num.length - KEEP_LAST]:
            by_line.setdefault(d.line, []).append(d.pos)
        for li, positions in by_line.items():
            tl, tr, br, bl = lines[li].box
            n = max(1, len(lines[li].text))
            t0 = max(0.0, (min(positions) - 0.35) / n)
            t1 = min(1.0, (max(positions) + 1.35) / n)
            top0, top1 = _lerp(tl, tr, t0), _lerp(tl, tr, t1)
            bot0, bot1 = _lerp(bl, br, t0), _lerp(bl, br, t1)
            draw.polygon([_out(top0, bot0, 0.2), _out(top1, bot1, 0.2), _out(bot1, top1, 0.2),
                          _out(bot0, top0, 0.2)], fill=(0, 0, 0))
    return out


# ---------- PAN (India) ----------
PAN_RE = re.compile(r"^[A-Z]{5}\d{4}[A-Z]$")
PAN_HOLDERS = {"P": "a person", "C": "a company", "H": "a Hindu undivided family", "F": "a firm",
               "A": "an association of persons", "T": "a trust", "B": "a body of individuals",
               "L": "a local authority", "J": "an artificial juridical person", "G": "the government"}


def pan_problem(number: str, name: str = "") -> str:
    """Why a PAN read from a card cannot be right for a person's card or loan application. Empty when fine.

    Only checks what the number itself says; it does not ask the Income Tax Department."""
    number = number.strip().upper()
    if not PAN_RE.match(number):
        return f"{number!r} is not in the PAN pattern AAAAA9999A."
    holder = number[3]
    if holder not in PAN_HOLDERS:
        return f"The 4th letter of {number} ({holder}) is not a PAN holder type."
    if holder != "P":
        return f"{number} belongs to {PAN_HOLDERS[holder]}, not a person. A personal card needs a personal PAN."
    # The 5th letter is the first letter of the surname. Names are written surname-first or surname-last
    # (and initials stand in for words), so any word of the name may be the surname.
    words = [w for w in re.split(r"[^A-Z]+", name.upper()) if w]
    if words and number[4] not in {w[0] for w in words}:
        return f"The 5th letter of {number} ({number[4]}) is not the first letter of any part of the name {name}."
    return ""
