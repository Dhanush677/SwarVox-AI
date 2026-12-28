from uuid import uuid4
from unittest.mock import MagicMock

import pytest

from app.agents.mock_agent import build_intro_message
from app.models import Agent, Business, Customer, Event, Workflow
from app.services.call_service import CallService
from app.telephony.mock import MockTelephonyProvider


def test_lead_intro_uses_business_service_and_workflow_objective():
    event = Event(
        event_type="lead.created",
        customer_payload={"name": "Asha"},
        payload={"service": "solar panel installation"},
    )
    intro = build_intro_message(event, "Bright Future Energy", "Schedule a consultation.")
    assert intro == (
        "Hi Asha, this is SwarVox calling on behalf of Bright Future Energy. "
        "You recently asked about solar panel installation. "
        "My goal is to schedule a consultation."
    )


def test_lead_intro_uses_neutral_context_when_business_and_service_are_missing():
    event = Event(
        event_type="lead.created",
        customer_payload={"name": "Workflow Test"},
        payload={},
    )
    intro = build_intro_message(event, None)
    assert intro == (
        "Hi Workflow Test, this is SwarVox calling. "
        "I'm following up on your recent request."
    )
    assert "ABC Dental Clinic" not in intro
    assert "your enquiry" not in intro


def test_call_service_includes_workflow_objective_in_mock_transcript(db_session):
    business = Business(name="Bright Future Energy")
    db_session.add(business)
    db_session.flush()
    agent = Agent(
        business_id=business.id,
        name="Valid agent",
        system_instructions="Test instructions",
    )
    customer = Customer(business_id=business.id, name="Asha", phone="+10000000000")
    workflow = Workflow(
        business_id=business.id,
        name="Test workflow",
        trigger="lead.created",
        action="outbound_call",
        config={"objective": "Confirm the requested consultation."},
    )
    db_session.add_all([agent, customer, workflow])
    db_session.flush()
    workflow.agent_id = agent.id
    event = Event(
        business_id=business.id,
        event_type="lead.created",
        source="test",
        idempotency_key="call-service-test",
        customer_payload={"name": "Asha"},
        payload={},
        correlation_id="test-correlation",
        workflow_id=workflow.id,
    )
    db_session.add(event)
    db_session.commit()

    call = CallService(db_session, provider=MockTelephonyProvider()).start_outbound_call(
        event, workflow, customer, business
    )
    assert call.intent == "Confirm the requested consultation."
    assert "Bright Future Energy" in call.transcript
    assert "My goal is to confirm the requested consultation." in call.transcript


def test_call_service_rejects_cross_business_records_before_provider_call(db_session):
    business_a = Business(name="A")
    business_b = Business(name="B")
    db_session.add_all([business_a, business_b])
    db_session.flush()
    event = Event(id=uuid4(), business_id=business_a.id, event_type="lead.created")
    workflow = Workflow(
        id=uuid4(), business_id=business_a.id, name="Workflow", trigger="lead.created", action="outbound_call"
    )
    customer = Customer(id=uuid4(), business_id=business_b.id, name="Other tenant", phone="+10000000001")
    provider = MagicMock()

    with pytest.raises(ValueError, match="same active business"):
        CallService(db_session, provider=provider).start_outbound_call(
            event, workflow, customer, business_a
        )
    provider.make_call.assert_not_called()
