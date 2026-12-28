from datetime import datetime, timezone
from fastapi.testclient import TestClient
import pytest
import hashlib
import hmac
import json
from uuid import UUID
from sqlalchemy import func, select

from app.core.config import get_settings
from app.main import app
from app.models import (
    Agent,
    Business,
    Call,
    CallEvent,
    CallStatus,
    Customer,
    Event,
    EventStatus,
    Workflow,
)
from app.events import EventEngine
from app.schemas.events import EventCreate
from app.services.adopt_demo_business import adopt_verified_demo_business
from app.services.bootstrap import (
    DEMO_AGENT_NAME,
    DEMO_LEAD_WORKFLOW_NAME,
    VERIFIED_DEMO_BUSINESS_ID,
)
from app.telephony.mock import MockTelephonyProvider


def _prepare_verified_demo_business(db_session, workflow_specs):
    business = Business(
        id=VERIFIED_DEMO_BUSINESS_ID,
        name="Verified demo business",
        settings={"working_hours": {"start": "09:00", "end": "18:00"}},
    )
    db_session.add(business)
    db_session.flush()
    agent = Agent(
        business_id=business.id,
        name=DEMO_AGENT_NAME,
        system_instructions="Test demo agent",
    )
    db_session.add(agent)
    db_session.flush()

    workflows = []
    for spec in workflow_specs:
        workflow = Workflow(
            business_id=business.id,
            name=spec["name"],
            trigger=spec["trigger"],
            action="outbound_call",
            agent_id=agent.id,
            timing="immediate",
            config={"objective": f"Objective for {spec['name']}"},
            enabled=spec.get("enabled", True),
            **({"created_at": spec["created_at"]} if "created_at" in spec else {}),
        )
        workflows.append(workflow)
    db_session.add_all(workflows)
    db_session.commit()
    adopt_verified_demo_business(db_session)
    return business, agent, workflows


def _signed_webhook(client, body):
    raw = json.dumps(body, separators=(",", ":")).encode()
    digest = hmac.new(
        get_settings().webhook_secret.encode(), raw, hashlib.sha256
    ).hexdigest()
    return client.post(
        "/api/v1/events",
        content=raw,
        headers={
            "Content-Type": "application/json",
            "X-SwarVox-Signature": f"sha256={digest}",
        },
    )


def _spy_on_mock_calls(monkeypatch):
    calls = []
    original_make_call = MockTelephonyProvider.make_call

    def record_call(provider, request):
        calls.append(request)
        return original_make_call(provider, request)

    monkeypatch.setattr(MockTelephonyProvider, "make_call", record_call)
    return calls


@pytest.mark.parametrize(
    "origin",
    [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5174",
    ],
)
def test_cors_allows_local_frontend_origins(origin: str):
    with TestClient(app) as client:
        response = client.options(
            "/health",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "GET",
            },
        )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin


def test_health_reports_database_connectivity():
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "app": "SwarVox AI", "database": "ok"}


def test_foundation_does_not_expose_call_routes():
    with TestClient(app) as client:
        response = client.post("/api/v1/demo/lead", json={})

    assert response.status_code == 404


def test_settings_default_to_local_safe_mode():
    settings = get_settings()
    assert settings.telephony_provider == "mock"


def test_invalid_webhook_signature_has_no_side_effects(client, db_session, monkeypatch):
    from app.api.routes import events as event_routes

    def fail_if_bootstrap(_db):
        raise AssertionError("demo bootstrap must not run for invalid signatures")

    monkeypatch.setattr(event_routes, "ensure_demo_business", fail_if_bootstrap)
    body = {
        "event_type": "lead.created",
        "customer": {"name": "Webhook Test", "phone": "+10000000003"},
        "idempotency_key": "invalid-signature",
    }
    response = client.post(
        "/api/v1/events",
        headers={"X-SwarVox-Signature": "sha256=invalid"},
        json=body,
    )
    assert response.status_code == 401
    assert db_session.scalar(select(func.count()).select_from(Event)) == 0
    assert db_session.scalar(select(func.count()).select_from(Customer)) == 0
    assert db_session.scalar(select(func.count()).select_from(Call)) == 0


