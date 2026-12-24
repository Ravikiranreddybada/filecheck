"""Encryption for personal fields, keyed hashes, random tokens, and signed short-lived tokens."""
import base64
import hashlib
import hmac
import json
import secrets
from datetime import timedelta

from cryptography.fernet import Fernet, InvalidToken

from app.core import clock
from app.core.config import get_settings


def _fernet() -> Fernet:
    return Fernet(get_settings().pii_key.encode())


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    return _fernet().decrypt(value.encode()).decode()


def encrypt_json(value: object) -> str:
    return encrypt(json.dumps(value))


def decrypt_json(value: str) -> object:
    return json.loads(decrypt(value))


def keyed_hash(value: str) -> str:
    """For lookups (phone, tokens) without storing the value."""
    return hmac.new(get_settings().secret_key.encode(), value.encode(), hashlib.sha256).hexdigest()


def new_token(nbytes: int = 24) -> str:
    return secrets.token_urlsafe(nbytes)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def hmac_sha256_hex(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def sign(payload: dict, secret: str, ttl: timedelta) -> str:
    """A small signed token: base64(json).signature. Used for the agent's customer token."""
    body = dict(payload, exp=int((clock.now() + ttl).timestamp()))
    raw = base64.urlsafe_b64encode(json.dumps(body, separators=(",", ":")).encode()).decode()
    return f"{raw}.{hmac_sha256_hex(secret, raw.encode())}"


def unsign(token: str, secret: str) -> dict:
    try:
        raw, sig = token.rsplit(".", 1)
    except ValueError as e:
        raise InvalidToken("bad token") from e
    if not same(sig, hmac_sha256_hex(secret, raw.encode())):
        raise InvalidToken("bad signature")
    body = json.loads(base64.urlsafe_b64decode(raw))
    if body.get("exp", 0) < clock.now().timestamp():
        raise InvalidToken("expired")
    return body
