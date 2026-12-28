"""Generate and verify high-entropy integration keys without storing plaintext."""

import hashlib
import hmac
import re
import secrets

from app.models import IntegrationCredential

KEY_PATTERN = re.compile(r"svx_[A-Za-z0-9_-]{43}", re.ASCII)


def hash_integration_key(key: str) -> str:
    return hashlib.sha256(key.encode("ascii")).hexdigest()


def generate_integration_key() -> tuple[str, str, str]:
    key = "svx_" + secrets.token_urlsafe(32)
    return key, key[:16], hash_integration_key(key)


def verify_integration_key(db, key: str | None) -> IntegrationCredential | None:
    from sqlalchemy import select

    if not isinstance(key, str) or KEY_PATTERN.fullmatch(key) is None:
        return None
    digest = hash_integration_key(key)
    credential = db.scalar(
        select(IntegrationCredential).where(
            IntegrationCredential.key_hash == digest,
            IntegrationCredential.revoked_at.is_(None),
        )
    )
    if credential is None or not hmac.compare_digest(credential.key_hash, digest):
        return None
    return credential
