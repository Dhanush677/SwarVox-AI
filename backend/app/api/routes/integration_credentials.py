from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_authenticated_business, require_dashboard_csrf
from app.api.integration_auth import require_integration_https
from app.database.session import get_db
from app.models import Business, IntegrationCredential
from app.models.core import now_utc
from app.schemas.integration_credentials import (
    IntegrationCredentialCreate,
    IntegrationCredentialCreated,
    IntegrationCredentialRead,
)
from app.services.integration_credentials import generate_integration_key

router = APIRouter(prefix="/integration-credentials", tags=["integration credentials"])


@router.post("", response_model=IntegrationCredentialCreated, status_code=status.HTTP_201_CREATED)
def create_credential(
    payload: IntegrationCredentialCreate,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    business: Business = Depends(get_authenticated_business),
    _csrf: None = Depends(require_dashboard_csrf),
) -> IntegrationCredentialCreated:
    require_integration_https(request)
    key, prefix, digest = generate_integration_key()
    credential = IntegrationCredential(
        business_id=business.id, name=payload.name, key_prefix=prefix, key_hash=digest
    )
    db.add(credential)
    db.commit()
    db.refresh(credential)
    response.headers["Cache-Control"] = "no-store"
    return IntegrationCredentialCreated(**IntegrationCredentialRead.model_validate(credential).model_dump(), api_key=key)


@router.get("", response_model=list[IntegrationCredentialRead])
def list_credentials(
    request: Request,
    db: Session = Depends(get_db),
    business: Business = Depends(get_authenticated_business),
) -> list[IntegrationCredential]:
    require_integration_https(request)
    return list(db.scalars(
        select(IntegrationCredential)
        .where(IntegrationCredential.business_id == business.id)
        .order_by(IntegrationCredential.created_at.desc())
    ))


@router.delete("/{credential_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_credential(
    credential_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    business: Business = Depends(get_authenticated_business),
    _csrf: None = Depends(require_dashboard_csrf),
) -> Response:
    require_integration_https(request)
    credential = db.scalar(select(IntegrationCredential).where(
        IntegrationCredential.id == credential_id,
        IntegrationCredential.business_id == business.id,
    ).with_for_update())
    if credential is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Credential not found")
    if credential.revoked_at is None:
        credential.revoked_at = now_utc()
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
