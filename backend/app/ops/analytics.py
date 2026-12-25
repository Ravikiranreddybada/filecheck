"""Analytics and the SLA report (plan 3.2, V2). Read-only: nothing here changes an order.

Every number comes from rows we already keep: orders, items, the add-only event history, checks,
decisions and alerts. No personal data is read: no labels, phone numbers or extracted fields.
"""
import csv
import io
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import clock
from app.models import Alert, Check, Decision, File, Order, OrderEvent, OrderItem, Spec

STEPS = {"checking": "File check", "in_review": "Review", "approved": "Delivery"}
DONE_BY_STAFF = ("approve", "reject", "redo", "refund")


@dataclass
class Scope:
    since: datetime
    orders: list[Order]
    items: list[OrderItem]


def scope(db: Session, days: int, samples_only: bool = False) -> Scope:
    """Orders made in the last `days` days. The demo role sees sample orders only (plan 7.7)."""
    days = max(1, min(int(days), 90))
    since = clock.now() - timedelta(days=days)
    orders = list(db.scalars(select(Order).where(Order.created_at >= since).order_by(Order.created_at)))
    if samples_only:
        sample_ids = _sample_order_ids(db, [o.id for o in orders])
        orders = [o for o in orders if o.id in sample_ids]
    ids = [o.id for o in orders]
    items = list(db.scalars(select(OrderItem).where(OrderItem.order_id.in_(ids)))) if ids else []
    return Scope(since, orders, [i for i in items if i.state != "removed"])


def _sample_order_ids(db: Session, order_ids: list[str]) -> set[str]:
    if not order_ids:
        return set()
    rows = db.execute(select(OrderItem.order_id, func.count(File.id),
                             func.count(File.id).filter(File.is_sample.is_(True)))
                      .join(File, File.item_id == OrderItem.id).where(OrderItem.order_id.in_(order_ids))
                      .group_by(OrderItem.order_id)).all()
    return {oid for oid, total, samples in rows if total and total == samples}


def _median(xs: list[float]) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    m = len(s) // 2
    return s[m] if len(s) % 2 else (s[m - 1] + s[m]) / 2


def _p90(xs: list[float]) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    return s[min(len(s) - 1, int(0.9 * len(s)))]


def step_seconds(db: Session, item_ids: list[str]) -> dict[str, dict[str, float]]:
    """Seconds each item spent in each working step, summed over every visit, from the event history."""
    out: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    if not item_ids:
        return out
    events = db.scalars(select(OrderEvent).where(OrderEvent.item_id.in_(item_ids)).order_by(OrderEvent.id))
    last: dict[str, OrderEvent] = {}
    for e in events:
        prev = last.get(e.item_id)
        if prev is not None and prev.to_state in STEPS and e.to_state != prev.to_state:
            out[e.item_id][prev.to_state] += (e.created_at - prev.created_at).total_seconds()
        if prev is None or e.to_state != prev.to_state:
            last[e.item_id] = e
    return out


def _decisions(db: Session, item_ids: list[str]) -> dict[str, list[Decision]]:
    out: dict[str, list[Decision]] = defaultdict(list)
    if item_ids:
        for d in db.scalars(select(Decision).where(Decision.item_id.in_(item_ids)).order_by(Decision.created_at)):
            out[d.item_id].append(d)
    return out


def _late_ids(db: Session, item_ids: list[str]) -> set[str]:
    if not item_ids:
        return set()
    wanted = set(item_ids)
    keys = db.scalars(select(Alert.key).where(Alert.type == "sla_late"))
    return {k.split(":")[1] for k in keys if k.split(":")[1] in wanted}


def _failed_rules(db: Session, item_ids: list[str]) -> dict[str, set[str]]:
    out: dict[str, set[str]] = defaultdict(set)
    if item_ids:
        for item_id, rule in db.execute(select(Check.item_id, Check.rule).where(
                Check.item_id.in_(item_ids), Check.passed.is_(False))):
            out[item_id].add(rule)
    return out