def test_dashboard_session_cookie_does_not_authorize_webhook(client, db_session):
    response = client.post(
        "/api/v1/events",
        json={
            "event_type": "lead.created",
            "customer": {"name": "Cookie Test", "phone": "+10000000005"},
        },
    )
    assert response.status_code == 401
    assert db_session.scalar(select(func.count()).select_from(Event)) == 0
    assert db_session.scalar(select(func.count()).select_from(Customer)) == 0
    assert db_session.scalar(select(func.count()).select_from(Call)) == 0


def test_signed_demo_webhook_keeps_idempotency_and_only_one_mock_call(
    client, db_session, monkeypatch
):
    provider_calls = _spy_on_mock_calls(monkeypatch)
    _business, agent, workflows = _prepare_verified_demo_business(
        db_session,
        [{"name": DEMO_LEAD_WORKFLOW_NAME, "trigger": "lead.created"}],
    )
    workflow = workflows[0]
    body = {
        "event_type": "lead.created",
        "customer": {"name": "Webhook Test", "phone": "+10000000004"},
        "idempotency_key": "valid-demo-webhook",
        "business_id": "00000000-0000-0000-0000-000000000001",
        "payload": {"service": "consultation"},
    }
    first = _signed_webhook(client, body)
    second = _signed_webhook(client, body)

    assert first.status_code == 202
    assert second.status_code == 202
    assert first.json()["duplicate"] is False
    assert second.json()["duplicate"] is True
    assert first.json()["event"]["id"] == second.json()["event"]["id"]
    assert first.json()["event"]["business_id"] == str(VERIFIED_DEMO_BUSINESS_ID)
    assert first.json()["event"]["status"] == EventStatus.COMPLETED.value
    assert first.json()["event"]["workflow_id"] == str(workflow.id)
    assert first.json()["call_id"] is not None
    assert second.json()["call_id"] == first.json()["call_id"]
    assert db_session.scalar(select(func.count()).select_from(Event)) == 1
    assert db_session.scalar(select(func.count()).select_from(Customer)) == 1
    assert db_session.scalar(select(func.count()).select_from(Call)) == 1
    event_id = UUID(first.json()["event"]["id"])
    call = db_session.get(Call, UUID(first.json()["call_id"]))
    assert call is not None
    assert call.business_id == VERIFIED_DEMO_BUSINESS_ID
    assert call.event_id == event_id
    assert call.agent_id == agent.id
    customer = db_session.scalar(select(Customer))
    assert customer is not None
    assert call.customer_id == customer.id
    assert call.status is CallStatus.COMPLETED
    assert db_session.scalar(select(func.count()).select_from(CallEvent)) == 1
    assert len(provider_calls) == 1


def test_signed_appointment_event_selects_enabled_workflow_and_persists_call(client, db_session):
    _business, agent, workflows = _prepare_verified_demo_business(
        db_session,
        [{
            "name": "Immediate appointment confirmation",
            "trigger": "appointment.created",
        }],
    )
    workflow = workflows[0]
    response = _signed_webhook(
        client,
        {
            "event_type": "appointment.created",
            "customer": {"name": "Appointment Test", "phone": "+10000000006"},
            "idempotency_key": "appointment-webhook-test",
            "payload": {"service": "consultation", "preferred_date": "2026-11-01"},
        },
    )

    assert response.status_code == 202
    payload = response.json()
    assert payload["duplicate"] is False
    assert payload["event"]["status"] == EventStatus.COMPLETED.value
    assert payload["event"]["workflow_id"] == str(workflow.id)
    assert payload["call_id"] is not None

    event = db_session.get(Event, UUID(payload["event"]["id"]))
    call = db_session.get(Call, UUID(payload["call_id"]))
    assert event is not None
    assert event.business_id == VERIFIED_DEMO_BUSINESS_ID
    assert event.event_type == "appointment.created"
    assert event.workflow_id == workflow.id
    assert event.status is EventStatus.COMPLETED
    assert call is not None
    assert call.business_id == event.business_id
    assert call.event_id == event.id
    assert call.agent_id == agent.id
    assert call.status is CallStatus.COMPLETED


