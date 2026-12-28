from copy import deepcopy
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.base import Base
from app.database.session import engine
from app.models import Agent, Business, Workflow
from app.services.bootstrap import (
    DEMO_AGENT_NAME,
    DEMO_LEAD_WORKFLOW_NAME,
    DEMO_MARKER_KEY,
    DEMO_MARKER_VALUE,
    ensure_demo_business,
)
from app.services.adopt_demo_business import (
    VERIFIED_DEMO_BUSINESS_ID,
    adopt_verified_demo_business,
)


def _new_test_session() -> tuple[Connection, Session]:
    connection = engine.connect()
    Base.metadata.create_all(bind=connection)
    return connection, Session(bind=connection)


def _close_test_session(connection: Connection, session: Session) -> None:
    session.close()
    Base.metadata.drop_all(bind=connection)
    connection.close()


def test_repeated_bootstrap_reuses_business_after_its_name_changes():
    connection, session = _new_test_session()
    try:
        business = ensure_demo_business(session)
        business_id = business.id
        agent_ids = set(session.scalars(select(Agent.id)))
        workflow_ids = set(session.scalars(select(Workflow.id)))

        business.name = "A Different Business Name"
        session.commit()
        reused_business = ensure_demo_business(session)

        assert reused_business.id == business_id
        assert reused_business.name == "A Different Business Name"
        assert reused_business.settings[DEMO_MARKER_KEY] == DEMO_MARKER_VALUE
        assert set(session.scalars(select(Business.id))) == {business_id}
        assert set(session.scalars(select(Agent.id))) == agent_ids
        assert set(session.scalars(select(Workflow.id))) == workflow_ids
    finally:
        _close_test_session(connection, session)


def test_bootstrap_reuses_unique_existing_business_without_implicit_adoption():
    connection, session = _new_test_session()
    try:
        business = Business(
            name="Existing Business Profile",
            settings={"working_hours": {"start": "09:00", "end": "18:00"}},
        )
        session.add(business)
        session.flush()
        agent = Agent(
            business_id=business.id,
            name=DEMO_AGENT_NAME,
            system_instructions="Existing instructions",
        )
        session.add(agent)
        session.flush()
        workflow = Workflow(
            business_id=business.id,
            name=DEMO_LEAD_WORKFLOW_NAME,
            trigger="lead.created",
            action="outbound_call",
            agent_id=agent.id,
            timing="immediate",
            config={"objective": "Existing objective"},
            enabled=True,
        )
        session.add(workflow)
        session.commit()
        business_id = business.id
        agent_id = agent.id
        workflow_id = workflow.id

        reused_business = ensure_demo_business(session)
        again = ensure_demo_business(session)

        assert reused_business.id == business_id
        assert again.id == business_id
        assert reused_business.name == "Existing Business Profile"
        assert DEMO_MARKER_KEY not in reused_business.settings
        assert set(session.scalars(select(Business.id))) == {business_id}
        assert set(session.scalars(select(Agent.id))) == {agent_id}
        assert set(session.scalars(select(Workflow.id))) == {workflow_id}
        assert agent.system_instructions == "Existing instructions"
        assert workflow.config == {"objective": "Existing objective"}
    finally:
        _close_test_session(connection, session)


def test_bootstrap_rejects_multiple_unmarked_candidates_without_modifying_records():
    connection, session = _new_test_session()
    try:
        businesses = [
            Business(
                name=f"Existing Business {index}",
                settings={"working_hours": {"start": "09:00", "end": "18:00"}},
            )
            for index in range(2)
        ]
        session.add_all(businesses)
        session.flush()

        agents = [
            Agent(
                business_id=business.id,
                name=DEMO_AGENT_NAME,
                system_instructions=f"Instructions {index}",
            )
            for index, business in enumerate(businesses)
        ]
        session.add_all(agents)
        session.flush()

        workflows = [
            Workflow(
                business_id=business.id,
                name=DEMO_LEAD_WORKFLOW_NAME,
                trigger="lead.created",
                action="outbound_call",
                agent_id=agent.id,
                timing="immediate",
                config={"objective": f"Objective {index}"},
                enabled=True,
            )
            for index, (business, agent) in enumerate(zip(businesses, agents))
        ]
        session.add_all(workflows)
        session.commit()

        def snapshot(model):
            return {
                record.id: tuple(
                    deepcopy(getattr(record, column.name))
                    for column in model.__table__.columns
                )
                for record in session.scalars(select(model))
            }

        business_snapshot = snapshot(Business)
        agent_snapshot = snapshot(Agent)
        workflow_snapshot = snapshot(Workflow)

        with pytest.raises(
            RuntimeError,
            match="Unable to identify a unique existing demo business",
        ):
            ensure_demo_business(session)

        assert snapshot(Business) == business_snapshot
        assert snapshot(Agent) == agent_snapshot
        assert snapshot(Workflow) == workflow_snapshot
    finally:
        _close_test_session(connection, session)


