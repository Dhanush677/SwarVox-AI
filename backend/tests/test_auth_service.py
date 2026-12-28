import base64
import hashlib
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.orm import Session as OrmSession

from app.models import Business, Session, User
from app.services.auth import (
    create_session,
    hash_password,
    revoke_session,
    validate_session,
    verify_password,
)


def _new_user(db: OrmSession) -> User:
    business = Business(name="Authentication test business")
    db.add(business)
    db.flush()
    user = User(
        business_id=business.id,
        email="auth-owner@example.test",
        full_name="Authentication Test Owner",
    )
    db.add(user)
    db.flush()
    return user


def test_password_hashing_and_verification():
    password = "correct horse battery staple"
    password_hash = hash_password(password)

    assert password_hash != password
    assert password_hash.startswith("$argon2id$")
    assert verify_password(password, password_hash) is True
    assert verify_password("incorrect password", password_hash) is False


@pytest.mark.parametrize(
    "stored_hash",
    [
        None,
        "not-a-password-hash",
        "$argon2i$v=19$m=65536,t=3,p=4$YWJj$ZGVm",
        "$argon2id$v=19$m=999999999,t=3,p=4$YWJj$ZGVm",
    ],
)
def test_malformed_or_unsupported_password_hashes_return_false(stored_hash):
    assert verify_password("some password", stored_hash) is False


def test_password_length_is_bounded():
    with pytest.raises(ValueError):
        hash_password("x" * 1025)
    assert verify_password("x" * 1025, "$argon2id$invalid") is False


def test_session_token_is_unique_and_database_stores_only_its_hash(db_session):
    user = _new_user(db_session)
    first_token = create_session(db_session, user)
    second_token = create_session(db_session, user)
    db_session.commit()

    assert first_token != second_token
    assert len(base64.urlsafe_b64decode(first_token + "=")) == 32
    stored = db_session.query(Session).all()
    assert len(stored) == 2
    assert {row.token_hash for row in stored} == {
        hashlib.sha256(first_token.encode("ascii")).hexdigest(),
        hashlib.sha256(second_token.encode("ascii")).hexdigest(),
    }


def test_valid_session_returns_its_active_user(db_session):
    user = _new_user(db_session)
    token = create_session(db_session, user)
    db_session.commit()

    found = validate_session(db_session, token)

    assert found is not None
    assert found.id == user.id


@pytest.mark.parametrize("token", [None, "", "bad-token", "x" * 43])
def test_missing_malformed_and_unknown_tokens_are_rejected(db_session, token):
    assert validate_session(db_session, token) is None


def test_expired_session_is_rejected(db_session):
    user = _new_user(db_session)
    token = create_session(db_session, user)
    auth_session = db_session.query(Session).one()
    auth_session.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db_session.commit()

    assert validate_session(db_session, token) is None


def test_inactive_and_soft_deleted_users_are_rejected(db_session):
    inactive_user = _new_user(db_session)
    inactive_token = create_session(db_session, inactive_user)
    inactive_user.is_active = False

    deleted_user = User(
        business_id=inactive_user.business_id,
        email="deleted-owner@example.test",
        full_name="Deleted Test Owner",
    )
    db_session.add(deleted_user)
    db_session.flush()
    deleted_token = create_session(db_session, deleted_user)
    deleted_user.deleted_at = datetime.now(timezone.utc)
    db_session.commit()

    assert validate_session(db_session, inactive_token) is None
    assert validate_session(db_session, deleted_token) is None


def test_revocation_is_idempotent_and_prevents_validation(db_session):
    user = _new_user(db_session)
    token = create_session(db_session, user)
    db_session.commit()

    assert revoke_session(db_session, token) is True
    db_session.commit()
    first_revoked_at = db_session.query(Session).one().revoked_at

    assert revoke_session(db_session, token) is True
    db_session.commit()
    assert db_session.query(Session).one().revoked_at == first_revoked_at
    assert validate_session(db_session, token) is None


def test_session_creation_rejects_nonexistent_inactive_or_deleted_users(db_session):
    transient_user = User(
        business_id=None,
        email="transient@example.test",
        full_name="Transient User",
    )
    with pytest.raises(ValueError):
        create_session(db_session, transient_user)

    user = _new_user(db_session)
    user.is_active = False
    with pytest.raises(ValueError):
        create_session(db_session, user)

    user.is_active = True
    user.deleted_at = datetime.now(timezone.utc)
    with pytest.raises(ValueError):
        create_session(db_session, user)
