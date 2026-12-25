"""Auto-approve (plan section 9, V2): hard checks first, score second. The AI never decides; this code does.

Modes, set by an admin at once (the kill switch), kept in settings_kv "auto:mode":
- off:    nothing is recorded; staff review every item.
- shadow: we record what we would do (Decision action "shadow"); staff still decide. Analytics compares the two.
- on:     items that pass every hard check and reach the score limit are approved with no staff action.
          A fixed 10% of them (by item id, so the sample is stable) also get a later staff audit.

Score, 0 to 100, from the margins the checks measured:
- photo:     the lower of image quality (sharpness, grain, plain and light background) and the face
             check (head tilt). Grain and wall level are measured on their own because noise raises the
             sharpness number and a grey wall can still look "plain" (found with the labelled set).
- document:  OCR confidence. The match with the customer's confirmed fields is a hard check (needs_staff_check).
             A check-only statement reads nothing, so it scores 100 once every hard check passes.
- signature: how far the ink fill sits inside the spec's range.
The limit is chosen with `python -m app.cli calibrate` on the labelled samples (docs/auto-approve.md).
"""
import hashlib
import re
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Check, Decision, Extraction, File, KeyValue, Order, OrderItem

MODES = ("off", "shadow", "on")
BLUR_MIN = 40.0  # same floor as app.media.photo.BLUR_MIN
MAX_TILT_DEG = 8.0  # same as app.media.photo.MAX_TILT_DEG


@dataclass
class Verdict:
    score: float
    hard_ok: bool
    reasons: list[str] = field(default_factory=list)

    def would_approve(self, limit: float) -> bool:
        return self.hard_ok and self.score >= limit

    def why(self, limit: float) -> str:
        if not self.hard_ok:
            return "; ".join(self.reasons)
        return f"score {self.score:.0f} " + (f">= limit {limit:.0f}" if self.score >= limit else f"< limit {limit:.0f}")


def needs_fields(spec) -> bool:
    """A document whose fields we read must have them confirmed by the customer. A check-only statement
    reads none, so it goes straight on."""
    return spec.kind == "document" and bool(spec.rules.get("fields"))


# ---------- the switch ----------
def _kv(db: Session, key: str) -> str | None:
    kv = db.get(KeyValue, key)
    return kv.value if kv else None


def _set_kv(db: Session, key: str, value: str) -> None:
    kv = db.get(KeyValue, key)
    if kv:
        kv.value = value
    else:
        db.add(KeyValue(key=key, value=value))


def get_mode(db: Session) -> str:
    mode = _kv(db, "auto:mode") or get_settings().auto_approve_mode
    return mode if mode in MODES else "off"


def get_limit(db: Session) -> float:
    raw = _kv(db, "auto:threshold")
    return float(raw) if raw else get_settings().auto_approve_threshold


def set_mode(db: Session, mode: str, limit: float | None = None) -> None:
    if mode not in MODES:
        raise ValueError(f"mode is one of {', '.join(MODES)}")
    if limit is not None and not 0 <= limit <= 100:
        raise ValueError("the limit is 0 to 100")
    _set_kv(db, "auto:mode", mode)
    if limit is not None:
        _set_kv(db, "auto:threshold", str(limit))


def in_audit_sample(item_id: str) -> bool:
    """A stable 10% sample: the same item always gives the same answer."""
    pct = get_settings().audit_percent
    return int(hashlib.sha256(item_id.encode()).hexdigest()[:8], 16) % 100 < pct


# ---------- the score ----------
def _num(text: str) -> float | None:
    m = re.search(r"-?\d+(?:\.\d+)?", text or "")
    return float(m.group()) if m else None


def _clamp(x: float) -> float:
    return max(0.0, min(100.0, x))


GRAIN_OK = 1.0  # mean grain on the face at or under this = 100; each 1.0 more takes 50 off
WALL_OK = {"white": 240.0, "light": 200.0}  # wall level at or over this = 100; each 25 under takes 50 off


def _level(text: str) -> float | None:
    m = re.search(r"level (\d+(?:\.\d+)?)", text or "")
    return float(m.group(1)) if m else None


def photo_score(checks: dict, rules: dict | None = None) -> float:
    """checks: rule name -> a saved Check or a pipeline CheckResult (both have .measured)."""
    rules = rules or {}
    wall = rules.get("background") or ("light" if rules.get("check_only") else "white")
    parts = []
    if (c := checks.get("sharp")) and (v := _num(c.measured)) is not None:
        parts.append(_clamp(100 * v / (2 * BLUR_MIN)))  # 40 (the floor) = 50, 80 or more = 100
    if (c := checks.get("grain")) and (v := _num(c.measured)) is not None:
        parts.append(_clamp(100 - 50 * max(0.0, v - GRAIN_OK)))
    if c := checks.get("background"):
        if (v := _num(c.measured)) is not None:
            parts.append(_clamp(v))  # share of plain background, in %
        if (lv := _level(c.measured)) is not None:
            parts.append(_clamp(100 - 2 * max(0.0, WALL_OK.get(wall, 240.0) - lv)))
    quality = min(parts) if parts else 100.0
    face = 100.0
    if (c := checks.get("head_straight")) and (v := _num(c.measured)) is not None:
        face = _clamp(100 - abs(v) * 50 / MAX_TILT_DEG)  # 0 deg = 100, the 8 deg limit = 50
    return min(quality, face)


