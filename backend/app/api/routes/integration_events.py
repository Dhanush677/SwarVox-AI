from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.integration_auth import get_integration_business
from app.database.session import get_db
from app.events import EventEngine
from app.models import Business
from app.schemas.events import EventIngestResponse, EventRead
from app.schemas.integration_events import IntegrationEventCreate

router = APIRouter(prefix="/integrations/events", tags=["integration events"])


@router.post("", response_model=EventIngestResponse, status_code=status.HTTP_202_ACCEPTED)
def ingest_integration_event(
    payload: IntegrationEventCreate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_integration_business),
) -> EventIngestResponse:
    result = EventEngine(db).ingest(business, payload.to_event())
    return EventIngestResponse(
        event=EventRead.model_validate(result.event),
        duplicate=result.duplicate,
        call_id=result.call_id,
        message=result.message,
    )
