import hashlib

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.integration_auth import get_integration_business
from app.core.config import get_settings
from app.database.session import get_db
from app.models import Business, IntegrationCredential, User
from app.services.auth import create_csrf_token, create_session


@pytest.fixture
def integration_client(db_session):
    test_app = FastAPI()

    @test_app.get("/integration")
    def protected(business: Business = Depends(get_integration_business)):
        return {"business_id": str(business.id)}

    def override_db():
        yield db_session

    test_app.dependency_overrides[get_db] = override_db
    with TestClient(test_app, base_url="https://testserver") as client:
        yield client


def test_create_lists_only_safe_metadata_and_stores_hash(authenticated_client, db_session):
    client, _user, business, headers = authenticated_client
    response = client.post("/api/v1/integration-credentials", headers=headers, json={"name": "Website"})
    assert response.status_code == 201
    assert response.headers["cache-control"] == "no-store"
    created = response.json()
    key = created["api_key"]
    assert key.startswith("svx_")
    assert created["key_prefix"] == key[:16]
    stored = db_session.scalar(select(IntegrationCredential))
    assert stored.business_id == business.id
    assert stored.key_hash == hashlib.sha256(key.encode("ascii")).hexdigest()
    assert key not in str(stored.__dict__)
    listed = client.get("/api/v1/integration-credentials")
    assert listed.status_code == 200
    assert listed.json() == [{k: v for k, v in created.items() if k != "api_key"}]
    assert stored.key_hash not in listed.text
    assert key not in listed.text


def test_authentication_rejects_invalid_and_revoked_keys(
    authenticated_client, db_session, integration_client
):
    client, _user, business, headers = authenticated_client
    created = client.post(
        "/api/v1/integration-credentials", headers=headers, json={"name": "Website"}
    ).json()
    key = created["api_key"]
    bearer = {"Authorization": f"Bearer {key}"}
    assert integration_client.get("/integration", headers=bearer).json() == {
        "business_id": str(business.id)
    }
    for authorization in (None, "Bearer invalid", "Basic " + key, "Bearer svx_" + "a" * 43):
        headers_invalid = {"Authorization": authorization} if authorization else {}
        assert integration_client.get("/integration", headers=headers_invalid).status_code == 401
    response = client.delete(f"/api/v1/integration-credentials/{created['id']}", headers=headers)
    assert response.status_code == 204
    assert integration_client.get("/integration", headers=bearer).status_code == 401
    assert client.delete(
        f"/api/v1/integration-credentials/{created['id']}", headers=headers
    ).status_code == 204
    assert client.get("/api/v1/integration-credentials").json()[0]["revoked_at"] is not None


def test_credential_management_is_scoped(authenticated_client, db_session):
    client, _user, _business, headers = authenticated_client
    other = Business(name="Other business")
    db_session.add(other)
    db_session.flush()
    user = User(business_id=other.id, email="other@example.test", full_name="Other owner")
    db_session.add(user)
    db_session.flush()
    token = create_session(db_session, user)
    db_session.commit()
    settings = get_settings()
    other_headers = {
        "Origin": headers["Origin"],
        "X-CSRF-Token": create_csrf_token(token, settings.csrf_signing_secret),
    }
    with TestClient(client.app, base_url="https://testserver") as other_client:
        other_client.cookies.set(settings.session_cookie_name, token)
        created = other_client.post(
            "/api/v1/integration-credentials", headers=other_headers, json={"name": "Other"}
        ).json()
        assert client.get("/api/v1/integration-credentials").json() == []
        assert client.delete(
            f"/api/v1/integration-credentials/{created['id']}", headers=headers
        ).status_code == 404
        assert other_client.get("/api/v1/integration-credentials").json()[0]["revoked_at"] is None
    assert client.post(
        "/api/v1/integration-credentials",
        headers=headers,
        json={"name": "Override", "business_id": str(other.id)},
    ).status_code == 422
    assert client.post("/api/v1/integration-credentials", json={"name": "Missing CSRF"}).status_code == 403


def test_integration_auth_requires_https_outside_local(monkeypatch, integration_client):
    import app.api.integration_auth as auth

    monkeypatch.setattr(auth, "get_settings", lambda: get_settings().model_copy(update={"environment": "production"}))
    response = integration_client.get("http://testserver/integration")
    assert response.status_code == 403
    assert response.json() == {"detail": "HTTPS required"}