def shadow_compare(decisions: dict[str, list[Decision]]) -> dict:
    """Shadow mode: what auto-approve would have done, next to what staff did (plan 3.2)."""
    table: Counter = Counter()
    for ds in decisions.values():
        shadow = next((d for d in reversed(ds) if d.action == "shadow"), None)
        staff = next((d for d in reversed(ds) if not d.by_auto and d.action in DONE_BY_STAFF), None)
        if shadow is None or staff is None:
            continue
        would = "approve" if shadow.reason.startswith("would approve") else "staff"
        did = "approve" if staff.action == "approve" else "send_back"
        table[f"{would}|{did}"] += 1
    total = sum(table.values())
    agree = table["approve|approve"] + table["staff|send_back"]
    return {
        "compared": total,
        "agree": agree,
        "agree_share": round(agree / total, 3) if total else None,
        # The one that matters: the machine would have approved a file that staff sent back.
        "would_approve_staff_sent_back": table["approve|send_back"],
        "would_send_staff_approved": table["staff|approve"],
    }


# The order the file-check steps run in (app/jobs/tasks.py, app/media/pipeline.py). Unknown names go last.
PROCESS_STEPS = ["queue_wait", "read", "decode", "face", "background", "resize", "encode", "preview", "measure",
                 "signature", "document", "artwork", "pipeline"]


def processing_ms(items) -> dict[str, dict]:
    """Median and p90 milliseconds of each file-check step, from the last run on each item."""
    per: dict[str, list[float]] = defaultdict(list)
    for i in items:
        for k, v in (i.timings or {}).items():
            per[k].append(float(v))
    names = sorted(per, key=lambda k: (PROCESS_STEPS.index(k) if k in PROCESS_STEPS else len(PROCESS_STEPS), k))
    return {k: {"count": len(per[k]), "median_ms": _median(per[k]), "p90_ms": _p90(per[k])} for k in names}


def summary(db: Session, days: int = 14, samples_only: bool = False) -> dict:
    sc = scope(db, days, samples_only)
    ids = [i.id for i in sc.items]
    timing = step_seconds(db, ids)
    decisions = _decisions(db, ids)
    late = _late_ids(db, ids)
    failed = _failed_rules(db, ids)
    specs = {s.id: s for s in db.scalars(select(Spec))}

    per_day: dict[str, Counter] = defaultdict(Counter)
    for o in sc.orders:
        per_day[o.created_at.date().isoformat()][o.channel] += 1
    start = sc.since.date()
    days_list = [(start + timedelta(days=n)).isoformat() for n in range((clock.now().date() - start).days + 1)]

    delivered = [i for i in sc.items if i.state == "delivered"]
    auto_ids = {i for i, ds in decisions.items() if any(d.action == "approve" and d.by_auto for d in ds)}
    no_human = [i for i in delivered if i.id in auto_ids]

    steps = {}
    for state, name in STEPS.items():
        xs = [t[state] for t in timing.values() if state in t]
        steps[name] = {"count": len(xs), "median_s": _median(xs), "p90_s": _p90(xs)}
    paid_to_done = [(i.delivered_at - o.paid_at).total_seconds()
                    for o in sc.orders if o.paid_at for i in o.items if i.delivered_at]
    steps["Paid to delivered"] = {"count": len(paid_to_done), "median_s": _median(paid_to_done),
                                  "p90_s": _p90(paid_to_done)}

    reasons = Counter(rule for rules in failed.values() for rule in rules)
    rejects = Counter(d.reason for ds in decisions.values() for d in ds if d.action == "reject" and d.reason)
    auto_actions = Counter(d.action for ds in decisions.values() for d in ds if d.by_auto)
    audits = Counter(d.action for ds in decisions.values() for d in ds if d.action.startswith("audit"))

    return {
        "days": (clock.now() - sc.since).days,
        "since": sc.since.isoformat(),
        "samples_only": samples_only,
        "orders": len(sc.orders),
        "items": len(sc.items),
        "orders_per_day": [{"day": d, "web": per_day[d]["web"], "whatsapp": per_day[d]["whatsapp"],
                            "total": sum(per_day[d].values())} for d in days_list],
        "channels": dict(Counter(o.channel for o in sc.orders)),
        "item_states": dict(Counter(i.state for i in sc.items)),
        "by_spec": dict(Counter(specs[i.spec_id].name for i in sc.items if i.spec_id in specs)),
        "delivered": len(delivered),
        "no_human": len(no_human),
        "no_human_share": round(len(no_human) / len(delivered), 3) if delivered else None,
        "steps": steps,
        "processing": processing_ms(sc.items),
        "failure_reasons": [{"rule": r, "items": n} for r, n in reasons.most_common(10)],
        "staff_reject_reasons": [{"reason": r, "items": n} for r, n in rejects.most_common(5)],
        "late_items": len(late),
        "late_share": round(len(late) / len(sc.items), 3) if sc.items else None,
        "auto": {"approved": auto_actions["approve"], "to_staff": auto_actions["to_staff"],
                 "shadow": auto_actions["shadow"], "shadow_compare": shadow_compare(decisions)},
        "audits": {"asked": audits["audit"], "ok": audits["audit_ok"], "bad": audits["audit_bad"],
                   "open": audits["audit"] - audits["audit_ok"] - audits["audit_bad"]},
    }


