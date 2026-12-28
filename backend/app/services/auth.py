"""Password hashing and server-side session lifecycle helpers."""

import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from argon2.low_level import Type
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.models import Session, User


DEFAULT_SESSION_LIFETIME = timedelta(hours=12)
MAX_PASSWORD_CHARACTERS = 1024
MAX_PASSWORD_BYTES = 4096
MAX_STORED_HASH_CHARACTERS = 512
_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{43}$")
_CSRF_TOKEN_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_ARGON2ID_HASH_PATTERN = re.compile(
    r"^\$argon2id\$v=(\d+)\$m=(\d+),t=(\d+),p=(\d+)\$"
    r"[A-Za-z0-9+/]+\$[A-Za-z0-9+/]+$"
)
_password_hasher = PasswordHasher(type=Type.ID)


def _password_is_within_limits(password: object) -> bool:
    if not isinstance(password, str) or not password:
        return False
    if len(password) > MAX_PASSWORD_CHARACTERS:
        return False
    try:
        return len(password.encode("utf-8")) <= MAX_PASSWORD_BYTES
    except UnicodeEncodeError:
        return False


def hash_password(password: str) -> str:
    """Return an Argon2id hash for a non-empty, bounded password."""
    if not _password_is_within_limits(password):
        raise ValueError("Password is empty, invalid, or exceeds the supported length")
    return _password_hasher.hash(password)


def verify_password(password: str, stored_hash: str | None) -> bool:
    """Verify an Argon2id hash, returning False for invalid or unsupported input."""
    if not _password_is_within_limits(password) or not isinstance(stored_hash, str):
        return False
    if len(stored_hash) > MAX_STORED_HASH_CHARACTERS:
        return False
    match = _ARGON2ID_HASH_PATTERN.fullmatch(stored_hash)
    if match is None:
        return False
    version, memory_cost, time_cost, parallelism = map(int, match.groups())
    # Bound work encoded in a stored hash. This accepts the configured defaults
    # while preventing corrupted hashes from requesting excessive resources.
    if (
        version != 19
        or not 8 <= memory_cost <= 65536
        or not 1 <= time_cost <= 4
        or not 1 <= parallelism <= 4
    ):
        return False
    try:
        return bool(_password_hasher.verify(stored_hash, password))
    except (VerificationError, InvalidHashError, ValueError, TypeError, OverflowError):
        return False


def _valid_raw_token(token: object) -> bool:
    return isinstance(token, str) and _TOKEN_PATTERN.fullmatch(token) is not None


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def create_csrf_token(session_token: str, signing_secret: str) -> str:
    """Create a deterministic CSRF token bound to a raw session token."""
    if not _valid_raw_token(session_token):
        raise ValueError("Invalid session token")
    if not isinstance(signing_secret, str) or len(signing_secret.encode("utf-8")) < 32:
        raise ValueError("CSRF signing secret must be at least 32 bytes")
    message = b"swarvox-csrf-v1:" + session_token.encode("ascii")
    return hmac.new(signing_secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def verify_csrf_token(
    session_token: str | None,
    submitted_token: str | None,
    signing_secret: str,
) -> bool:
    """Constant-time validation of a well-formed token bound to the session."""
    if (
        not _valid_raw_token(session_token)
        or not isinstance(submitted_token, str)
        or _CSRF_TOKEN_PATTERN.fullmatch(submitted_token) is None
    ):
        return False
    try:
        expected = create_csrf_token(session_token, signing_secret)
    except (TypeError, ValueError, UnicodeEncodeError):
        return False
    return hmac.compare_digest(expected, submitted_token)


def _utc(value: datetime) -> datetime:
    """Normalize database datetimes, including SQLite's naive values, to UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def create_session(
    db: DbSession,
    user: User,
    *,
    expires_in: timedelta = DEFAULT_SESSION_LIFETIME,
) -> str:
    """Stage a session for an existing active user and return its raw token.

    The caller owns the surrounding transaction and must commit or roll it back.
    Only the SHA-256 token hash is written to the session row.
    """
    if not isinstance(expires_in, timedelta) or expires_in <= timedelta(0):
        raise ValueError("Session lifetime must be a positive timedelta")
    if user.id is None:
        raise ValueError("Session user must already exist")
    existing_user = db.get(User, user.id)
    if (
        existing_user is None
        or not existing_user.is_active
        or existing_user.deleted_at is not None
    ):
        raise ValueError("Session user must exist and be active")

    token = secrets.token_urlsafe(32)
    db.add(
        Session(
            user_id=existing_user.id,
            token_hash=_token_hash(token),
            expires_at=datetime.now(timezone.utc) + expires_in,
        )
    )
    db.flush()
    return token


def validate_session(db: DbSession, token: str | None) -> User | None:
    """Return the active, non-deleted user for a valid session token."""
    if not _valid_raw_token(token):
        return None

    auth_session = db.scalar(
        select(Session).where(Session.token_hash == _token_hash(token))
    )
    if (
        auth_session is None
        or auth_session.revoked_at is not None
        or _utc(auth_session.expires_at) <= datetime.now(timezone.utc)
    ):
        return None

    user = db.get(User, auth_session.user_id)
    if user is None or not user.is_active or user.deleted_at is not None:
        return None
    return user


def revoke_session(db: DbSession, token: str | None) -> bool:
    """Revoke a matching token; repeated revocation is safe and returns True."""
    if not _valid_raw_token(token):
        return False

    auth_session = db.scalar(
        select(Session).where(Session.token_hash == _token_hash(token))
    )
    if auth_session is None:
        return False
    if auth_session.revoked_at is None:
        auth_session.revoked_at = datetime.now(timezone.utc)
        db.flush()
    return True
