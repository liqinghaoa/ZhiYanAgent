"""Small first-party username/password authentication service."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.persistence.models import AuthSession, Project, User, utc_now

SESSION_COOKIE = "zhiyan_session"
SESSION_DAYS = 14


def normalize_username(value: str) -> str:
    return value.strip().lower()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310_000)
    return f"pbkdf2_sha256$310000${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, rounds, salt_hex, digest_hex = encoded.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), int(rounds))
        return hmac.compare_digest(actual.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


def create_user(session: Session, username: str, password: str) -> User:
    normalized = normalize_username(username)
    existing = session.scalar(select(User).where(User.username == normalized))
    if existing is not None:
        raise ValueError("username_exists")
    is_first = session.scalar(select(User.id).limit(1)) is None
    user = User(username=normalized, password_hash=hash_password(password), role="admin" if is_first else "user")
    session.add(user)
    session.flush()
    if is_first:
        session.query(Project).filter(Project.owner_user_id.is_(None)).update({"owner_user_id": user.id})
    return user


def authenticate(session: Session, username: str, password: str) -> User | None:
    user = session.scalar(select(User).where(User.username == normalize_username(username), User.status == "active"))
    return user if user is not None and verify_password(password, user.password_hash) else None


def create_session(session: Session, user: User) -> str:
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    record = AuthSession(user_id=user.id, token_hash=token_hash, expires_at=utc_now() + timedelta(days=SESSION_DAYS))
    session.add(record)
    user.last_login_at = utc_now()
    session.flush()
    return token


def get_user_by_token(session: Session, token: str | None) -> User | None:
    if not token:
        return None
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    record = session.scalar(select(AuthSession).where(AuthSession.token_hash == token_hash, AuthSession.revoked_at.is_(None)))
    if record is None:
        return None
    expires_at = record.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=utc_now().tzinfo)
    if expires_at <= utc_now():
        return None
    record.last_seen_at = utc_now()
    return session.get(User, record.user_id)


def revoke_session(session: Session, token: str | None) -> None:
    if not token:
        return
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    record = session.scalar(select(AuthSession).where(AuthSession.token_hash == token_hash))
    if record is not None:
        record.revoked_at = utc_now()
