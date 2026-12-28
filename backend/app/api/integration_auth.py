"""Reusable authentication for future external integration endpoints."""

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.session import get_db
from app.models import Business
from app.services.integration_credentials import verify_integration_key


def require_integration_https(request: Request) -> None:
    # Behind a TLS proxy, configure Uvicorn to trust only that proxy's headers.
    if not get_settings().is_local and request.url.scheme != "https":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="HTTPS required")


def get_integration_business(
    request: Request,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> Business:
    require_integration_https(request)
    parts = authorization.split(" ") if authorization else []
    credential = (
        verify_integration_key(db, parts[1])
        if len(parts) == 2 and parts[0].lower() == "bearer"
        else None
    )
    business = None
    if credential is not None:
        business = db.scalar(
            select(Business).where(
                Business.id == credential.business_id, Business.deleted_at.is_(None)
            )
        )
    if business is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid integration credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return business
