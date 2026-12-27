"""All settings come from environment variables (or a .env file). No secret lives in code."""
from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    env: str = "dev"  # dev, test, prod
    public_url: str = "http://localhost:5173"
    database_url: str = "postgresql+psycopg://filecheck:filecheck@127.0.0.1:55432/filecheck"
    storage_dir: Path = BACKEND_DIR / "var" / "files"
    # Where files live: "local" (the folder above, default) or "s3" (any S3-type store: MinIO, Oracle
    # Object Storage, AWS). Files are never public: the API reads them and serves them itself.
    storage_backend: str = "local"
    s3_endpoint: str = ""  # e.g. http://minio:9000; empty means AWS
    s3_bucket: str = "filecheck"
    s3_region: str = "us-east-1"
    s3_access_key: str = ""
    s3_secret_key: str = ""
    face_model_path: Path = BACKEND_DIR / "models" / "face.tflite"

    # Secrets. The dev defaults are public and are refused when env is prod.
    secret_key: str = "dev-only-secret-key-change-me-0000000000"
    pii_key: str = "ZGV2LW9ubHktcGlpLWtleS1jaGFuZ2UtbWUtMDAwMDA="  # Fernet key, base64 of 32 bytes
    agent_token_secret: str = "dev-only-agent-token-secret-000000000"

    # Providers: "fake" works offline. The real one is used when set here with its keys.
    payment_provider: str = "fake"  # fake | razorpay
    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""
    razorpay_webhook_secret: str = "dev-only-webhook-secret"

    whatsapp_provider: str = "fake"  # fake | meta
    whatsapp_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_app_secret: str = "dev-only-app-secret"
    whatsapp_verify_token: str = "dev-only-verify-token"
    whatsapp_token_expires_on: str = ""  # YYYY-MM-DD, for the 7-day warning (rule R7)
    whatsapp_graph_url: str = "https://graph.facebook.com/v27.0"

    llm_provider: str = "scripted"  # scripted | gemini
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    mcp_url: str = ""  # empty: the agent runs the MCP server in-process

    alert_provider: str = "log"  # log | telegram
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    # Limits and timings (demo values, plan section 8.2)
    max_upload_bytes: int = 15 * 1024 * 1024
    # Uploads one API process stores and checks at the same time. The rest wait their turn, so 50 phones
    # at once don't put 50 files of 15 MB in memory (risk-tests/load_upload.py: 621 MB peak without it).
    upload_concurrency: int = 8
    max_pixels: int = 50_000_000
    # A small server: shrink a bigger image to this many px on the long side while decoding it, as the browser
    # does before upload (frontend/src/shared/shrink.ts). 0 = keep the full size. Never for check-only specs.
    decode_max_side: int = 0
    check_sla_seconds: int = 30
    review_sla_seconds: int = 30 * 60
    sla_warn_fraction: float = 0.7
    order_expiry_hours: int = 24
    payment_reminder_minutes: int = 30
    file_keep_days: int = 7
    staff_offline_minutes: int = 30
    agent_messages_per_hour: int = 20
    agent_max_tool_calls: int = 6
    disk_warn_fraction: float = 0.8
    disk_block_fraction: float = 0.9
    sse_max_seconds: int = 300  # one live-updates stream; the browser reconnects after it (plan-ui-speed)
    cookie_secure: bool = False
    # Auto-approve (V2, app/orders/auto.py). The admin switch in the ops Settings page overrides these at once.
    auto_approve_mode: str = "shadow"  # off | shadow | on. Start in shadow: record, staff still decide.
    auto_approve_threshold: float = 57.0  # chosen with `python -m app.cli calibrate` (docs/auto-approve.md)
    audit_percent: int = 10  # share of auto-approved items that staff also check later
    orders_per_minute: int = 20  # new orders from one IP; CI raises it, the e2e suite comes from one
    ocr_threads: int = 0  # 0: one per core (rule from the risk tests)
    ocr_det_side: int = 0  # 0: engine default. 736 for low memory (render.yaml)

    @field_validator("database_url")
    @classmethod
    def _psycopg_driver(cls, v: str) -> str:
        # Hosts such as Render hand out postgres:// or postgresql:// URLs; SQLAlchemy needs the psycopg driver named.
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                return "postgresql+psycopg://" + v[len(prefix):]
        return v

    def check_safe(self) -> None:
        """Refuse to start in prod with a dev default secret, or with live payment keys."""
        if self.env != "prod":
            return
        names = ("secret_key", "pii_key", "agent_token_secret", "razorpay_webhook_secret",
                 "whatsapp_app_secret", "whatsapp_verify_token")
        # A blank line in .env ("SECRET_KEY=") gives "", which is not the default: refuse short values too.
        bad = [n for n in names if getattr(self, n) == Settings.model_fields[n].default or len(getattr(self, n)) < 16]
        if bad:
            raise RuntimeError(f"Set these secrets before running in prod: {', '.join(bad)}")
        if self.payment_provider == "razorpay" and not self.razorpay_key_id.startswith("rzp_test_"):
            raise RuntimeError("Only Razorpay TEST keys are allowed (rzp_test_...). This is a demo.")


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.check_safe()
    return s
