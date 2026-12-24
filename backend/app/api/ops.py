"""Ops dashboard routes (plan 7.7). Every route needs a login; the demo role sees sample orders only."""
from fastapi import Depends, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.routing import Router
from app.core import clock, crypto
from app.core.config import get_settings
from app.core.db import DB
from app.core.storage import get_storage
from app.jobs.queue import retry_failed
from app.models import Alert, Check, Decision, Extraction, File, Job, Order, OrderEvent, OrderItem, Spec
from app.ops import analytics, auth
from app.ops.auth import Staff
from app.orders import auto, service
from app.orders.service import OrderError

router = Router(prefix="/api/ops")  # app/api/routing.py: why not APIRouter
QUEUE_STATES = ("in_review", "approved", "checking", "needs_customer", "ready", "waiting_file")


class Login(BaseModel):
    email: str
    password: str


class Reason(BaseModel):
    reason: str = ""


class AutoSettings(BaseModel):
    mode: str
    limit: float | None = None


class AuditVerdict(BaseModel):
    ok: bool
    reason: str = ""


class SpecStatus(BaseModel):
    status: str
    checked_on: str = ""


def _run(fn, *args):
    try:
        return fn(*args)
    except OrderError as e:
        raise HTTPException(e.status, str(e)) from None


@router.post("/login")
def login(body: Login, request: Request, response: Response, db: Session = DB) -> dict:
    ip = request.client.host if request.client else "-"
    user = auth.login(db, response, body.email, body.password, ip)
    return {"email": user.email, "role": user.role}


@router.post("/logout")
def logout(response: Response) -> dict:
    auth.logout(response)
    return {"ok": True}


@router.get("/me")
def me(staff: Staff = Depends(auth.current)) -> dict:
    return {"email": staff.email, "role": staff.role}


def _row(db: Session, item: OrderItem, order: Order) -> dict:
    left = (item.sla_deadline - clock.now()).total_seconds() if item.sla_deadline else None
    return {"item_id": item.id, "order_id": order.id, "order_code": order.code, "channel": order.channel,
            "spec": item.spec.name, "kind": item.spec.kind, "state": item.state, "order_state": order.state,
            "reason": item.reason, "needs_staff_check": item.needs_staff_check,
            "sla_step": item.sla_step, "sla_deadline": item.sla_deadline.isoformat() if item.sla_deadline else None,
            "seconds_left": left, "claimed_by": item.claimed_by, "is_sample": auth.order_is_sample(db, order.id)}


@router.get("/queue")
def queue(state: str = "in_review", staff: Staff = Depends(auth.current), db: Session = DB) -> list[dict]:
    """Items by deadline: the most urgent first. Items with no deadline go last."""
    states = QUEUE_STATES if state == "all" else (state,)
    rows = db.execute(select(OrderItem, Order).join(Order, Order.id == OrderItem.order_id)
                      .where(OrderItem.state.in_(states))
                      .order_by(OrderItem.sla_deadline.asc().nulls_last(), OrderItem.created_at).limit(200)).all()
    out = []
    for item, order in rows:
        if staff.role == "demo" and not auth.order_is_sample(db, order.id):
            continue
        out.append(_row(db, item, order))
    return out


def _item(db: Session, staff: Staff, item_id: str) -> OrderItem:
    item = db.get(OrderItem, item_id)
    if item is None:
        raise HTTPException(404, "Not found.")
    auth.may_see(db, staff, item.order_id)
    return item


