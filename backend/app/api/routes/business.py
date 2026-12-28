from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_authenticated_business, require_dashboard_csrf
from app.database.session import get_db
from app.models import Business
from app.schemas.business import BusinessProfileRead, BusinessProfileUpdate

router = APIRouter(prefix="/business/profile", tags=["business"])


@router.get("", response_model=BusinessProfileRead)
def read_business_profile(
    business: Business = Depends(get_authenticated_business),
) -> Business:
    return business


@router.patch("", response_model=BusinessProfileRead)
def update_business_profile(
    payload: BusinessProfileUpdate,
    db: Session = Depends(get_db),
    business: Business = Depends(get_authenticated_business),
    _csrf: None = Depends(require_dashboard_csrf),
) -> Business:
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(business, field, value)

    db.commit()
    db.refresh(business)
    return business
