from datetime import datetime, timezone
from uuid import UUID

import pytest
from sqlalchemy import func, select

from app.models import Business, Call, Customer, Event, EventStatus, IntegrationCredential, Workflow
from app.services.integration_credentials import generate_integration_key


def make_tenant(db, name):
    business = Business(name=name)
    db.add(business)
    db.flush()
    key, prefix, digest = generate_integration_key()
    credential = IntegrationCredential(
        business_id=business.id, name="Website", key_prefix=prefix, key_hash=digest
    )
    db.add(credential)
    workflows = {}
    for event_type in ("lead.created", "appointment.created"):
        workflow = Workflow(
            business_id=business.id, name=event_type, trigger=event_type,
            action="outbound_call", timing="immediate", enabled=True,
        )
        db.add(workflow)
        workflows[event_type] = workflow
    db.commit()
    return business, key, credential, workflows


def body(event_type="lead.created", **overrides):
    return {
        "event_type": event_type,
        "idempotency_key": "website-1001",
        "customer": {"name": "Rahul", "phone": "+919876543210"},
        "data": {"interest": "Villa", "location": "Hyderabad"},
        **overrides,
    }


def send(client, key, payload):
    return client.post(
        "/api/v1/integrations/events",
        headers={"Authorization": f"Bearer {key}"},
        json=payload,
    )


@pytest.mark.parametrize("event_type", ["lead.created", "appointment.created"])
def test_integration_executes_only_own_workflow(client, db_session, event_type, monkeypatch):
    from app.api import deps

    monkeypatch.setattr(deps, "ensure_demo_business", lambda _: pytest.fail("demo bootstrap used"))
    a, key, _, workflows = make_tenant(db_session, "A")
    b, _, _, other_workflows = make_tenant(db_session, "B")
    response = send(client, key, body(event_type))
    assert response.status_code == 202
    result = response.json()
    event = db_session.get(Event, UUID(result["event"]["id"]))
    call = db_session.get(Call, UUID(result["call_id"]))
    assert event.business_id == a.id
    assert event.workflow_id == workflows[event_type].id
    assert event.workflow_id != other_workflows[event_type].id
    assert event.status == EventStatus.COMPLETED
    assert event.payload == body()["data"]
    assert event.source == "integration"
    assert call.business_id == a.id and call.event_id == event.id
    assert call.provider == "mock"
    assert db_session.scalar(select(Customer).where(Customer.business_id == a.id)).name == "Rahul"
    assert db_session.scalar(select(func.count()).select_from(Event).where(Event.business_id == b.id)) == 0


def test_invalid_and_revoked_keys_do_not_ingest(client, db_session):
    _, key, credential, _ = make_tenant(db_session, "A")
    for bad_key in ("invalid", "svx_" + "a" * 43, key + " "):
        assert send(client, bad_key, body()).status_code == 401
    assert client.post("/api/v1/integrations/events", json=body()).status_code == 401
    credential.revoked_at = datetime.now(timezone.utc)
    db_session.commit()
    assert send(client, key, body()).status_code == 401
    assert db_session.scalar(select(func.count()).select_from(Event)) == 0


def test_spoofing_and_foreign_workflow_do_not_cross_tenants(client, db_session):
    a, key, _, workflows = make_tenant(db_session, "A")
    b, _, _, _ = make_tenant(db_session, "B")
    workflows["lead.created"].enabled = False
    db_session.commit()
    assert send(client, key, body(business_id=str(b.id))).status_code == 422
    assert send(client, key, body(customer={"name": "X", "phone": "+919876543210", "business_id": str(b.id)})).status_code == 422
    result = send(client, key, body(data={"business_id": str(b.id)})).json()
    assert result["event"]["business_id"] == str(a.id)
    assert result["event"]["workflow_id"] is None
    assert result["call_id"] is None
    assert db_session.scalar(select(func.count()).select_from(Call)) == 0


def test_idempotency_is_scoped_to_business(client, db_session):
    a, key_a, _, _ = make_tenant(db_session, "A")
    b, key_b, _, _ = make_tenant(db_session, "B")
    first = send(client, key_a, body()).json()
    duplicate = send(client, key_a, body()).json()
    other = send(client, key_b, body()).json()
    assert duplicate["duplicate"] is True
    assert duplicate["event"]["id"] == first["event"]["id"]
    assert duplicate["call_id"] == first["call_id"]
    assert other["duplicate"] is False
    assert other["event"]["business_id"] == str(b.id)
    assert first["event"]["business_id"] == str(a.id)
    assert db_session.scalar(select(func.count()).select_from(Event)) == 2
    assert db_session.scalar(select(func.count()).select_from(Call)) == 2


def test_invalid_payload_and_legacy_endpoint(client, db_session):
    _, key, _, _ = make_tenant(db_session, "A")
    assert send(client, key, body("customer.deleted")).status_code == 422
    assert send(client, key, body(customer={"name": "X"})).status_code == 422
    assert send(client, key, body(data=[])).status_code == 422
    assert send(client, key, body(idempotency_key=" ")).status_code == 422
    assert client.post("/api/v1/events", json={
        "event_type": "lead.created", "customer": body()["customer"]
    }, headers={"Authorization": f"Bearer {key}"}).status_code == 401