@router.get("/items/{item_id}")
def item_detail(item_id: str, staff: Staff = Depends(auth.current), db: Session = DB) -> dict:
    item = _item(db, staff, item_id)
    order = db.get(Order, item.order_id)
    files = list(db.scalars(select(File).where(File.item_id == item.id).order_by(File.created_at)))
    checks = list(db.scalars(select(Check).where(Check.item_id == item.id).order_by(Check.run.desc(), Check.stage,
                                                                                    Check.created_at)))
    extractions = list(db.scalars(select(Extraction).where(Extraction.item_id == item.id)
                                  .order_by(Extraction.created_at)))
    events = list(db.scalars(select(OrderEvent).where(OrderEvent.order_id == order.id).order_by(OrderEvent.id)))
    decisions = list(db.scalars(select(Decision).where(Decision.item_id == item.id).order_by(Decision.created_at)))
    return {
        **_row(db, item, order),
        "label": service.label(item), "options": item.options, "rules": item.spec.rules,
        "files": [{"id": f.id, "kind": f.kind, "mime": f.mime, "size_bytes": f.size_bytes, "sha256": f.sha256,
                   "is_sample": f.is_sample, "deleted": f.deleted_at is not None,
                   "url": None if f.deleted_at else f"/api/ops/files/{f.id}"} for f in files],
        "checks": [{"run": c.run, "stage": c.stage, "rule": c.rule, "passed": c.passed, "measured": c.measured,
                    "message": c.message} for c in checks],
        "extractions": [{"provider": e.provider, "confidence": e.confidence,
                         "values": crypto.decrypt_json(e.values_enc)} for e in extractions],
        "events": [{"at": e.created_at.isoformat(), "item": e.item_id == item.id, "from": e.from_state,
                    "to": e.to_state, "actor": e.actor, "note": e.note} for e in events],
        "decisions": [{"at": d.created_at.isoformat(), "action": d.action, "by": d.by_user, "reason": d.reason,
                       "by_auto": d.by_auto, "score": d.score} for d in decisions],
    }


@router.get("/files/{file_id}")
def file(file_id: str, staff: Staff = Depends(auth.current), db: Session = DB) -> Response:
    f = db.get(File, file_id)
    if f is None or f.deleted_at is not None or f.item_id is None:
        raise HTTPException(404, "Not found.")
    item = db.get(OrderItem, f.item_id)
    auth.may_see(db, staff, item.order_id)
    return Response(get_storage().get(f.storage_key), media_type=f.mime,
                    headers={"Cache-Control": "no-store", "Content-Disposition": "inline"})


@router.post("/items/{item_id}/claim")
def claim(item_id: str, staff: Staff = Depends(auth.current), db: Session = DB) -> dict:
    _item(db, staff, item_id)
    _run(service.claim, db, item_id, staff.id)
    return {"ok": True}


@router.post("/items/{item_id}/approve")
def approve(item_id: str, staff: Staff = Depends(auth.current), db: Session = DB) -> dict:
    _item(db, staff, item_id)
    _run(service.approve, db, item_id, staff.id)
    return {"ok": True}


@router.post("/items/{item_id}/reject")
def reject(item_id: str, body: Reason, staff: Staff = Depends(auth.current), db: Session = DB) -> dict:
    _item(db, staff, item_id)
    _run(service.reject, db, item_id, staff.id, body.reason)
    return {"ok": True}


@router.post("/items/{item_id}/redo")
def redo(item_id: str, staff: Staff = Depends(auth.current), db: Session = DB) -> dict:
    _item(db, staff, item_id)
    _run(service.redo, db, item_id, staff.id)
    return {"ok": True}


@router.post("/items/{item_id}/refund")
def refund(item_id: str, body: Reason, staff: Staff = Depends(auth.admin), db: Session = DB) -> dict:
    _run(service.refund, db, item_id, staff.id, body.reason)
    return {"ok": True}


@router.get("/alerts")
def list_alerts(open_only: bool = True, staff: Staff = Depends(auth.current), db: Session = DB) -> list:
    q = select(Alert).order_by(Alert.first_seen.desc()).limit(200)
    if open_only:
        q = q.where(Alert.solved_at.is_(None))
    rows = list(db.scalars(q))
    if staff.role == "demo":
        rows = [a for a in rows if a.order_id and auth.order_is_sample(db, a.order_id)]
    return [{"id": a.id, "type": a.type, "message": a.message, "first_seen": a.first_seen.isoformat(),
             "solved": a.solved_at is not None, "order_id": a.order_id} for a in rows]


@router.post("/alerts/{alert_id}/solve")
def solve_alert(alert_id: str, staff: Staff = Depends(auth.current), db: Session = DB) -> dict:
    if staff.role == "demo":
        raise HTTPException(403, "Not allowed for the demo role.")
    a = db.get(Alert, alert_id)
    if a is None:
        raise HTTPException(404, "Not found.")
    a.solved_at = a.solved_at or clock.now()
    return {"ok": True}


@router.get("/jobs/failed")
def failed_jobs(staff: Staff = Depends(auth.admin), db: Session = DB) -> list[dict]:
    rows = db.scalars(select(Job).where(Job.status == "failed").order_by(Job.finished_at.desc()).limit(100))
    return [{"id": j.id, "kind": j.kind, "queue": j.queue, "attempts": j.attempts, "error": j.last_error[-500:],
             "finished_at": j.finished_at.isoformat() if j.finished_at else None} for j in rows]


