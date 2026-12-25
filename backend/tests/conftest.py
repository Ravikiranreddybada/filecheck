"""Test setup: a real Postgres (plan 11: integration tests use real Postgres), a temp file store, a fake clock.

Set TEST_DATABASE_URL to point somewhere else. The database is emptied before every test.
"""
import os
import tempfile
from pathlib import Path

os.environ["ENV"] = "test"
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://filecheck:filecheck@127.0.0.1:55432/filecheck_test")
os.environ["STORAGE_DIR"] = tempfile.mkdtemp(prefix="fc-test-")
for name in ("PAYMENT_PROVIDER", "WHATSAPP_PROVIDER", "LLM_PROVIDER", "ALERT_PROVIDER", "MCP_URL"):
    os.environ.pop(name, None)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core import alerts, clock  # noqa: E402
from app.core.db import get_engine, session_scope  # noqa: E402
from app.core.storage import LocalStorage, set_storage  # noqa: E402
from app.jobs.queue import drain  # noqa: E402

SAMPLES = Path(__file__).resolve().parents[1] / "app" / "samples" / "files"


class Recorder:
    """Stands in for Telegram: keeps what would have been sent."""

    def __init__(self):
        self.sent: list[str] = []

    def send(self, text: str) -> None:
        self.sent.append(text)


@pytest.fixture(scope="session", autouse=True)
def _schema():
    from app.cli import migrate

    migrate()
    yield


@pytest.fixture(autouse=True)
def _clean(tmp_path):
    with get_engine().begin() as c:
        names = [r[0] for r in c.execute(text(
            "select tablename from pg_tables where schemaname='public' and tablename <> 'alembic_version'"))]
        c.execute(text("truncate " + ", ".join(names) + " restart identity cascade"))
    from app.specs.catalog import seed

    with session_scope() as db:
        seed(db)
    set_storage(LocalStorage(tmp_path / "files"))
    clock.freeze(None)
    rec = Recorder()
    alerts.set_notifier(rec)
    yield rec
    clock.freeze(None)
    set_storage(None)
    alerts.set_notifier(None)


@pytest.fixture
def alerts_sent(_clean) -> Recorder:
    return _clean


@pytest.fixture
def client() -> TestClient:
    from app.main import app

    return TestClient(app)


@pytest.fixture
def db():
    with session_scope() as s:
        yield s


# ---------- helpers ----------
class WebOrder:
    def __init__(self, client: TestClient, spec: str = "in_passport_photo", options: dict | None = None):
        self.c = client
        r = client.post("/api/orders", json={"spec_code": spec, "consent": True, "options": options or {}})
        assert r.status_code == 201, r.text
        body = r.json()
        self.id, self.code, self.token = body["id"], body["code"], body["token"]

    @property
    def h(self) -> dict:
        return {"X-Order-Token": self.token}

    def get(self) -> dict:
        r = self.c.get(f"/api/orders/{self.id}", headers=self.h)
        assert r.status_code == 200, r.text
        return r.json()

    def item(self, n: int = 0) -> dict:
        return self.get()["items"][n]

    def add(self, spec: str, options: dict | None = None) -> str:
        r = self.c.post(f"/api/orders/{self.id}/items", headers=self.h,
                        json={"spec_code": spec, "options": options or {}})
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def sample(self, code: str, n: int = 0, run: bool = True) -> dict:
        item_id = self.get()["items"][n]["id"]
        r = self.c.post(f"/api/orders/{self.id}/items/{item_id}/sample/{code}", headers=self.h)
        assert r.status_code == 200, r.text
        if run:
            drain()
        return self.item(n)

    def upload(self, data: bytes, name: str = "f.jpg", n: int = 0):
        item_id = self.get()["items"][n]["id"]
        return self.c.post(f"/api/orders/{self.id}/items/{item_id}/file", headers=self.h,
                           files={"file": (name, data, "application/octet-stream")})

    def confirm(self, values: dict, n: int = 0):
        item_id = self.get()["items"][n]["id"]
        return self.c.put(f"/api/orders/{self.id}/items/{item_id}/fields", headers=self.h, json={"values": values})

    def pay(self, result: str = "pay") -> None:
        r = self.c.post(f"/api/orders/{self.id}/pay", headers=self.h)
        assert r.status_code == 200, r.text
        r = self.c.post(f"/api/orders/{self.id}/pay/fake", headers=self.h, json={"result": result})
        assert r.status_code == 200, r.text
        drain()


class Ops:
    """A logged-in ops user with the CSRF header set."""

    def __init__(self, client: TestClient, role: str = "admin", email: str | None = None):
        from app.ops.auth import create_user

        email = email or f"{role}@example.com"
        with session_scope() as db:
            create_user(db, email, "a-long-password-1", role)
        self.c = TestClient(client.app)
        r = self.c.post("/api/ops/login", json={"email": email, "password": "a-long-password-1"})
        assert r.status_code == 200, r.text
        self.csrf = self.c.cookies.get("fc_csrf")

    def get(self, path: str, **kw):
        return self.c.get(f"/api/ops{path}", **kw)

    def post(self, path: str, json: dict | None = None):
        return self.c.post(f"/api/ops{path}", json=json or {}, headers={"X-CSRF-Token": self.csrf})


@pytest.fixture
def web(client):
    return lambda spec="in_passport_photo", options=None: WebOrder(client, spec, options)


@pytest.fixture
def ops(client):
    return lambda role="admin", email=None: Ops(client, role, email)


GALLERY_FIELDS = {"name": "ASHA SPECIMEN", "dob": "14/08/1996", "number": "ABCPS4821K"}