def test_unmatched_signed_event_completes_without_creating_customer_or_call(
    client, db_session, monkeypatch
):
    provider_calls = _spy_on_mock_calls(monkeypatch)
    _prepare_verified_demo_business(
        db_session,
        [{
            "name": "Disabled lead workflow",
            "trigger": "lead.created",
            "enabled": False,
        }],
    )
    response = _signed_webhook(
        client,
        {
            "event_type": "lead.created",
            "customer": {"name": "No Match Test", "phone": "+10000000007"},
            "idempotency_key": "no-enabled-workflow",
        },
    )

    assert response.status_code == 202
    payload = response.json()
    assert payload["duplicate"] is False
    assert payload["event"]["status"] == EventStatus.COMPLETED.value
    assert payload["event"]["workflow_id"] is None
    assert payload["call_id"] is None
    assert payload["message"] == "Event stored; no enabled workflow matched."
    assert db_session.scalar(select(func.count()).select_from(Event)) == 1
    assert db_session.scalar(select(func.count()).select_from(Customer)) == 0
    assert db_session.scalar(select(func.count()).select_from(Call)) == 0
    assert provider_calls == []


def test_oldest_created_matching_workflow_is_selected_deterministically(
    client, db_session
):
    oldest_created = datetime(2025, 1, 1, tzinfo=timezone.utc)
    newer_created = datetime(2025, 1, 2, tzinfo=timezone.utc)
    _business, _agent, workflows = _prepare_verified_demo_business(
        db_session,
        [
            {
                "name": "Newer workflow",
                "trigger": "lead.created",
                "created_at": newer_created,
            },
            {
                "name": "Oldest workflow",
                "trigger": "lead.created",
                "created_at": oldest_created,
            },
        ],
    )
    oldest = next(workflow for workflow in workflows if workflow.name == "Oldest workflow")
    response = _signed_webhook(
        client,
        {
            "event_type": "lead.created",
            "customer": {"name": "Ordering Test", "phone": "+10000000008"},
            "idempotency_key": "oldest-workflow-selection",
        },
    )

    assert response.status_code == 202
    payload = response.json()
    assert payload["event"]["workflow_id"] == str(oldest.id)
    assert payload["event"]["status"] == EventStatus.COMPLETED.value
    assert payload["call_id"] is not None
    call = db_session.get(Call, UUID(payload["call_id"]))
    assert call is not None
    assert call.intent == "Objective for Oldest workflow"
    assert call.status is CallStatus.COMPLETED
    assert db_session.scalar(select(func.count()).select_from(Call)) == 1


