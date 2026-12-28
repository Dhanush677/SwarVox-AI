from datetime import timedelta

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session as DbSession

from app.api.deps import (
    get_current_user,
    require_allowed_origin,
    require_json_content_type,
)
from app.core.config import get_settings
from app.database.session import get_db
from app.models import User
from app.schemas.auth import AuthResponse, AuthenticatedUserRead, LoginRequest
from app.services.auth import (
    create_csrf_token,
    create_session,
    revoke_session,
    validate_session,
    verify_csrf_token,
    verify_password,
)
from app.services.login_rate_limiter import LoginRateLimiter


router = APIRouter(prefix="/auth", tags=["auth"])
_DUMMY_PASSWORD_HASH = (
    "$argon2id$v=19$m=65536,t=3,p=4$MIIRqgvgQbgj220jfp0MPA$"
    "YfwJSVjtjSU0zzV/P3S9nnQ/USre2wvJMjfCIjrTQbg"
)
_settings = get_settings()
_login_rate_limiter = LoginRateLimiter(
    window_seconds=_settings.login_rate_limit_window_seconds,
    threshold=_settings.login_rate_limit_threshold,
    max_entries=_settings.login_rate_limit_max_entries,
)


def _safe_user(user: User) -> AuthenticatedUserRead:
    return AuthenticatedUserRead.model_validate(user)


@router.post(
    "/login",
    response_model=AuthResponse,
    dependencies=[Depends(require_allowed_origin), Depends(require_json_content_type)],
)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: DbSession = Depends(get_db),
) -> AuthResponse:
    normalized_email = payload.email.strip().casefold()
    client_ip = request.client.host if request.client is not None else "unknown"
    if not _login_rate_limiter.allow_attempt(client_ip, normalized_email):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please try again later.",
        )

    candidates = list(
        db.scalars(
            select(User).where(
                func.lower(User.email) == normalized_email,
                User.deleted_at.is_(None),
            )
        )
    )
    password = payload.password.get_secret_value()
    user = candidates[0] if len(candidates) == 1 else None
    if user is None or not user.is_active or user.hashed_password is None:
        # This fixed Argon2id hash provides comparable work for absent/ineligible accounts.
        verify_password(password, _DUMMY_PASSWORD_HASH)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    if not verify_password(password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    settings = get_settings()
    try:
        session_token = create_session(
            db,
            user,
            expires_in=timedelta(seconds=settings.session_lifetime_seconds),
        )
        auth_response = AuthResponse(
            user=_safe_user(user),
            csrf_token=create_csrf_token(session_token, settings.csrf_signing_secret),
        )
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to complete login",
        ) from exc

    response.set_cookie(
        key=settings.session_cookie_name,
        value=session_token,
        max_age=settings.session_lifetime_seconds,
        path=settings.session_cookie_path,
        secure=settings.session_cookie_secure,
        httponly=True,
        samesite=settings.session_cookie_samesite,
    )
    return auth_response


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_allowed_origin)],
)
def logout(
    request: Request,
    response: Response,
    user: User = Depends(get_current_user),
    db: DbSession = Depends(get_db),
    x_csrf_token: str | None = Header(default=None, alias="X-CSRF-Token"),
) -> None:
    del user  # Authentication is enforced by the dependency.
    settings = get_settings()
    session_token = request.cookies.get(settings.session_cookie_name)
    if not verify_csrf_token(
        session_token,
        x_csrf_token,
        settings.csrf_signing_secret,
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid CSRF token",
        )

    try:
        revoke_session(db, session_token)
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to complete logout",
        ) from exc

    response.delete_cookie(
        key=settings.session_cookie_name,
        path=settings.session_cookie_path,
        secure=settings.session_cookie_secure,
        httponly=True,
        samesite=settings.session_cookie_samesite,
    )


@router.get("/me", response_model=AuthResponse)
def read_current_user(
    request: Request,
    user: User = Depends(get_current_user),
) -> AuthResponse:
    settings = get_settings()
    session_token = request.cookies.get(settings.session_cookie_name)
    # The dependency has already validated this token; keep a defensive guard here.
    if session_token is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    return AuthResponse(
        user=_safe_user(user),
        csrf_token=create_csrf_token(session_token, settings.csrf_signing_secret),
    )
