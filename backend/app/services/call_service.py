from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import build_intro_message
from app.core.config import get_settings
from app.models import Agent, Business, Call, CallDirection, CallEvent, CallStatus, Customer, Event, Workflow
from app.telephony import CallRequest, CallResult, MockTelephonyProvider, TelephonyProvider


class CallService:
    def __init__(self, db: Session, provider: TelephonyProvider | None = None):
        self.db = db
        self.settings = get_settings()
        self.provider = provider or MockTelephonyProvider()

    def prepare_outbound_call(
        self, event: Event, workflow: Workflow, customer: Customer, business: Business
    ) -> Call:
        """Persist a placeholder call after validating all related records."""
        business_id = business.id
        if (
            business_id is None
            or business.deleted_at is not None
            or event.id is None
            or event.business_id != business_id
            or event.deleted_at is not None
            or customer.id is None
            or customer.business_id != business_id
            or customer.deleted_at is not None
            or workflow.id is None
            or workflow.business_id != business_id
            or workflow.deleted_at is not None
            or event.workflow_id != workflow.id
        ):
            raise ValueError("Outbound call records must belong to the same active business")

        persisted_business = self.db.scalar(
            select(Business).where(
                Business.id == business_id,
                Business.deleted_at.is_(None),
            )
        )
        persisted_event = self.db.scalar(
            select(Event).where(
                Event.id == event.id,
                Event.business_id == business_id,
                Event.deleted_at.is_(None),
            )
        )
        persisted_workflow = self.db.scalar(
            select(Workflow).where(
                Workflow.id == workflow.id,
                Workflow.business_id == business_id,
                Workflow.deleted_at.is_(None),
            )
        )
        persisted_customer = self.db.scalar(
            select(Customer).where(
                Customer.id == customer.id,
                Customer.business_id == business_id,
                Customer.deleted_at.is_(None),
            )
        )
        if any(
            record is None
            for record in (persisted_business, persisted_event, persisted_workflow, persisted_customer)
        ):
            raise ValueError("Outbound call records must belong to the same active business")

        if workflow.agent_id is not None:
            agent = self.db.scalar(
                select(Agent).where(
                    Agent.id == workflow.agent_id,
                    Agent.business_id == business_id,
                    Agent.is_active.is_(True),
                    Agent.deleted_at.is_(None),
                )
            )
            if agent is None:
                raise ValueError("Outbound call agent must belong to the same active business")

        call = Call(
            business_id=business_id,
            customer_id=customer.id,
            event_id=event.id,
            agent_id=workflow.agent_id,
            direction=CallDirection.OUTBOUND,
            status=CallStatus.INITIATED,
            provider=self.provider.name,
            from_number=self.settings.default_caller_id,
            to_number=customer.phone,
            intent=workflow.config.get("objective"),
            usage_metrics={
                "telephony_seconds": 0,
                "llm_tokens": 0,
                "stt_seconds": 0,
                "tts_characters": 0,
                "estimated_cost": 0,
            },
        )
        self.db.add(call)
        self.db.flush()

        return call

    def invoke_provider(
        self, event: Event, workflow: Workflow, customer: Customer, business: Business, call: Call
    ) -> CallResult:
        intro_message = build_intro_message(
            event,
            business.name,
            workflow.config.get("objective"),
        )
        return self.provider.make_call(
            CallRequest(
                business_id=event.business_id,
                call_id=call.id,
                to_number=customer.phone,
                from_number=self.settings.default_caller_id,
                intro_message=intro_message,
                correlation_id=event.correlation_id,
            )
        )

    def record_provider_result(self, call: Call, event: Event, result: CallResult) -> Call:
        call.provider_call_id = result.provider_call_id
        call.status = CallStatus(result.status)
        call.transcript = result.transcript
        call.summary = result.summary
        call.duration_seconds = result.duration_seconds
        call.outcome = result.outcome
        call.usage_metrics = {
            **call.usage_metrics,
            "telephony_seconds": result.duration_seconds,
            "estimated_cost": 0,
        }
        self.db.add(
            CallEvent(
                call_id=call.id,
                event_type="mock.call.completed",
                payload={
                    "provider_call_id": result.provider_call_id,
                    "correlation_id": event.correlation_id,
                    "outcome": result.outcome,
                },
            )
        )
        self.db.flush()
        return call

    def start_outbound_call(self, event: Event, workflow: Workflow, customer: Customer, business: Business) -> Call:
        """Create and execute an outbound call in the caller's transaction."""
        call = self.prepare_outbound_call(event, workflow, customer, business)
        result = self.invoke_provider(event, workflow, customer, business, call)
        return self.record_provider_result(call, event, result)
