from urllib.parse import urlsplit

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.session import get_db
from app.models import Business, User
from app.services.auth import validate_session, verify_csrf_token
from app.services.bootstrap import ensure_demo_business


def get_demo_business(db: Session = Depends(get_db)) -> Business:
    """Resolve the demo tenant for explicit internal/demo uses only."""
    return ensure_demo_business(db)


def require_allowed_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    settings = get_settings()
    if not origin or origin == "null" or origin not in settings.cors_origins:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Request origin is not allowed",
        )

    try:
        parsed = urlsplit(origin)
        hostname = parsed.hostname
        parsed.port  # Accessing port validates its numeric syntax and range.
        has_credentials = parsed.username is not None or parsed.password is not None
    except ValueError:
        has_credentials = True
        hostname = None
        parsed = None
    if (
        parsed is None
        or parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or not hostname
        or parsed.netloc.endswith(":")
        or has_credentials
        or parsed.path
        or parsed.query
        or parsed.fragment
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Request origin is not allowed",
        )


def require_json_content_type(request: Request) -> None:
    content_type = request.headers.get("content-type", "")
    media_type = content_type.split(";", 1)[0].strip().lower()
    if media_type != "application/json":
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Content-Type must be application/json",
        )


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
) -> User:
    token = request.cookies.get(get_settings().session_cookie_name)
    user = validate_session(db, token)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    return user


def get_authenticated_business(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Business:
    """Resolve the active user's existing, non-deleted tenant."""
    business = db.scalar(
        select(Business).where(
            Business.id == user.business_id,
            Business.deleted_at.is_(None),
        )
    )
    if business is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    return business


def require_dashboard_csrf(
    request: Request,
    _user: User = Depends(get_current_user),
    x_csrf_token: str | None = Header(default=None, alias="X-CSRF-Token"),
) -> None:
    """Apply the same origin and session-bound CSRF checks used by logout."""
    require_allowed_origin(request)
    settings = get_settings()
    token = request.cookies.get(settings.session_cookie_name)
    if not verify_csrf_token(token, x_csrf_token, settings.csrf_signing_secret):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid CSRF token",
        )
