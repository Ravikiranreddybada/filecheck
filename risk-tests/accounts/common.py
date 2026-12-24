"""Shared helpers. Standard library only."""
import hashlib
import hmac
import json
import os
import urllib.error
import urllib.request
from pathlib import Path


def setting(name):
    """Read a value from the environment, then from .env. Stop if it is empty."""
    value = os.environ.get(name, "")
    env_file = Path(__file__).with_name(".env")
    if not value and env_file.exists():
        for line in env_file.read_text().splitlines():
            key, _, val = line.partition("=")
            if key.strip() == name:
                value = val.strip()
    if not value:
        raise SystemExit(f"{name} is empty. Fill it in .env first.")
    return value


def call(url, *, headers=None, body=None, method=None):
    """Return (status, bytes). HTTP errors are returned, not hidden."""
    data = json.dumps(body).encode() if isinstance(body, dict) else body
    extra = {"Content-Type": "application/json"} if isinstance(body, dict) else {}
    request = urllib.request.Request(url, data=data, method=method,
                                     headers={**extra, **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def signature_ok(secret, payload, received):
    expected = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), (received or "").encode())