def test_provider_exception_persists_sanitized_failure_and_duplicate_does_not_retry(
    client, db_session, monkeypatch
):
    from app.database.session import get_db

    _prepare_verified_demo_business(
        db_session,
        [{"name": DEMO_LEAD_WORKFLOW_NAME, "trigger": "lead.created"}],
    )

    def request_scoped_test_db():
        try:
            yield db_session
        finally:
            # The shared client fixture reuses its session; mirror production's
            # request-scoped close, which rolls back this uncommitted transaction.
            db_session.rollback()

    monkeypatch.setitem(app.dependency_overrides, get_db, request_scoped_test_db)

    provider_calls = []

    def fail_call(_provider, request):
        provider_calls.append(request)
        raise RuntimeError("phone=+10000000009 token=private " + ("x" * 1000))

    monkeypatch.setattr(MockTelephonyProvider, "make_call", fail_call)
    body = {
        "event_type": "lead.created",
        "customer": {"name": "Provider Failure Test", "phone": "+10000000009"},
        "idempotency_key": "provider-failure-rolls-back",
    }
    with pytest.raises(RuntimeError, match="Provider invocation failed"):
        _signed_webhook(
            client,
            body,
        )

    assert db_session.scalar(select(func.count()).select_from(Event)) == 1
    assert db_session.scalar(select(func.count()).select_from(Customer)) == 1
    assert db_session.scalar(select(func.count()).select_from(Call)) == 1
    assert db_session.scalar(select(func.count()).select_from(CallEvent)) == 0
    event = db_session.scalar(select(Event))
    call = db_session.scalar(select(Call))
    assert event is not None and event.status is EventStatus.FAILED
    assert call is not None and call.status is CallStatus.FAILED
    assert call.event_id == event.id
    assert call.business_id == event.business_id
    assert call.failure_reason == "Provider invocation failed."
    assert len(call.failure_reason) <= 200
    assert "+10000000009" not in call.failure_reason
    assert "private" not in call.failure_reason
    assert len(provider_calls) == 1

    duplicate = _signed_webhook(client, body)
    assert duplicate.status_code == 202
    assert duplicate.json()["duplicate"] is True
    assert duplicate.json()["event"]["status"] == EventStatus.FAILED.value
    assert duplicate.json()["call_id"] == str(call.id)
    assert db_session.scalar(select(func.count()).select_from(Call)) == 1
    assert db_session.scalar(select(func.count()).select_from(CallEvent)) == 0
    assert len(provider_calls) == 1


def test_provider_success_with_final_commit_failure_remains_indeterminate(
    client, db_session, monkeypatch
):
    provider_calls = _spy_on_mock_calls(monkeypatch)
    _prepare_verified_demo_business(
        db_session,
        [{"name": DEMO_LEAD_WORKFLOW_NAME, "trigger": "lead.created"}],
    )
    original_commit = db_session.commit
    commit_count = 0

    def fail_second_commit():
        nonlocal commit_count
        commit_count += 1
        if commit_count == 2:
            raise RuntimeError("simulated final database commit failure")
        original_commit()

    monkeypatch.setattr(db_session, "commit", fail_second_commit)
    with pytest.raises(RuntimeError, match="outcome is indeterminate"):
        _signed_webhook(
            client,
            {
                "event_type": "lead.created",
                "customer": {"name": "Commit Failure Test", "phone": "+10000000011"},
                "idempotency_key": "provider-succeeded-db-failed",
            },
        )

    assert len(provider_calls) == 1
    event = db_session.scalar(select(Event))
    call = db_session.scalar(select(Call))
    assert event is not None and event.status is EventStatus.CALLING
    assert call is not None and call.status is CallStatus.INITIATED
    assert call.failure_reason is None
    assert call.provider_call_id is None
    assert db_session.scalar(select(func.count()).select_from(CallEvent)) == 0


def test_event_engine_does_not_select_another_business_workflow(db_session):
    business = Business(name="Authenticated tenant")
    other_business = Business(name="Other tenant")
    db_session.add_all([business, other_business])
    db_session.flush()
    other_agent = Agent(
        business_id=other_business.id,
        name="Other tenant agent",
        system_instructions="Other tenant instructions",
    )
    db_session.add(other_agent)
    db_session.flush()
    db_session.add(
        Workflow(
            business_id=other_business.id,
            name="Other tenant lead workflow",
            trigger="lead.created",
            action="outbound_call",
            agent_id=other_agent.id,
            timing="immediate",
            enabled=True,
        )
    )
    db_session.commit()

    result = EventEngine(db_session).ingest(
        business,
        EventCreate(
            event_type="lead.created",
            customer={"name": "Tenant Isolation Test", "phone": "+10000000010"},
            idempotency_key="foreign-workflow-must-not-run",
        ),
    )

    assert result.event.business_id == business.id
    assert result.event.status is EventStatus.COMPLETED
    assert result.event.workflow_id is None
    assert result.call_id is None
    assert db_session.scalar(select(func.count()).select_from(Call)) == 0
    assert db_session.scalar(select(func.count()).select_from(Event)) == 1
