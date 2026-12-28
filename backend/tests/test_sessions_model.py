from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.models import Business, Session, User


def _new_user(db) -> User:
    business = Business(name="Session test business")
    db.add(business)
    db.flush()
    user = User(
        business_id=business.id,
        email="owner@example.test",
        full_name="Test Owner",
    )
    db.add(user)
    db.flush()
    return user


def test_session_is_associated_with_user_and_has_timestamp_defaults(db_session):
    user = _new_user(db_session)
    auth_session = Session(
        user_id=user.id,
        token_hash="a" * 64,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
    )
    db_session.add(auth_session)
    db_session.commit()
    db_session.refresh(auth_session)

    assert auth_session.id is not None
    assert auth_session.created_at is not None
    assert auth_session.user_id == user.id
    assert auth_session.user.id == user.id
    assert auth_session in user.sessions
    assert len(auth_session.token_hash) == 64


def test_session_token_hash_must_be_unique(db_session):
    user = _new_user(db_session)
    expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
    db_session.add_all(
        [
            Session(user_id=user.id, token_hash="b" * 64, expires_at=expires_at),
            Session(user_id=user.id, token_hash="b" * 64, expires_at=expires_at),
        ]
    )

    with pytest.raises(IntegrityError):
        db_session.commit()


def test_session_token_hash_must_be_64_characters(db_session):
    user = _new_user(db_session)
    db_session.add(
        Session(
            user_id=user.id,
            token_hash="e" * 63,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )
    )

    with pytest.raises(IntegrityError):
        db_session.flush()


def test_session_requires_expiry_and_existing_user(db_session):
    user = _new_user(db_session)
    db_session.add(Session(user_id=user.id, token_hash="c" * 64))
    with pytest.raises(IntegrityError):
        db_session.flush()

    db_session.rollback()
    db_session.add(
        Session(
            user_id=uuid4(),
            token_hash="d" * 64,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )
    )
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_deleting_user_cascades_to_sessions(db_session):
    user = _new_user(db_session)
    db_session.add(
        Session(
            user_id=user.id,
            token_hash="f" * 64,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )
    )
    db_session.commit()

    db_session.delete(user)
    db_session.commit()

    assert db_session.query(Session).count() == 0