CSV_COLUMNS = ["order_code", "channel", "spec", "order_created", "item_state", "paid_at", "delivered_at",
               "check_seconds", "review_seconds", "delivery_seconds", "approved_by", "auto_score", "late",
               "failed_checks"]


def _iso(t: datetime | None) -> str:
    return t.isoformat(timespec="seconds") if t else ""


def _secs(x: float | None) -> str:
    return f"{x:.0f}" if x else ""


def items_csv(db: Session, days: int = 1, samples_only: bool = False) -> str:
    """One row per item: the SLA report CSV. No names, phone numbers or document values."""
    sc = scope(db, days, samples_only)
    ids = [i.id for i in sc.items]
    timing, decisions = step_seconds(db, ids), _decisions(db, ids)
    late, failed = _late_ids(db, ids), _failed_rules(db, ids)
    orders = {o.id: o for o in sc.orders}
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(CSV_COLUMNS)
    for i in sorted(sc.items, key=lambda x: (orders[x.order_id].created_at, x.created_at)):
        o = orders[i.order_id]
        ds = decisions.get(i.id, [])
        approve = next((d for d in ds if d.action == "approve"), None)
        scored = next((d for d in reversed(ds) if d.by_auto and d.score is not None), None)
        t = timing.get(i.id, {})
        w.writerow([o.code, o.channel, i.spec.code, _iso(o.created_at), i.state, _iso(o.paid_at),
                    _iso(i.delivered_at), _secs(t.get("checking")), _secs(t.get("in_review")),
                    _secs(t.get("approved")),
                    "" if approve is None else ("auto" if approve.by_auto else "staff"),
                    "" if scored is None else f"{scored.score:.1f}", "yes" if i.id in late else "no",
                    " ".join(sorted(failed.get(i.id, ())))])
    return buf.getvalue()


def _mins(s: float | None) -> str:
    if s is None:
        return "-"
    return f"{s:.0f}s" if s < 120 else f"{s / 60:.0f} min"


def report_text(db: Session) -> str:
    """The daily SLA summary sent to Telegram."""
    a = summary(db, days=1)
    ch = a["channels"]
    share = "-" if a["no_human_share"] is None else f"{a['no_human_share']:.0%}"
    steps = a["steps"]
    top = ", ".join(f"{r['rule']} {r['items']}" for r in a["failure_reasons"][:3]) or "none"
    sc = a["auto"]["shadow_compare"]
    lines = [
        "Daily SLA report (last 24 hours)",
        f"Orders: {a['orders']} (web {ch.get('web', 0)}, WhatsApp {ch.get('whatsapp', 0)}), items {a['items']}",
        f"Delivered: {a['delivered']}, with no staff work: {a['no_human']} ({share})",
        f"File check median {_mins(steps['File check']['median_s'])}, review median "
        f"{_mins(steps['Review']['median_s'])} (p90 {_mins(steps['Review']['p90_s'])}), "
        f"paid to delivered median {_mins(steps['Paid to delivered']['median_s'])}",
        f"Late items: {a['late_items']}",
        f"Top failed checks: {top}",
        f"Auto-approve: {a['auto']['approved']} approved, {a['auto']['to_staff']} sent to staff, "
        f"{a['auto']['shadow']} shadow",
    ]
    if sc["compared"]:
        lines.append(f"Shadow vs staff: {sc['agree']}/{sc['compared']} agree, "
                     f"{sc['would_approve_staff_sent_back']} would have approved a file staff sent back")
    if a["audits"]["asked"]:
        lines.append(f"Audits: {a['audits']['ok']} ok, {a['audits']['bad']} bad, {a['audits']['open']} open")
    lines.append("CSV: ops dashboard, Analytics, Download CSV")
    return "\n".join(lines)
