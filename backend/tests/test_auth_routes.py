from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session as OrmSession

from app.api.deps import get_db
from app.api.routes.auth import _login_rate_limiter
from app.core.config import Settings, get_settings
from app.main import app
from app.models import Business, Session, User
from app.services.auth import (
    create_csrf_token,
    create_session,
    hash_password,
    revoke_session,
)
from app.services.login_rate_limiter import LoginRateLimiter


ALLOWED_ORIGIN = "http://localhost:5173"
COOKIE_NAME = "swarvox_session"


@pytest.fixture
def client(db_session):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    _login_rate_limiter.clear()
    try:
        with TestClient(app, base_url="https://testserver") as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()
        _login_rate_limiter.clear()


def _new_user(
    db: OrmSession,
    *,
    email: str = "owner@example.test",
    active: bool = True,
    deleted: bool = False,
) -> User:
    business = Business(name="Authentication route test business")
    db.add(business)
    db.flush()
    user = User(
        business_id=business.id,
        email=email,
        full_name="Route Test Owner",
        hashed_password=hash_password("correct horse battery staple"),
        is_active=active,
        deleted_at=datetime.now(timezone.utc) if deleted else None,
    )
    db.add(user)
    db.commit()
    return user


def _login(client: TestClient, *, email: str = "owner@example.test"):
    return client.post(
        "/api/v1/auth/login",
        headers={"Origin": ALLOWED_ORIGIN},
        json={"email": email, "password": "correct horse battery staple"},
    )


def test_login_sets_http_only_session_cookie_and_returns_only_safe_data(client, db_session):
    user = _new_user(db_session)

    response = _login(client, email="  OWNER@EXAMPLE.TEST  ")

    assert response.status_code == 200
    payload = response.json()
    assert payload["user"] == {
        "id": str(user.id),
        "business_id": str(user.business_id),
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
    }
    assert len(payload["csrf_token"]) == 64
    assert "hashed_password" not in response.text
    raw_token = response.cookies.get(COOKIE_NAME)
    assert raw_token
    assert raw_token not in response.text
    set_cookie = response.headers["set-cookie"].lower()
    assert "httponly" in set_cookie
    assert "samesite=lax" in set_cookie
    assert "path=/api/v1" in set_cookie
    assert "max-age=43200" in set_cookie
    assert "; domain=" not in set_cookie
    assert "secure" in set_cookie
    sessions = list(db_session.scalars(select(Session)))
    assert len(sessions) == 1
    assert sessions[0].token_hash != raw_token
    assert len(sessions[0].token_hash) == 64


