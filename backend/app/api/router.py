from fastapi import APIRouter

from app.api.routes.auth import router as auth_router
from app.api.routes.agents import router as agents_router
from app.api.routes.business import router as business_router
from app.api.routes.calls import router as calls_router
from app.api.routes.events import router as events_router
from app.api.routes.integration_credentials import router as integration_credentials_router
from app.api.routes.integration_events import router as integration_events_router
from app.api.routes.workflows import router as workflows_router
from app.api.routes.voice_assistant import router as voice_assistant_router

api_router = APIRouter()

api_router.include_router(auth_router)
api_router.include_router(agents_router)
api_router.include_router(business_router)
api_router.include_router(events_router)
api_router.include_router(integration_credentials_router)
api_router.include_router(integration_events_router)
api_router.include_router(calls_router)
api_router.include_router(workflows_router)
api_router.include_router(voice_assistant_router)
