"""A small job queue on Postgres (ADR-0003).

- enqueue() uses the caller's session, so the job saves in the same transaction as the change.
- Workers pick with FOR UPDATE SKIP LOCKED, so two workers never run the same job.
- A failed job is tried again with longer waits, then goes to the failed list with an alert.
- A job that runs too long (worker died) is found by the scheduler and queued again.
Every handler must be safe to run twice.
"""
import logging
import time
import traceback
from collections.abc import Callable
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core import alerts, clock
from app.core.db import session_scope
from app.models import Job

log = logging.getLogger("jobs")
Handler = Callable[[Session, dict], None]
HANDLERS: dict[str, tuple[str, Handler]] = {}
STUCK_AFTER = timedelta(minutes=10)
# instant: one customer's file on the web or WhatsApp, so a bulk order never holds it up (plan-ui-speed ph. 3).
# media: bulk orders, staff re-runs, delivery, payments. agent: WhatsApp and the LLM.
QUEUES = ["instant", "media", "agent"]


def handler(kind: str, queue: str = "media") -> Callable[[Handler], Handler]:
    def wrap(fn: Handler) -> Handler:
        HANDLERS[kind] = (queue, fn)
        return fn
    return wrap


def enqueue(db: Session, kind: str, payload: dict | None = None, delay_s: float = 0,
            max_attempts: int = 5, queue: str | None = None) -> Job:
    """queue: override the handler's queue, e.g. "instant" for one customer's file (plan-ui-speed ph. 3)."""
    from app.jobs import tasks  # noqa: F401 - registers handlers, so the queue name is known

    job = Job(queue=queue or HANDLERS[kind][0], kind=kind, payload=payload or {}, max_attempts=max_attempts,
              run_at=clock.now() + timedelta(seconds=delay_s))
    db.add(job)
    db.flush()
    return job


def backoff(attempts: int) -> timedelta:
    return timedelta(seconds=min(5 * 2 ** attempts, 600))


def run_one(queue: str) -> bool:
    """Pick and run one due job. Returns False when nothing is due."""
    from app.jobs import tasks  # noqa: F401

    with session_scope() as db:
        job = db.scalar(select(Job).where(Job.queue == queue, Job.status == "queued", Job.run_at <= clock.now())
                        .order_by(Job.run_at, Job.id).limit(1).with_for_update(skip_locked=True))
        if job is None:
            return False
        job.status, job.locked_at, job.attempts = "running", clock.now(), job.attempts + 1
        job_id, kind, payload = job.id, job.kind, dict(job.payload)
        # How long the job waited after it was due. Handlers may read it; it is never saved.
        payload["_waited_ms"] = round(max(0.0, (job.locked_at - job.run_at).total_seconds()) * 1000, 1)
    try:
        with session_scope() as db:
            HANDLERS[kind][1](db, payload)
        with session_scope() as db:
            db.execute(update(Job).where(Job.id == job_id).values(status="done", finished_at=clock.now()))
    except Exception as e:  # noqa: BLE001 - every failure is recorded and retried
        log.warning("job %s %s failed: %s", job_id, kind, e)
        with session_scope() as db:
            job = db.get(Job, job_id)
            job.last_error = "".join(traceback.format_exception_only(e))[-2000:]
            job.locked_at = None
            if job.attempts >= job.max_attempts:
                job.status, job.finished_at = "failed", clock.now()
                alerts.raise_alert(db, "job_failed", f"job:{job_id}",
                                   f"Job {kind} #{job_id} failed {job.attempts} times: "
                                   f"{job.last_error.strip()[:300]}", order_id=payload.get("order_id"))
            else:
                job.status, job.run_at = "queued", clock.now() + backoff(job.attempts)
    return True


def drain(queue: str | None = None, limit: int = 200) -> int:
    """Run due jobs until none are left. Used by tests and the one-process dev mode."""
    done = 0
    queues = [queue] if queue else QUEUES
    while done < limit:
        ran = False
        for q in queues:
            if run_one(q):
                done += 1
                ran = True
        if not ran:
            break
    return done


def requeue_stuck(db: Session) -> int:
    cutoff = clock.now() - STUCK_AFTER
    stuck = list(db.scalars(select(Job).where(Job.status == "running", Job.locked_at < cutoff)))
    for job in stuck:
        if job.attempts >= job.max_attempts:  # a job that kills the process never reaches run_one's limit
            job.status, job.locked_at, job.finished_at = "failed", None, clock.now()
            job.last_error = (job.last_error + "\nfound stuck after the last attempt").strip()
            alerts.raise_alert(db, "job_failed", f"job:{job.id}",
                               f"Job {job.kind} #{job.id} stopped the worker {job.attempts} times.",
                               order_id=job.payload.get("order_id"))
            continue
        job.status, job.locked_at, job.run_at = "queued", None, clock.now()
        job.last_error = (job.last_error + "\nfound stuck, queued again").strip()
    return len(stuck)


def retry_failed(db: Session, job_id: int) -> bool:
    job = db.get(Job, job_id)
    if not job or job.status != "failed":
        return False
    job.status, job.attempts, job.run_at, job.finished_at = "queued", 0, clock.now(), None
    alerts.solve(db, f"job:{job_id}")
    return True


def work_forever(queue: str, idle_sleep: float = 0.5) -> None:
    log.info("worker started on queue %s", queue)
    while True:
        try:
            if not run_one(queue):
                time.sleep(idle_sleep)
        except Exception:  # noqa: BLE001 - database blip: wait and go on
            log.exception("worker loop error")
            time.sleep(5)
