"""WhatsApp behind an interface: Meta Cloud API, or a fake that works offline (dev chat page and tests)."""
import uuid
from typing import Protocol

import httpx
from sqlalchemy.orm import Session

from app.core import crypto
from app.core.config import get_settings
from app.core.storage import get_storage
from app.models import DevOutbox, KeyValue


class WhatsAppClient(Protocol):
    def send_text(self, db: Session, to: str, text: str) -> str: ...
    def send_document(self, db: Session, to: str, data: bytes, filename: str, mime: str, caption: str) -> str: ...
    def download_media(self, db: Session, media_id: str) -> tuple[bytes, str]: ...


class MetaWhatsApp:
    def __init__(self, token: str, phone_number_id: str, graph_url: str):
        self.base = f"{graph_url}/{phone_number_id}"
        self.graph = graph_url
        self.auth = {"Authorization": f"Bearer {token}"}

    def send_text(self, db: Session, to: str, text: str) -> str:
        r = httpx.post(f"{self.base}/messages", headers=self.auth, timeout=20, json={
            "messaging_product": "whatsapp", "recipient_type": "individual", "to": to, "type": "text",
            "text": {"body": text[:4000], "preview_url": True}})
        r.raise_for_status()
        return r.json()["messages"][0]["id"]

    def send_document(self, db: Session, to: str, data: bytes, filename: str, mime: str, caption: str) -> str:
        up = httpx.post(f"{self.base}/media", headers=self.auth, timeout=60,
                        data={"messaging_product": "whatsapp"}, files={"file": (filename, data, mime)})
        up.raise_for_status()
        r = httpx.post(f"{self.base}/messages", headers=self.auth, timeout=20, json={
            "messaging_product": "whatsapp", "recipient_type": "individual", "to": to, "type": "document",
            "document": {"id": up.json()["id"], "filename": filename, "caption": caption[:1000]}})
        r.raise_for_status()
        return r.json()["messages"][0]["id"]

    def download_media(self, db: Session, media_id: str) -> tuple[bytes, str]:
        """Rule R6: the media URL ends after 5 minutes, so the inbound job calls this at once."""
        meta = httpx.get(f"{self.graph}/{media_id}", headers=self.auth, timeout=20)
        meta.raise_for_status()
        info = meta.json()
        r = httpx.get(info["url"], headers=self.auth, timeout=60)
        r.raise_for_status()
        return r.content, info.get("mime_type", "")


class FakeWhatsApp:
    """Writes to dev_outbox instead of sending. Media 'uploaded' by the dev chat page lives in storage."""

    def send_text(self, db: Session, to: str, text: str) -> str:
        db.add(DevOutbox(to_hash=crypto.keyed_hash(to), text=text))
        return f"wamid.fake.{uuid.uuid4().hex}"

    def send_document(self, db: Session, to: str, data: bytes, filename: str, mime: str, caption: str) -> str:
        db.add(DevOutbox(to_hash=crypto.keyed_hash(to), text=caption, file_key=get_storage().put(data),
                         file_name=filename))
        return f"wamid.fake.{uuid.uuid4().hex}"

    def download_media(self, db: Session, media_id: str) -> tuple[bytes, str]:
        kv = db.get(KeyValue, f"fakemedia:{media_id}")
        if kv is None:
            raise LookupError("media not found")
        key, mime = kv.value.split("|", 1)
        return get_storage().get(key), mime

    @staticmethod
    def put_media(db: Session, data: bytes, mime: str) -> str:
        media_id = uuid.uuid4().hex
        db.add(KeyValue(key=f"fakemedia:{media_id}", value=f"{get_storage().put(data)}|{mime}"))
        return media_id


_client: WhatsAppClient | None = None


def get_whatsapp() -> WhatsAppClient:
    global _client
    if _client is None:
        s = get_settings()
        _client = (MetaWhatsApp(s.whatsapp_token, s.whatsapp_phone_number_id, s.whatsapp_graph_url)
                   if s.whatsapp_provider == "meta" else FakeWhatsApp())
    return _client


def set_whatsapp(c: WhatsAppClient | None) -> None:
    global _client
    _client = c
