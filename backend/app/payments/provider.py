"""Payments behind an interface (ADR-0002): Razorpay in TEST mode, or a fake that works offline.

The fake is shaped like Razorpay on purpose: the /pay page's "Pay" button makes a signed,
Razorpay-shaped webhook and sends it through the same handler, so the real path is the tested path.
"""
import uuid
from dataclasses import dataclass
from typing import Protocol

import httpx
from sqlalchemy.orm import Session

from app.core import crypto
from app.core.config import get_settings
from app.models import KeyValue


@dataclass
class RemotePayment:
    id: str
    status: str  # created, authorized, captured, failed, refunded
    amount_paise: int
    currency: str


class PaymentProvider(Protocol):
    name: str

    def create_order(self, db: Session, amount_paise: int, receipt: str) -> str: ...
    def verify_webhook(self, body: bytes, signature: str) -> bool: ...
    def payments_for(self, db: Session, provider_order_id: str) -> list[RemotePayment]: ...
    def refund(self, payment_id: str, amount_paise: int) -> str: ...
    def checkout(self, provider_order_id: str, amount_paise: int) -> dict: ...


class RazorpayProvider:
    name = "razorpay"
    api = "https://api.razorpay.com/v1"

    def __init__(self, key_id: str, key_secret: str, webhook_secret: str):
        self.key_id, self.auth, self.webhook_secret = key_id, (key_id, key_secret), webhook_secret

    def create_order(self, db: Session, amount_paise: int, receipt: str) -> str:
        r = httpx.post(f"{self.api}/orders", auth=self.auth, timeout=20,
                       json={"amount": amount_paise, "currency": "INR", "receipt": receipt[:40]})
        r.raise_for_status()
        return r.json()["id"]

    def verify_webhook(self, body: bytes, signature: str) -> bool:
        """HMAC-SHA256 of the raw body with the webhook secret (not the API secret)."""
        return bool(signature) and crypto.same(crypto.hmac_sha256_hex(self.webhook_secret, body), signature)

    def payments_for(self, db: Session, provider_order_id: str) -> list[RemotePayment]:
        r = httpx.get(f"{self.api}/orders/{provider_order_id}/payments", auth=self.auth, timeout=20)
        r.raise_for_status()
        return [RemotePayment(p["id"], p["status"], p["amount"], p["currency"]) for p in r.json().get("items", [])]

    def refund(self, payment_id: str, amount_paise: int) -> str:
        r = httpx.post(f"{self.api}/payments/{payment_id}/refund", auth=self.auth, timeout=20,
                       json={"amount": amount_paise})
        r.raise_for_status()
        return r.json()["id"]

    def checkout(self, provider_order_id: str, amount_paise: int) -> dict:
        return {"provider": "razorpay", "key_id": self.key_id, "order_id": provider_order_id,
                "amount": amount_paise, "currency": "INR", "name": "FileCheck (test mode)"}


class FakeProvider:
    """No network. State lives in settings_kv so the reconcile job can 'fetch' it like Razorpay."""
    name = "fake"

    def __init__(self, webhook_secret: str):
        self.webhook_secret = webhook_secret
        self.refunds: list[tuple[str, int]] = []

    def create_order(self, db: Session, amount_paise: int, receipt: str) -> str:
        return f"order_fake_{uuid.uuid4().hex[:14]}"

    def verify_webhook(self, body: bytes, signature: str) -> bool:
        return bool(signature) and crypto.same(crypto.hmac_sha256_hex(self.webhook_secret, body), signature)

    def payments_for(self, db: Session, provider_order_id: str) -> list[RemotePayment]:
        kv = db.get(KeyValue, f"fakepay:{provider_order_id}")
        if kv is None:
            return []
        pid, status, amount = kv.value.split("|")
        return [RemotePayment(pid, status, int(amount), "INR")]

    def record(self, db: Session, provider_order_id: str, payment_id: str, status: str, amount: int) -> None:
        """What 'Razorpay' now knows about this order (used by the reconcile job)."""
        key = f"fakepay:{provider_order_id}"
        kv = db.get(KeyValue, key)
        value = f"{payment_id}|{status}|{amount}"
        if kv:
            kv.value = value
        else:
            db.add(KeyValue(key=key, value=value))

    def refund(self, payment_id: str, amount_paise: int) -> str:
        self.refunds.append((payment_id, amount_paise))
        return f"rfnd_fake_{uuid.uuid4().hex[:14]}"

    def checkout(self, provider_order_id: str, amount_paise: int) -> dict:
        return {"provider": "fake", "order_id": provider_order_id, "amount": amount_paise, "currency": "INR",
                "name": "FileCheck (fake payments)"}


_provider: PaymentProvider | None = None


def get_payments() -> PaymentProvider:
    global _provider
    if _provider is None:
        s = get_settings()
        if s.payment_provider == "razorpay":
            if not s.razorpay_key_id.startswith("rzp_test_"):
                raise RuntimeError("Only Razorpay TEST keys are allowed (rzp_test_...).")
            _provider = RazorpayProvider(s.razorpay_key_id, s.razorpay_key_secret, s.razorpay_webhook_secret)
        else:
            _provider = FakeProvider(s.razorpay_webhook_secret)
    return _provider


def set_payments(p: PaymentProvider | None) -> None:
    global _provider
    _provider = p