@pytest.mark.parametrize("case", ["unknown", "inactive", "deleted", "wrong_password"])
def test_login_failures_use_one_generic_error(client, db_session, case):
    email = "owner@example.test"
    if case in {"inactive", "deleted", "wrong_password"}:
        _new_user(
            db_session,
            active=case != "inactive",
            deleted=case == "deleted",
        )
    password = "wrong password" if case == "wrong_password" else "correct horse battery staple"

    response = client.post(
        "/api/v1/auth/login",
        headers={"Origin": ALLOWED_ORIGIN},
        json={"email": email, "password": password},
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid email or password"}
    assert COOKIE_NAME not in response.cookies
    assert db_session.scalar(select(func.count()).select_from(Session)) == 0


def test_login_fails_closed_for_case_ambiguous_email(client, db_session):
    _new_user(db_session, email="Owner@example.test")
    _new_user(db_session, email="owner@example.test")

    response = _login(client)

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid email or password"}
    assert db_session.scalar(select(func.count()).select_from(Session)) == 0


@pytest.mark.parametrize("origin", [None, "null", "http://attacker.example"])
def test_login_rejects_missing_null_and_unapproved_origin(client, origin):
    headers = {} if origin is None else {"Origin": origin}
    response = client.post(
        "/api/v1/auth/login",
        headers=headers,
        json={"email": "owner@example.test", "password": "password"},
    )

    assert response.status_code == 403


def test_login_requires_json_content_type(client):
    response = client.post(
        "/api/v1/auth/login",
        headers={"Origin": ALLOWED_ORIGIN, "Content-Type": "text/plain"},
        content='{"email":"owner@example.test","password":"password"}',
    )
    assert response.status_code in {415, 422}


def test_me_requires_a_valid_session_and_returns_csrf_token(client, db_session):
    user = _new_user(db_session)
    login_response = _login(client)
    assert login_response.status_code == 200

    response = client.get("/api/v1/auth/me")

    assert response.status_code == 200
    assert response.json()["user"]["id"] == str(user.id)
    assert response.json()["csrf_token"] == login_response.json()["csrf_token"]
    assert "hashed_password" not in response.text
    assert login_response.cookies[COOKIE_NAME] not in response.text


@pytest.mark.parametrize("kind", ["missing", "malformed", "expired", "revoked"])
def test_me_rejects_missing_malformed_expired_and_revoked_sessions(
    client, db_session, kind
):
    if kind != "missing":
        user = _new_user(db_session)
        token = create_session(db_session, user)
        session_row = db_session.scalar(select(Session))
        if kind == "expired":
            session_row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
            db_session.commit()
        elif kind == "revoked":
            revoke_session(db_session, token)
            db_session.commit()
        client.cookies.set(COOKIE_NAME, "malformed" if kind == "malformed" else token, path="/api/v1")

    response = client.get("/api/v1/auth/me")
    assert response.status_code == 401


def test_logout_requires_csrf_and_validates_origin_before_revoking(client, db_session):
    user = _new_user(db_session)
    login_response = _login(client)
    csrf_token = login_response.json()["csrf_token"]
    session_row = db_session.scalar(select(Session))

    missing_csrf = client.post(
        "/api/v1/auth/logout", headers={"Origin": ALLOWED_ORIGIN}
    )
    assert missing_csrf.status_code == 403
    assert session_row.revoked_at is None

    bad_csrf = client.post(
        "/api/v1/auth/logout",
        headers={"Origin": ALLOWED_ORIGIN, "X-CSRF-Token": "0" * 64},
    )
    assert bad_csrf.status_code == 403

    denied_origin = client.post(
        "/api/v1/auth/logout",
        headers={"Origin": "null", "X-CSRF-Token": csrf_token},
    )
    assert denied_origin.status_code == 403
    assert session_row.revoked_at is None

    response = client.post(
        "/api/v1/auth/logout",
        headers={"Origin": ALLOWED_ORIGIN, "X-CSRF-Token": csrf_token},
    )
    assert response.status_code == 204
    db_session.refresh(session_row)
    assert session_row.revoked_at is not None
    deleted_cookie = response.headers["set-cookie"].lower()
    assert "swarvox_session=" in deleted_cookie
    assert "max-age=0" in deleted_cookie
    assert "path=/api/v1" in deleted_cookie
    assert "httponly" in deleted_cookie
    assert "samesite=lax" in deleted_cookie
    assert "secure" in deleted_cookie

    repeated = client.post(
        "/api/v1/auth/logout",
        headers={"Origin": ALLOWED_ORIGIN, "X-CSRF-Token": csrf_token},
    )
    assert repeated.status_code == 401
    db_session.refresh(session_row)
    assert session_row.revoked_at is not None


def test_logout_rejects_origin_without_valid_session(client):
    response = client.post(
        "/api/v1/auth/logout",
        headers={"X-CSRF-Token": "0" * 64},
    )
    assert response.status_code == 403


def test_csrf_token_is_bound_to_the_session(client, db_session):
    user = _new_user(db_session)
    first_token = create_session(db_session, user)
    second_token = create_session(db_session, user)
    db_session.commit()
    client.cookies.set(COOKIE_NAME, second_token, path="/api/v1")
    first_csrf = create_csrf_token(first_token, get_settings().csrf_signing_secret)

    response = client.post(
        "/api/v1/auth/logout",
        headers={"Origin": ALLOWED_ORIGIN, "X-CSRF-Token": first_csrf},
    )

    assert response.status_code == 403
    assert all(row.revoked_at is None for row in db_session.scalars(select(Session)))


def test_login_rate_limit_uses_ip_and_normalized_account(client):
    for attempt in range(5):
        response = client.post(
            "/api/v1/auth/login",
            headers={"Origin": ALLOWED_ORIGIN},
            json={"email": " MISSING@example.test ", "password": "wrong"},
        )
        assert response.status_code == 401, f"unexpected result on attempt {attempt + 1}"

    throttled = client.post(
        "/api/v1/auth/login",
        headers={"Origin": ALLOWED_ORIGIN},
        json={"email": "missing@example.test", "password": "wrong"},
    )
    assert throttled.status_code == 429
    assert throttled.json() == {"detail": "Too many login attempts. Please try again later."}


def test_login_rate_limit_also_applies_across_accounts_from_one_ip():
    _login_rate_limiter.clear()
    for index in range(5):
        assert _login_rate_limiter.allow_attempt("192.0.2.10", f"user{index}@example.test")
    assert not _login_rate_limiter.allow_attempt("192.0.2.10", "another@example.test")


def test_login_rate_limiter_window_expires_and_storage_stays_bounded():
    limiter = LoginRateLimiter(window_seconds=60, threshold=2, max_entries=4)
    assert limiter.allow_attempt("192.0.2.1", "owner@example.test", now=100.0)
    assert limiter.allow_attempt("192.0.2.1", "owner@example.test", now=101.0)
    assert not limiter.allow_attempt("192.0.2.1", "owner@example.test", now=102.0)
    assert limiter.allow_attempt("192.0.2.1", "owner@example.test", now=161.0)

    for index in range(10):
        limiter.allow_attempt(f"192.0.2.{index + 2}", f"user{index}@example.test", now=200.0 + index)
    assert len(limiter._attempts) <= 4


def test_login_commit_failure_rolls_back_and_returns_safe_error(client, db_session, monkeypatch):
    _new_user(db_session)

    def failed_commit():
        raise SQLAlchemyError("simulated database failure")

    monkeypatch.setattr(db_session, "commit", failed_commit)
    response = _login(client)

    assert response.status_code == 500
    assert response.json() == {"detail": "Unable to complete login"}
    assert db_session.scalar(select(func.count()).select_from(Session)) == 0
    assert "simulated" not in response.text


def test_logout_commit_failure_rolls_back_revocation(client, db_session, monkeypatch):
    user = _new_user(db_session)
    token = create_session(db_session, user)
    db_session.commit()
    assert db_session.scalar(select(func.count()).select_from(Session)) == 1
    client.cookies.set(COOKIE_NAME, token, path="/api/v1")
    from app.services.auth import create_csrf_token

    csrf = create_csrf_token(token, get_settings().csrf_signing_secret)

    def failed_commit():
        raise SQLAlchemyError("simulated database failure")

    monkeypatch.setattr(db_session, "commit", failed_commit)
    response = client.post(
        "/api/v1/auth/logout",
        headers={"Origin": ALLOWED_ORIGIN, "X-CSRF-Token": csrf},
    )

    assert response.status_code == 500
    assert response.json() == {"detail": "Unable to complete logout"}
    db_session.expire_all()
    assert db_session.scalar(select(Session)).revoked_at is None


def test_production_settings_reject_unsafe_csrf_secret(monkeypatch):
    monkeypatch.delenv("CSRF_SIGNING_SECRET", raising=False)
    with pytest.raises(ValueError):
        Settings(_env_file=None, environment="production")

    with pytest.raises(ValueError):
        Settings(
            _env_file=None,
            environment="production",
            csrf_signing_secret="replace-with-a-random-secret-of-at-least-32-bytes",
        )

    with pytest.raises(ValueError):
        Settings(
            _env_file=None,
            environment="production",
            csrf_signing_secret="a" * 40,
        )

    with pytest.raises(ValueError):
        Settings(
            _env_file=None,
            environment="production",
            csrf_signing_secret="different-long-secret-with-enough-entropy-123",
            webhook_secret="different-long-secret-with-enough-entropy-123",
        )

    valid_production = Settings(
        _env_file=None,
        environment="production",
        csrf_signing_secret="vN0f8M5R7gP2cL9xT4aQ1wE6hK3zB0sD5uY8iO2pA7m",
    )
    assert valid_production.session_cookie_secure is True
    assert Settings(_env_file=None, environment="local").session_cookie_secure is False
