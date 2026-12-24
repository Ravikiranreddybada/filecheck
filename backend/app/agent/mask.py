"""Mask personal values before text is stored or goes to an LLM (plan 7.2).

Names can still pass. That is why the first bot message says "This is a demo. Do not send real personal data."
"""
import re

_PATTERNS = [
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[email]"),
    (re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b", re.I), "[id]"),  # PAN-like
    (re.compile(r"\b[A-Z]\d{7}\b", re.I), "[id]"),  # passport-like
    (re.compile(r"\b\d{4}[ -]?\d{4}[ -]?\d{4}\b"), "[number]"),  # Aadhaar-like, 12 digits
    (re.compile(r"\+?\d[\d -]{6,}\d"), "[number]"),  # phone numbers and other long numbers
    (re.compile(r"\b\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}\b"), "[date]"),
]


def mask(text: str) -> str:
    out = text or ""
    for pattern, repl in _PATTERNS:
        out = pattern.sub(repl, out)
    return out
