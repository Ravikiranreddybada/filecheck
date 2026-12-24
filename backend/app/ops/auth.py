"""Ops login (plan 10): Argon2 hashes, a signed HttpOnly session cookie, a CSRF check, a login limit, roles.

Roles: operator (review), admin (also refund, specs, failed jobs), demo (review sample orders only).
The demo rule is checked on the server on every request that touches an order, not only in the screen.
"""
from dataclasses import dataclass
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from cryptography.fernet import InvalidToken
from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import crypto, ratelimit
from app.core.config import get_settings
from app.core.db import DB
from app.models import File, OpsUser, OrderItem

SESSION = "fc_ops"
CSRF = "fc_csrf"
TTL = timedelta(hours=12)
_hasher = PasswordHasher()
MAX_FAILS, WINDOW = 5, 15 * 60  # failed logins per IP and email, counted in Postgres (app/core/ratelimit.py)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def create_user(db: Session, email: str, password: str, role: str) -> OpsUser:
    if role not in ("operator", "admin", "demo"):
        raise ValueError("role must be operator, admin or demo")
    if len(password) < 10:
        raise ValueError("use at least 10 characters")
    user = db.scalar(select(OpsUser).where(OpsUser.email == email.lower()))
    if user is None:
        user = OpsUser(email=email.lower(), password_hash=hash_password(password), role=role)
        db.add(user)
    else:
        user.password_hash, user.role = hash_password(password), role
    db.flush()
    return user


def _limited(key: str) -> bool:
    return ratelimit.count(key, WINDOW) >= MAX_FAILS


def login(db: Session, response: Response, email: str, password: str, ip: str) -> OpsUser:
    key = f"login|{ip}|{email.lower()}"
    if _limited(key):
        raise HTTPException(429, "Too many tries. Wait 15 minutes.")
    user = db.scalar(select(OpsUser).where(OpsUser.email == email.lower()))
    try:
        if user is None:
            raise VerifyMismatchError
        _hasher.verify(user.password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        ratelimit.hit(key, MAX_FAILS, WINDOW)
        raise HTTPException(401, "Wrong email or password.") from None
    ratelimit.clear(key)
    csrf = crypto.new_token(16)
    token = crypto.sign({"uid": user.id, "role": user.role, "csrf": csrf}, get_settings().secret_key, TTL)
    secure = get_settings().cookie_secure
    age = int(TTL.total_seconds())
    response.set_cookie(SESSION, token, httponly=True, secure=secure, samesite="strict", max_age=age, path="/api")
    response.set_cookie(CSRF, csrf, httponly=False, secure=secure, samesite="strict", max_age=age, path="/")
    return user


def logout(response: Response) -> None:
    response.delete_cookie(SESSION, path="/api")
    response.delete_cookie(CSRF, path="/")


@dataclass
class Staff:
    id: str
    email: str
    role: str


def current(request: Request, db: Session = DB) -> Staff:
    raw = request.cookies.get(SESSION, "")
    try:
        body = crypto.unsign(raw, get_settings().secret_key)
    except (InvalidToken, ValueError):
        raise HTTPException(401, "Please log in.") from None
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        sent = request.headers.get("x-csrf-token", "")
        if not sent or not crypto.same(sent, body.get("csrf", "")) or not crypto.same(
                sent, request.cookies.get(CSRF, "")):
            raise HTTPException(403, "CSRF check failed. Reload the page.")
    user = db.get(OpsUser, body.get("uid", ""))
    if user is None:
        raise HTTPException(401, "Please log in.")
    return Staff(user.id, user.email, user.role)


def admin(staff: Staff = Depends(current)) -> Staff:
    if staff.role != "admin":
        raise HTTPException(403, "Admins only.")
    return staff


def order_is_sample(db: Session, order_id: str) -> bool:
    """True when the order has files and every one came from our sample gallery."""
    total, samples = db.execute(
        select(func.count(File.id), func.count(File.id).filter(File.is_sample.is_(True)))
        .join(OrderItem, OrderItem.id == File.item_id).where(OrderItem.order_id == order_id)).one()
    return total > 0 and total == samples


def may_see(db: Session, staff: Staff, order_id: str) -> None:
    if staff.role == "demo" and not order_is_sample(db, order_id):
        raise HTTPException(404, "Not found.")
