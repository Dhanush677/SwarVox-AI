import logging
import re
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.api.deps import get_current_user, require_dashboard_csrf
from app.core.config import get_settings
from app.models import User

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/voice-assistant", tags=["voice-assistant"])

_SECRET_PATTERNS = (
    re.compile(r"(?i)authorization\s*:\s*[^\s,;]+(?:\s+[^\s,;]+)?"),
    re.compile(r"(?i)bearer\s+\S+"),
    re.compile(r"(?i)(?:api[_ -]?key|access[_ -]?token|client[_ -]?secret)\s*[:=]\s*[^\s,;]+"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{8,}\b"),
)


def _safe_provider_diagnostic(response: httpx.Response, api_key: str) -> tuple[str, str, str]:
    """Extract short provider diagnostics while redacting credentials and control chars."""
    code = "unknown"
    error_type = "unknown"
    message = "Provider returned an error without a readable diagnostic."
    try:
        error = response.json().get("error", {})
        if isinstance(error, dict):
            for field, fallback in (("code", "unknown"), ("type", "unknown")):
                raw_value = error.get(field)
                if field == "type" and raw_value is None:
                    raw_value = error.get("status")
                if isinstance(raw_value, (str, int)):
                    candidate = str(raw_value)
                    safe_value = candidate if re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", candidate) else fallback
                    if api_key and api_key.casefold() in safe_value.casefold():
                        safe_value = "redacted"
                    if field == "code":
                        code = safe_value
                    else:
                        error_type = safe_value
            raw_message = error.get("message")
            if isinstance(raw_message, str) and raw_message.strip():
                message = raw_message
    except (ValueError, AttributeError, TypeError):
        pass

    message = " ".join(message.split())[:500]
    if api_key:
        message = re.sub(re.escape(api_key), "[REDACTED]", message, flags=re.IGNORECASE)
    for pattern in _SECRET_PATTERNS:
        message = pattern.sub("[REDACTED]", message)
    return code, error_type, message[:300]


def _provider_error_category(status_code: int, code: str, error_type: str, message: str) -> tuple[str, str]:
    if status_code in {401, 403}:
        return "authentication", "AI provider authentication failed. Check the backend API key configuration."
    if status_code == 429:
        detail = f"{code} {error_type} {message}".casefold()
        category = "quota" if "quota" in detail or "billing" in detail else "rate_limit"
        if category == "quota":
            return category, "The AI provider quota is exhausted. Check the provider account's billing and usage limits."
        return category, "The AI provider is rate limiting requests. Wait a moment and try again."
    return "provider_error", "The AI provider returned an error. Please try again later."


class ChatMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1, max_length=4000)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=20)


@router.post("/chat", dependencies=[Depends(require_dashboard_csrf)])
async def chat(
    body: ChatRequest,
    _user: User = Depends(get_current_user),
) -> dict[str, str]:
    settings = get_settings()
    if not settings.gemini_api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Voice assistant AI is not configured. Add GEMINI_API_KEY to the backend environment.",
        )

    messages = [{"role": item.role, "content": item.content.strip()} for item in body.messages]
    if not messages[-1]["content"] or messages[-1]["role"] != "user":
        raise HTTPException(status_code=422, detail="The latest message must be a non-empty user message.")

    system_prompt = (
        "You are SwarVox AI Demo Assistant, a friendly, concise conversational AI. "
        "Explain SwarVox as a business-focused AI voice automation platform, including lead follow-ups, "
        "lead qualification, appointment scheduling, workflows, and call-result tracking. "
        "Use English or Telugu-English as appropriate. Identify yourself as an AI assistant when asked. "
        "This is a browser voice demo: never claim to place or have placed a real phone call. "
        "Do not claim to access customer records or invent business data; say when information is unavailable."
    )
    try:
        gemini_contents = [
            {
                "role": "model" if item["role"] == "assistant" else "user",
                "parts": [{"text": item["content"]}],
            }
            for item in messages
        ]
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{quote(settings.gemini_model, safe='-._')}:generateContent",
                headers={
                    "x-goog-api-key": settings.gemini_api_key,
                    "Content-Type": "application/json",
                },
                json={
                    "systemInstruction": {"parts": [{"text": system_prompt}]},
                    "contents": gemini_contents,
                    "generationConfig": {"maxOutputTokens": 350, "temperature": 0.6},
                },
            )
            if response.is_error:
                code, error_type, diagnostic = _safe_provider_diagnostic(response, settings.gemini_api_key)
                category, public_message = _provider_error_category(
                    response.status_code, code, error_type, diagnostic
                )
                logger.warning(
                    "Voice assistant provider error status=%s category=%s code=%s type=%s diagnostic=%s",
                    response.status_code,
                    category,
                    code,
                    error_type,
                    diagnostic,
                )
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail={"category": category, "message": public_message},
                )
            provider_body = response.json()
            if not isinstance(provider_body, dict):
                raise ValueError("Unexpected Gemini response")
            candidates = provider_body.get("candidates")
            candidate = candidates[0] if isinstance(candidates, list) and candidates else None
            content = candidate.get("content") if isinstance(candidate, dict) else None
            parts = content.get("parts", []) if isinstance(content, dict) else []
            answer = "".join(
                part["text"]
                for part in parts
                if isinstance(part, dict) and isinstance(part.get("text"), str)
            ).strip() if isinstance(parts, list) else ""
            if not answer:
                raise ValueError("Empty provider response")
            return {"reply": answer}
    except HTTPException:
        raise
    except httpx.HTTPError as exc:
        logger.warning(
            "Voice assistant provider request failed error_type=%s",
            type(exc).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"category": "provider_error", "message": "The AI provider could not be reached. Please try again later."},
        ) from None
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        logger.warning("Voice assistant provider response could not be parsed")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"category": "provider_error", "message": "The AI provider returned an unreadable response. Please try again later."},
        ) from None
