"""Command line: python -m app.cli <command>

  migrate                       create or update the tables (Alembic)
  seed                          add the seed specs, and ops users named in SEED_DEMO_PASSWORD / SEED_ADMIN_*
  create-user EMAIL ROLE        make an ops user (password from FILECHECK_PASSWORD or a prompt)
  worker QUEUE                  run jobs from one queue: instant, media or agent
  scheduler                     run the time-based triggers
  backup-mark                   record that a backup just finished (called by infra/backup.sh)
  calibrate [--apply]           choose the auto-approve limit on the labelled set; --apply saves it
  report                        send the daily SLA report now and write its CSV to stdout
  bench [--quick]               time the file check on large phone-size photos (docs/plan-ui-speed.md)
  dev                           one process: API + all three workers + scheduler (laptop only)
  serve-all                     migrate + seed, then the same one process for a small host (Render free): 0.0.0.0:$PORT
"""
import getpass
import os
import sys
import threading

from app.core import clock, logs
from app.core.db import session_scope


def migrate() -> None:
    from alembic import command
    from alembic.config import Config

    from app.core.config import BACKEND_DIR

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    command.upgrade(cfg, "head")


def seed() -> None:
    from app.ops.auth import create_user as make
    from app.specs.catalog import seed as seed_specs

    with session_scope() as db:
        print(f"added {seed_specs(db)} spec(s)")
        # Ops users from the environment, for hosts with no shell (render.yaml). Safe to repeat: it updates them.
        users = [("demo@example.com", os.environ.get("SEED_DEMO_PASSWORD", ""), "demo"),
                 (os.environ.get("SEED_ADMIN_EMAIL", ""), os.environ.get("SEED_ADMIN_PASSWORD", ""), "admin")]
        for email, password, role in users:
            if email and password:
                print(f"user {make(db, email, password, role).email} ({role}) ready")


def create_user(email: str, role: str) -> None:
    from app.ops.auth import create_user as make

    password = os.environ.get("FILECHECK_PASSWORD") or getpass.getpass("Password: ")
    with session_scope() as db:
        user = make(db, email, password, role)
        print(f"user {user.email} ({user.role}) ready")


def backup_mark() -> None:
    from app.models import KeyValue

    with session_scope() as db:
        kv = db.get(KeyValue, "backup:last")
        if kv:
            kv.value = clock.now().isoformat()
        else:
            db.add(KeyValue(key="backup:last", value=clock.now().isoformat()))


def calibrate(apply: bool) -> None:
    from app.orders import auto
    from app.orders import calibrate as cal

    result = cal.run()
    print(cal.text(result))
    if apply:
        with session_scope() as db:
            auto.set_mode(db, auto.get_mode(db), result.limit)
        print(f"saved: the auto-approve limit is now {result.limit:.0f}")


def report() -> None:
    from app.jobs.scheduler import report as send_report
    from app.ops import analytics

    with session_scope() as db:
        print(send_report(db), file=sys.stderr)
        sys.stdout.write(analytics.items_csv(db, days=1))


def _start_background() -> None:
    from app.jobs.queue import work_forever
    from app.jobs.scheduler import run_forever

    for target, args in ((work_forever, ("instant",)), (work_forever, ("media",)), (work_forever, ("agent",)),
                         (run_forever, ())):
        threading.Thread(target=target, args=args, daemon=True).start()


def dev() -> None:
    import uvicorn

    _start_background()
    uvicorn.run("app.main:app", host="127.0.0.1", port=int(os.environ.get("PORT", "8100")))


def serve_all() -> None:
    """Migrate and seed, then API, workers and scheduler in one process, for a host with one small instance
    (render.yaml). Safe on every start: both steps are idempotent."""
    import uvicorn

    migrate()
    seed()
    _start_background()
    uvicorn.run("app.main:app", host="0.0.0.0", port=int(os.environ.get("PORT", "8000")),  # noqa: S104
                proxy_headers=True, forwarded_allow_ips="*")


def main(argv: list[str]) -> None:
    logs.setup()
    if not argv:
        print(__doc__)
        return
    cmd, rest = argv[0], argv[1:]
    if cmd == "migrate":
        migrate()
    elif cmd == "seed":
        seed()
    elif cmd == "create-user" and len(rest) == 2:
        create_user(*rest)
    elif cmd == "worker" and len(rest) == 1:
        from app.jobs.queue import work_forever

        work_forever(rest[0])
    elif cmd == "scheduler":
        from app.jobs.scheduler import run_forever

        run_forever()
    elif cmd == "backup-mark":
        backup_mark()
    elif cmd == "calibrate" and rest in ([], ["--apply"]):
        calibrate(rest == ["--apply"])
    elif cmd == "report":
        report()
    elif cmd == "bench" and rest in ([], ["--quick"]):
        from app.media import bench

        print(bench.report(bench.run(quick=rest == ["--quick"])))
    elif cmd == "dev":
        dev()
    elif cmd == "serve-all":
        serve_all()
    else:
        print(__doc__)
        sys.exit(2)


if __name__ == "__main__":
    main(sys.argv[1:])
