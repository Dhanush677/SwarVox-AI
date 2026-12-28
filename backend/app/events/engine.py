import hashlib
import hmac
import json
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Business, Call, CallStatus, Customer, Event, EventStatus
from app.schemas.events import EventCreate
from app.services.call_service import CallService
from app.workflows import WorkflowEngine

PROVIDER_FAILURE_REASON = "Provider invocation failed."


@dataclass(frozen=True)
class EventIngestResult:
    event: Event
    duplicate: bool
    call_id: uuid.UUID | None
    message: str


class EventEngine:
    def __init__(self, db: Session):
        self.db = db
        self.settings = get_settings()
        self.workflow_engine = WorkflowEngine(db)
        self.call_service = CallService(db)

    def verify_signature(self, raw_body: bytes, signature: str | None) -> bool:
        if not signature:
            return False
        digest = hmac.new(self.settings.webhook_secret.encode(), raw_body, hashlib.sha256).hexdigest()
        expected = f"sha256={digest}"
        return hmac.compare_digest(expected, signature)

    def ingest(self, business: Business, payload: EventCreate) -> EventIngestResult:
        idempotency_key = payload.idempotency_key or self._make_idempotency_key(payload)
        existing = self.db.scalar(
            select(Event).where(Event.business_id == business.id, Event.idempotency_key == idempotency_key)
        )
        if existing:
            call_id = self._existing_call_id(existing)
            return EventIngestResult(existing, True, call_id, "Duplicate event ignored; existing result returned.")

        event = Event(
            business_id=business.id,
            event_type=payload.event_type,
            source=payload.source,
            external_event_id=payload.external_event_id,
            idempotency_key=idempotency_key,
            customer_payload=payload.customer.model_dump(),
            payload=payload.payload,
            status=EventStatus.RECEIVED,
            correlation_id=uuid.uuid4().hex,
        )
        self.db.add(event)

        try:
            self.db.flush()
        except IntegrityError:
            self.db.rollback()
            existing = self.db.scalar(
                select(Event).where(Event.business_id == business.id, Event.idempotency_key == idempotency_key)
            )
            if existing:
                return EventIngestResult(existing, True, self._existing_call_id(existing), "Duplicate event ignored.")
            raise

        event.status = EventStatus.VALIDATED
        workflow = self.workflow_engine.find_workflow(event)
        if not workflow:
            event.status = EventStatus.COMPLETED
            self.db.commit()
            self.db.refresh(event)
            return EventIngestResult(event, False, None, "Event stored; no enabled workflow matched.")

        event.workflow_id = workflow.id
        event.status = EventStatus.QUEUED
        customer = self._upsert_customer(business, payload)

        if workflow.action == "outbound_call" and workflow.timing == "immediate":
            event.status = EventStatus.CALLING
            call = self.call_service.prepare_outbound_call(event, workflow, customer, business)
            event_id = event.id
            call_id = call.id
            business_id = business.id

            # Make the event, customer, workflow association, and placeholder call
            # durable before crossing the provider boundary.
            self.db.commit()

            try:
                result = self.call_service.invoke_provider(event, workflow, customer, business, call)
            except Exception:
                failure_persisted = self._persist_provider_failure(event_id, call_id, business_id)
                # Keep the HTTP 500 behavior while preventing exception text that
                # may contain credentials or customer data from escaping/logging.
                if not failure_persisted:
                    raise RuntimeError(
                        "Provider invocation failed; failure state could not be saved."
                    ) from None
                raise RuntimeError(PROVIDER_FAILURE_REASON) from None

            try:
                self.call_service.record_provider_result(call, event, result)
                event.status = EventStatus.COMPLETED
                # A failure here is intentionally not recorded as a provider
                # failure: the provider may already have initiated the call.
                self.db.commit()
            except Exception:
                self.db.rollback()
                raise RuntimeError(
                    "Provider result could not be saved; outcome is indeterminate."
                ) from None
            self.db.refresh(event)
            return EventIngestResult(event, False, call.id, "Event processed and outbound call completed.")

        self.db.commit()
        self.db.refresh(event)
        return EventIngestResult(event, False, None, "Event queued for scheduled processing.")

    def _persist_provider_failure(self, event_id, call_id, business_id) -> bool:
        """Persist a safe failure state without retaining a failed transaction."""
        self.db.rollback()
        try:
            event = self.db.scalar(
                select(Event).where(Event.id == event_id, Event.business_id == business_id)
            )
            call = self.db.scalar(
                select(Call).where(
                    Call.id == call_id,
                    Call.event_id == event_id,
                    Call.business_id == business_id,
                )
            )
            if event is None or call is None:
                self.db.rollback()
                return False

            event.status = EventStatus.FAILED
            call.status = CallStatus.FAILED
            call.failure_reason = PROVIDER_FAILURE_REASON[:200]
            self.db.commit()
            return True
        except Exception:
            # Do not replace the provider error with a secondary persistence error.
            self.db.rollback()
            return False

    def _upsert_customer(self, business: Business, payload: EventCreate) -> Customer:
        customer = self.db.scalar(
            select(Customer).where(Customer.business_id == business.id, Customer.phone == payload.customer.phone)
        )
        if customer:
            customer.name = payload.customer.name
            customer.email = payload.customer.email or customer.email
            return customer

        customer = Customer(
            business_id=business.id,
            name=payload.customer.name,
            phone=payload.customer.phone,
            email=payload.customer.email,
        )
        self.db.add(customer)
        self.db.flush()
        return customer

    def _existing_call_id(self, event: Event) -> uuid.UUID | None:
        from app.models import Call

        call = self.db.scalar(
            select(Call)
            .where(Call.event_id == event.id, Call.business_id == event.business_id)
            .order_by(Call.created_at.desc())
        )
        return call.id if call else None

    def _make_idempotency_key(self, payload: EventCreate) -> str:
        stable_payload = {
            "event_type": payload.event_type,
            "external_event_id": payload.external_event_id,
            "customer": payload.customer.model_dump(),
            "payload": payload.payload,
        }
        encoded = json.dumps(stable_payload, sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(encoded).hexdigest()