@router.post("/jobs/{job_id}/retry")
def retry_job(job_id: int, staff: Staff = Depends(auth.admin), db: Session = DB) -> dict:
    if not retry_failed(db, job_id):
        raise HTTPException(404, "No failed job with this id.")
    return {"ok": True}


@router.get("/specs")
def specs(staff: Staff = Depends(auth.current), db: Session = DB) -> list[dict]:
    rows = db.scalars(select(Spec).where(Spec.is_current.is_(True)).order_by(Spec.category, Spec.name))
    return [{"id": s.id, "code": s.code, "version": s.version, "name": s.name, "status": s.status,
             "sellable": s.sellable, "checked_on": s.checked_on, "source_url": s.source_url,
             "price_paise": s.price_paise} for s in rows]


@router.post("/specs/{spec_id}/status")
def set_spec_status(spec_id: str, body: SpecStatus, staff: Staff = Depends(auth.admin),
                    db: Session = DB) -> dict:
    """An admin marks a spec verified after opening its official page (plan 13: 'what you must do yourself')."""
    if body.status not in ("verified", "needs_check", "unverified", "our_rule"):
        raise HTTPException(422, "Unknown status.")
    spec = db.get(Spec, spec_id)
    if spec is None:
        raise HTTPException(404, "Not found.")
    spec.status = body.status
    if body.checked_on:
        spec.checked_on = body.checked_on[:10]
    return {"ok": True, "sellable": spec.sellable}


# ---------------- V2: auto-approve switch, audits, analytics ----------------
@router.get("/auto")
def auto_settings(staff: Staff = Depends(auth.current), db: Session = DB) -> dict:
    return {"mode": auto.get_mode(db), "limit": auto.get_limit(db), "modes": list(auto.MODES),
            "audit_percent": get_settings().audit_percent}


@router.post("/auto")
def set_auto(body: AutoSettings, staff: Staff = Depends(auth.admin), db: Session = DB) -> dict:
    """The admin switch (plan 9): "off" stops auto-approve at once, for the next item that enters review."""
    try:
        auto.set_mode(db, body.mode, body.limit)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    db.add(Alert(type="auto_mode", key=f"auto_mode:{clock.now().isoformat()}", solved_at=clock.now(), sent=True,
                 message=f"{staff.email} set auto-approve to {body.mode}, limit {auto.get_limit(db):.0f}."))
    return {"mode": auto.get_mode(db), "limit": auto.get_limit(db)}


@router.get("/audits")
def audits(staff: Staff = Depends(auth.current), db: Session = DB) -> list[dict]:
    """Auto-approved items picked for the random audit that no staff member has checked yet."""
    out = []
    for item_id in auto.audit_pending_ids(db):
        item = db.get(OrderItem, item_id)
        order = db.get(Order, item.order_id)
        if staff.role == "demo" and not auth.order_is_sample(db, order.id):
            continue
        score = db.scalar(select(Decision.score).where(Decision.item_id == item.id, Decision.action == "audit"))
        out.append(_row(db, item, order) | {"score": score})
    return out


@router.post("/items/{item_id}/audit")
def audit(item_id: str, body: AuditVerdict, staff: Staff = Depends(auth.current),
          db: Session = DB) -> dict:
    item = _item(db, staff, item_id)
    if not body.ok and not body.reason.strip():
        raise HTTPException(422, "Say what is wrong with the file.")
    try:
        auto.record_audit(db, item, body.ok, staff.id, body.reason.strip())
    except ValueError as e:
        raise HTTPException(409, str(e)) from None
    return {"ok": True}


@router.get("/analytics")
def analytics_summary(days: int = 14, staff: Staff = Depends(auth.current), db: Session = DB) -> dict:
    return analytics.summary(db, days, samples_only=staff.role == "demo")


@router.get("/analytics.csv")
def analytics_csv(days: int = 1, staff: Staff = Depends(auth.current),
                  db: Session = DB) -> PlainTextResponse:
    body = analytics.items_csv(db, days, samples_only=staff.role == "demo")
    name = f"sla-report-{clock.now():%Y%m%d}-{max(1, min(days, 90))}d.csv"
    return PlainTextResponse(body, media_type="text/csv", headers={
        "Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})
