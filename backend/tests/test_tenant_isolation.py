from datetime import datetime, timezone
from uuid import uuid4

from app.main import app
from app.models import Agent, Business, Call, Customer, Event, User, Workflow
from app.services.auth import create_csrf_token, create_session, hash_password


def _other_authenticated_client(db_session):
    business = Business(name="Second tenant")
    db_session.add(business)
    db_session.flush()
    user = User(
        business_id=business.id,
        email=f"second-{uuid4()}@example.test",
        full_name="Second Owner",
        hashed_password=hash_password("second test password"),
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    token = create_session(db_session, user)
    db_session.commit()
    from fastapi.testclient import TestClient
    from app.core.config import get_settings

    client = TestClient(app, base_url="https://testserver")
    settings = get_settings()
    client.cookies.set(settings.session_cookie_name, token)
    headers = {
        "Origin": "http://localhost:5173",
        "X-CSRF-Token": create_csrf_token(token, settings.csrf_signing_secret),
    }
    return client, user, business, headers


def test_unauthenticated_dashboard_requests_are_rejected(client):
    paths = [
        ("GET", "/api/v1/agents", None),
        ("GET", "/api/v1/business/profile", None),
        ("PATCH", "/api/v1/business/profile", {"name": "Unauthorized"}),
        ("GET", "/api/v1/calls", None),
        ("GET", "/api/v1/calls/today/count", None),
        ("GET", f"/api/v1/calls/{uuid4()}", None),
        ("GET", "/api/v1/events", None),
        ("GET", "/api/v1/events/leads/today/count", None),
        ("GET", "/api/v1/events/appointments/today/count", None),
        ("GET", f"/api/v1/events/{uuid4()}", None),
        ("GET", "/api/v1/workflows", None),
        ("POST", "/api/v1/workflows", {"name": "No", "trigger": "lead.created", "action": "outbound_call"}),
        ("PATCH", f"/api/v1/workflows/{uuid4()}/enabled", {"enabled": True}),
    ]
    for method, path, body in paths:
        response = client.request(method, path, json=body)
        assert response.status_code == 401, (method, path, response.status_code)


def test_authenticated_user_only_sees_own_business_data(authenticated_client, db_session):
    client_a, _user_a, business_a, _headers_a = authenticated_client
    client_b, _user_b, business_b, _headers_b = _other_authenticated_client(db_session)
    agent_a = Agent(business_id=business_a.id, name="A agent", system_instructions="A")
    agent_b = Agent(business_id=business_b.id, name="B agent", system_instructions="B")
    workflow_a = Workflow(
        business_id=business_a.id, name="A workflow", trigger="lead.created", action="outbound_call"
    )
    workflow_b = Workflow(
        business_id=business_b.id, name="B workflow", trigger="lead.created", action="outbound_call"
    )
    db_session.add_all([agent_a, agent_b, workflow_a, workflow_b])
    db_session.commit()

    assert client_a.get("/api/v1/business/profile").json()["id"] == str(business_a.id)
    assert client_b.get("/api/v1/business/profile").json()["id"] == str(business_b.id)
    assert client_a.get(
        f"/api/v1/business/profile?business_id={business_b.id}",
        headers={"X-Business-ID": str(business_b.id)},
    ).json()["id"] == str(business_a.id)
    assert [x["name"] for x in client_a.get("/api/v1/agents").json()] == ["A agent"]
    assert [x["name"] for x in client_b.get("/api/v1/agents").json()] == ["B agent"]
    assert [x["name"] for x in client_a.get("/api/v1/workflows").json()] == ["A workflow"]
    assert [x["name"] for x in client_b.get("/api/v1/workflows").json()] == ["B workflow"]


def test_foreign_resource_ids_and_profile_updates_are_isolated(
    authenticated_client, db_session
):
    client_a, _user_a, business_a, headers_a = authenticated_client
    client_b, _user_b, business_b, _headers_b = _other_authenticated_client(db_session)
    agent_b = Agent(business_id=business_b.id, name="B agent", system_instructions="B")
    event_b = Event(
        business_id=business_b.id,
        event_type="lead.created",
        source="test",
        idempotency_key="b-event",
        customer_payload={"name": "B", "phone": "+10000000002"},
        payload={},
        correlation_id="b-event-correlation",
    )
    customer_b = Customer(business_id=business_b.id, name="B", phone="+10000000002")
    db_session.add_all([agent_b, event_b, customer_b])
    db_session.flush()
    call_b = Call(
        business_id=business_b.id,
        customer_id=customer_b.id,
        event_id=event_b.id,
        agent_id=agent_b.id,
        direction="OUTBOUND",
        status="QUEUED",
        provider="mock",
        to_number=customer_b.phone,
    )
    db_session.add(call_b)
    db_session.commit()

    agent_a = Agent(business_id=business_a.id, name="A agent", system_instructions="A")
    event_a = Event(
        business_id=business_a.id,
        event_type="lead.created",
        source="test",
        idempotency_key="a-event",
        customer_payload={"name": "A", "phone": "+10000000001"},
        payload={},
        correlation_id="a-event-correlation",
    )
    customer_a = Customer(business_id=business_a.id, name="A", phone="+10000000001")
    workflow_b = Workflow(
        business_id=business_b.id,
        name="B workflow",
        trigger="lead.created",
        action="outbound_call",
    )
    db_session.add_all([agent_a, event_a, customer_a, workflow_b])
    db_session.flush()
    call_a = Call(
        business_id=business_a.id,
        customer_id=customer_a.id,
        event_id=event_a.id,
        agent_id=agent_a.id,
        direction="OUTBOUND",
        status="QUEUED",
        provider="mock",
        to_number=customer_a.phone,
    )
    db_session.add(call_a)
    db_session.commit()

    missing_call = client_a.get(f"/api/v1/calls/{uuid4()}")
    foreign_call = client_a.get(f"/api/v1/calls/{call_b.id}")
    missing_event = client_a.get(f"/api/v1/events/{uuid4()}")
    foreign_event = client_a.get(f"/api/v1/events/{event_b.id}")
    assert (foreign_call.status_code, foreign_call.json()) == (missing_call.status_code, missing_call.json())
    assert (foreign_event.status_code, foreign_event.json()) == (missing_event.status_code, missing_event.json())

    assert [item["id"] for item in client_a.get("/api/v1/calls").json()] == [str(call_a.id)]
    assert [item["id"] for item in client_a.get("/api/v1/events").json()] == [str(event_a.id)]
    assert [item["id"] for item in client_b.get("/api/v1/calls").json()] == [str(call_b.id)]
    assert [item["id"] for item in client_b.get("/api/v1/events").json()] == [str(event_b.id)]
    assert client_a.get("/api/v1/calls/today/count").json() == {"count": 1}
    assert client_b.get("/api/v1/calls/today/count").json() == {"count": 1}
    assert client_a.get("/api/v1/events/leads/today/count").json() == {"count": 1}
    assert client_b.get("/api/v1/events/leads/today/count").json() == {"count": 1}

    foreign_workflow_update = client_a.patch(
        f"/api/v1/workflows/{workflow_b.id}/enabled",
        headers=headers_a,
        json={"enabled": False},
    )
    assert foreign_workflow_update.status_code == 404

    old_name = business_b.name
    profile_update = client_a.patch(
        "/api/v1/business/profile",
        headers=headers_a,
        json={"business_id": str(business_b.id), "name": "Attempted takeover"},
    )
    assert profile_update.status_code == 422
    db_session.refresh(business_b)
    assert business_b.name == old_name
    assert [item["name"] for item in client_a.get("/api/v1/agents").json()] == ["A agent"]


def test_deleted_business_is_rejected_and_demo_bootstrap_is_not_called(
    authenticated_client, db_session, monkeypatch
):
    from app.api import deps

    client, _user, business, _headers = authenticated_client
    monkeypatch.setattr(
        deps,
        "ensure_demo_business",
        lambda _db: (_ for _ in ()).throw(AssertionError("demo bootstrap called")),
    )
    business.deleted_at = datetime.now(timezone.utc)
    db_session.commit()
    assert client.get("/api/v1/agents").status_code == 401


def test_missing_business_is_rejected(authenticated_client, monkeypatch):
    from uuid import uuid4
    from app.api.deps import get_current_user

    client, _user, _business, _headers = authenticated_client
    orphan = User(
        business_id=uuid4(),
        email="orphan@example.test",
        full_name="Orphan User",
        is_active=True,
    )
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: orphan)
    assert client.get("/api/v1/agents").status_code == 401


def test_health_and_login_remain_public(client):
    assert client.get("/health").status_code == 200
    response = client.post(
        "/api/v1/auth/login",
        headers={"Origin": "http://localhost:5173"},
        json={"email": "nobody@example.test", "password": "wrong"},
    )
    assert response.status_code == 401


def test_demo_lead_route_remains_unregistered(client):
    assert client.post("/api/v1/demo/lead", json={}).status_code == 404