def test_explicit_adoption_marks_verified_business_and_bootstrap_ignores_other_matches():
    connection, session = _new_test_session()
    try:
        business_ids = [VERIFIED_DEMO_BUSINESS_ID] + [
            uuid4() for _ in range(4)
        ]
        business_settings = {}
        for index, business_id in enumerate(business_ids):
            settings = {
                "working_hours": {"start": "09:00", "end": "18:00"},
                "custom_profile_setting": f"preserved-{index}",
            }
            business = Business(
                id=business_id,
                name=f"Existing Business {index}",
                settings=settings,
            )
            session.add(business)
            session.flush()
            agent = Agent(
                business_id=business.id,
                name=DEMO_AGENT_NAME,
                system_instructions="Existing instructions",
            )
            session.add(agent)
            session.flush()
            session.add(
                Workflow(
                    business_id=business.id,
                    name=DEMO_LEAD_WORKFLOW_NAME,
                    trigger="lead.created",
                    action="outbound_call",
                    agent_id=agent.id,
                    timing="immediate",
                    config={"objective": "Existing objective"},
                    enabled=True,
                )
            )
            business_settings[business_id] = settings
        session.commit()
        agent_ids_before = set(session.scalars(select(Agent.id)))
        workflow_ids_before = set(session.scalars(select(Workflow.id)))
        names_before = {
            business.id: business.name
            for business in session.scalars(select(Business))
        }

        adopted = adopt_verified_demo_business(session)
        adopted_again = adopt_verified_demo_business(session)
        selected = ensure_demo_business(session)

        assert adopted.id == VERIFIED_DEMO_BUSINESS_ID
        assert adopted_again.id == VERIFIED_DEMO_BUSINESS_ID
        assert selected.id == VERIFIED_DEMO_BUSINESS_ID
        assert adopted.settings == {
            **business_settings[VERIFIED_DEMO_BUSINESS_ID],
            DEMO_MARKER_KEY: DEMO_MARKER_VALUE,
        }
        assert set(session.scalars(select(Business.id))) == set(business_ids)
        assert {
            business.id: business.name
            for business in session.scalars(select(Business))
        } == names_before
        assert set(session.scalars(select(Agent.id))) == agent_ids_before
        assert set(session.scalars(select(Workflow.id))) == workflow_ids_before
        assert session.scalar(
            select(func.count()).select_from(Agent)
        ) == len(business_ids)
        assert session.scalar(
            select(func.count()).select_from(Workflow)
        ) == len(business_ids)
        for business_id in business_ids[1:]:
            other = session.get(Business, business_id)
            assert other is not None
            assert other.settings == business_settings[business_id]
    finally:
        _close_test_session(connection, session)


def test_explicit_adoption_aborts_when_target_marker_is_conflicting():
    connection, session = _new_test_session()
    try:
        original_settings = {
            "working_hours": {"start": "09:00", "end": "18:00"},
            DEMO_MARKER_KEY: None,
        }
        business = Business(
            id=VERIFIED_DEMO_BUSINESS_ID,
            name="Existing Business",
            settings=original_settings,
        )
        session.add(business)
        session.commit()
        connection.commit()

        with pytest.raises(RuntimeError, match="conflicting marker"):
            adopt_verified_demo_business(session)

        unchanged = session.get(Business, VERIFIED_DEMO_BUSINESS_ID)
        assert unchanged is not None
        assert unchanged.name == "Existing Business"
        assert unchanged.settings == original_settings
    finally:
        _close_test_session(connection, session)


def test_new_seed_uses_configured_name_and_generic_agent_instructions():
    connection, session = _new_test_session()
    try:
        business = ensure_demo_business(session)
        agent = session.scalar(select(Agent).where(Agent.business_id == business.id))

        assert business.name == get_settings().demo_business_name
        assert agent is not None
        assert "ABC Dental Clinic" not in agent.system_instructions
        assert "You represent the business." in agent.system_instructions
    finally:
        _close_test_session(connection, session)
