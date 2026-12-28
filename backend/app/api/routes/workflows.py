from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_authenticated_business, require_dashboard_csrf
from app.database.session import get_db
from app.models import Agent, Business, Workflow
from app.schemas.workflows import WorkflowCreate, WorkflowEnabledUpdate, WorkflowRead

router = APIRouter(prefix="/workflows", tags=["workflows"])


@router.get("", response_model=list[WorkflowRead])
def list_workflows(
    db: Session = Depends(get_db),
    business: Business = Depends(get_authenticated_business),
) -> list[Workflow]:
    return list(
        db.scalars(
            select(Workflow)
            .where(
                Workflow.business_id == business.id,
                Workflow.deleted_at.is_(None),
            )
            .order_by(Workflow.created_at.asc())
        )
    )


@router.post("", response_model=WorkflowRead, status_code=status.HTTP_201_CREATED)
def create_workflow(
    payload: WorkflowCreate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_authenticated_business),
    _csrf: None = Depends(require_dashboard_csrf),
) -> Workflow:
    if payload.agent_id is not None:
        agent = db.scalar(
            select(Agent).where(
                Agent.id == payload.agent_id,
                Agent.business_id == business.id,
                Agent.is_active.is_(True),
                Agent.deleted_at.is_(None),
            )
        )
        if agent is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Agent not found",
            )

    workflow = Workflow(business_id=business.id, **payload.model_dump())
    db.add(workflow)
    db.commit()
    db.refresh(workflow)
    return workflow


@router.patch("/{workflow_id}/enabled", response_model=WorkflowRead)
def update_workflow_enabled(
    workflow_id: UUID,
    payload: WorkflowEnabledUpdate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_authenticated_business),
    _csrf: None = Depends(require_dashboard_csrf),
) -> Workflow:
    workflow = db.scalar(
        select(Workflow).where(
            Workflow.id == workflow_id,
            Workflow.business_id == business.id,
            Workflow.deleted_at.is_(None),
        )
    )

    if workflow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow not found",
        )

    workflow.enabled = payload.enabled
    db.commit()
    db.refresh(workflow)

    return workflow
