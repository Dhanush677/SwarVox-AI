from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Agent, Business, Workflow


VERIFIED_DEMO_BUSINESS_ID = UUID("aff8860d-689d-4bb8-bf28-a4a655490623")
DEMO_MARKER_KEY = "swarvox_bootstrap_key"
DEMO_MARKER_VALUE = "demo_business"
DEMO_AGENT_NAME = "SwarVox Appointment Assistant"
DEMO_LEAD_WORKFLOW_NAME = "Immediate lead follow-up"


def _marked_demo_businesses(db: Session) -> list[Business]:
    return list(
        db.scalars(
            select(Business).where(
                Business.settings[DEMO_MARKER_KEY].as_string() == DEMO_MARKER_VALUE
            ).execution_options(populate_existing=True)
        )
    )


def _unmarked_demo_business_ids(db: Session) -> set:
    agent_business_ids = set(
        db.scalars(
            select(Agent.business_id).where(Agent.name == DEMO_AGENT_NAME)
        )
    )
    workflow_business_ids = set(
        db.scalars(
            select(Workflow.business_id).where(
                Workflow.name == DEMO_LEAD_WORKFLOW_NAME,
                Workflow.trigger == "lead.created",
                Workflow.action == "outbound_call",
            )
        )
    )
    return agent_business_ids | workflow_business_ids


def ensure_demo_business(db: Session) -> Business:
    # Adoption locks this same existing row before writing the marker. Taking
    # that lock first makes marker resolution wait for an in-flight adoption;
    # under PostgreSQL READ COMMITTED, the following query then sees its commit.
    # A missing target cannot be adopted, so no lock is needed in that case.
    db.scalar(
        select(Business.id)
        .where(Business.id == VERIFIED_DEMO_BUSINESS_ID)
        .with_for_update()
    )

    # Re-read after synchronization. The legacy fallback remains read-only and
    # never chooses among multiple candidate businesses.
    marked_businesses = _marked_demo_businesses(db)
    if len(marked_businesses) > 1:
        raise RuntimeError("Multiple businesses are marked as the demo business")
    if marked_businesses:
        return marked_businesses[0]

    candidate_ids = _unmarked_demo_business_ids(db)
    if len(candidate_ids) > 1:
        raise RuntimeError("Unable to identify a unique existing demo business")
    if candidate_ids:
        business = db.get(Business, next(iter(candidate_ids)))
        if business is None:
            raise RuntimeError("Demo business candidate no longer exists")
        return business

    business = Business(
        name=get_settings().demo_business_name,
        timezone="Asia/Kolkata",
        phone_number="+910000000000",
        settings={
            "working_hours": {"start": "09:00", "end": "18:00"},
            DEMO_MARKER_KEY: DEMO_MARKER_VALUE,
        },
    )
    db.add(business)
    db.flush()

    agent = Agent(
        business_id=business.id,
        name=DEMO_AGENT_NAME,
        language="en-IN",
        voice="default",
        personality="warm, clear, professional",
        system_instructions=(
            "You represent the business. Confirm appointment or lead details, "
            "answer only from known business information, and escalate when unsure."
        ),
        allowed_tools=["get_customer", "send_confirmation", "transfer_to_human", "end_call"],
        escalation_number="+910000000001",
    )
    db.add(agent)
    db.flush()

    db.add(
        Workflow(
            business_id=business.id,
            name=DEMO_LEAD_WORKFLOW_NAME,
            trigger="lead.created",
            action="outbound_call",
            agent_id=agent.id,
            timing="immediate",
            config={"objective": "Qualify and confirm the submitted service enquiry."},
            enabled=True,
        )
    )
    db.add(
        Workflow(
            business_id=business.id,
            name="Immediate appointment confirmation",
            trigger="appointment.created",
            action="outbound_call",
            agent_id=agent.id,
            timing="immediate",
            config={"objective": "Confirm appointment details."},
            enabled=True,
        )
    )
    db.commit()
    db.refresh(business)
    return business