def signature_score(checks: dict[str, Check], rules: dict) -> float:
    c = checks.get("ink_fill")
    v = _num(c.measured) if c else None
    rng = (rules or {}).get("ink_fill") or []  # e.g. [0.80, 0.85] in app/specs/catalog.py
    if v is None or len(rng) < 2 or rng[1] <= rng[0]:
        return 100.0
    lo, hi = rng[0], rng[1]
    mid, half = (lo + hi) / 2, (hi - lo) / 2
    return _clamp(100 - 50 * abs(v - mid) / half)  # middle of the range = 100, its edge = 50


def judge(db: Session, item: OrderItem) -> Verdict:
    """Hard checks, then the score. Reads only what the pipeline saved."""
    reasons: list[str] = []
    last_run = db.scalar(select(Check.run).where(Check.item_id == item.id).order_by(Check.run.desc()).limit(1))
    rows = list(db.scalars(select(Check).where(Check.item_id == item.id, Check.run == last_run))) if last_run else []
    if not rows:
        reasons.append("no checks saved")
    failed = [c.rule for c in rows if not c.passed]
    if failed:
        reasons.append("failed: " + ", ".join(sorted(set(failed))))
    if not db.scalar(select(File.id).where(File.item_id == item.id, File.kind == "final", File.deleted_at.is_(None))):
        reasons.append("no final file")
    if item.needs_staff_check:
        reasons.append("flagged for staff (weak read, changed fields, or output note)")
    if needs_fields(item.spec) and item.waiting_for != "confirmed":
        reasons.append("fields not confirmed by the customer")

    ocr = None
    if item.spec.kind == "document":
        ocr = db.scalar(select(Extraction).where(Extraction.item_id == item.id, Extraction.provider != "customer")
                        .order_by(Extraction.created_at.desc()).limit(1))
    confidence = ocr.confidence if ocr else (1.0 if item.spec.rules.get("check_only") else None)
    score = score_of(item.spec.kind, {c.rule: c for c in rows}, item.spec.rules, confidence)
    return Verdict(round(score, 1), not reasons, reasons)


def score_of(kind: str, by_rule: dict, rules: dict, ocr_confidence: float | None = None) -> float:
    if kind == "photo":
        return photo_score(by_rule, rules)
    if kind == "document":
        return _clamp(100 * ocr_confidence) if ocr_confidence is not None else 0.0
    if kind == "image":  # card artwork: exact pixels, format and content checks, nothing to grade
        return 100.0 if by_rule and all(c.passed for c in by_rule.values()) else 0.0
    return signature_score(by_rule, rules)


def judge_outcome(kind: str, rules: dict, outcome) -> Verdict:
    """The same verdict, straight from a pipeline Outcome (no database). Used by `app.cli calibrate`.

    The customer-side hard checks (fields confirmed, fields unchanged) do not apply to photos."""
    reasons = []
    failed = [c.rule for c in outcome.input_checks + outcome.output_checks if not c.passed]
    if failed:
        reasons.append("failed: " + ", ".join(sorted(set(failed))))
    if not outcome.output_ok:
        reasons.append("no final file")
    if outcome.weak or outcome.staff_reason:
        reasons.append("flagged for staff")
    by_rule = {c.rule: c for c in outcome.input_checks + outcome.output_checks}
    score = score_of(kind, by_rule, rules, outcome.confidence if kind == "document" else None)
    return Verdict(round(score, 1), not reasons, reasons)


# ---------- the decision ----------
def consider(db: Session, order: Order, item: OrderItem) -> bool:
    """Call right after an item enters review. Returns True if it was approved with no staff action."""
    mode = get_mode(db)
    if mode == "off" or item.state != "in_review":
        return False
    limit = get_limit(db)
    v = judge(db, item)
    would = v.would_approve(limit)
    if mode == "shadow":
        db.add(Decision(item_id=item.id, action="shadow", by_auto=True, score=v.score,
                        reason=("would approve: " if would else "would send to staff: ") + v.why(limit)))
        return False
    if not would:
        db.add(Decision(item_id=item.id, action="to_staff", by_auto=True, score=v.score, reason=v.why(limit)))
        return False
    from app.orders.service import approve_now

    db.add(Decision(item_id=item.id, action="approve", by_auto=True, score=v.score, reason=v.why(limit)))
    if in_audit_sample(item.id):
        db.add(Decision(item_id=item.id, action="audit", by_auto=True, score=v.score,
                        reason="random 10% audit: staff check this file after delivery"))
    approve_now(db, order, item, "auto")
    return True


def audit_pending_ids(db: Session) -> list[str]:
    asked = set(db.scalars(select(Decision.item_id).where(Decision.action == "audit")))
    done = set(db.scalars(select(Decision.item_id).where(Decision.action.in_(("audit_ok", "audit_bad")))))
    return sorted(asked - done)


def record_audit(db: Session, item: OrderItem, ok: bool, user_id: str, reason: str) -> None:
    from app.core import alerts

    if item.id not in audit_pending_ids(db):
        raise ValueError("This item has no open audit.")
    db.add(Decision(item_id=item.id, action="audit_ok" if ok else "audit_bad", by_user=user_id, reason=reason[:500]))
    if not ok:
        alerts.raise_alert(db, "audit", f"audit:{item.id}",
                           f"An auto-approved file failed the staff audit ({reason[:120]}). "
                           "Consider turning auto-approve off in Settings.", item.order_id)
