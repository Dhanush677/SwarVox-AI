import logging

import httpx
import pytest


def _install_provider_mock(monkeypatch, voice_assistant, handler):
    class FakeAsyncClient:
        def __init__(self, **kwargs):
            self.timeout = kwargs.get("timeout")

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, url, **kwargs):
            return await handler(url, kwargs)

    monkeypatch.setattr(voice_assistant.httpx, "AsyncClient", FakeAsyncClient)


def test_voice_assistant_requires_authentication(client):
    response = client.post(
        "/api/v1/voice-assistant/chat",
        json={"messages": [{"role": "user", "content": "Hello"}]},
    )
    assert response.status_code == 401


def test_voice_assistant_requires_csrf(authenticated_client):
    client, _user, _business, _headers = authenticated_client
    response = client.post(
        "/api/v1/voice-assistant/chat",
        json={"messages": [{"role": "user", "content": "Hello"}]},
    )
    assert response.status_code == 403


def test_voice_assistant_reports_missing_gemini_key(authenticated_client, monkeypatch):
    from app.core.config import get_settings

    client, _user, _business, headers = authenticated_client
    monkeypatch.setattr(get_settings(), "gemini_api_key", None)
    response = client.post(
        "/api/v1/voice-assistant/chat",
        headers=headers,
        json={"messages": [{"role": "user", "content": "Hello"}]},
    )
    assert response.status_code == 503
    assert "GEMINI_API_KEY" in response.json()["detail"]
    assert "OPENAI_API_KEY" not in response.json()["detail"]


def test_settings_recognize_gemini_environment_names(monkeypatch):
    from app.core.config import Settings

    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test-model")
    settings = Settings(_env_file=None)
    assert settings.gemini_api_key == "test-gemini-key"
    assert settings.gemini_model == "gemini-test-model"


def test_gemini_success_maps_history_and_keeps_key_out_of_url(authenticated_client, monkeypatch):
    from app.api.routes import voice_assistant
    from app.core.config import get_settings

    client, _user, _business, headers = authenticated_client
    secret = "gemini-secret-test-value"
    settings = get_settings()
    monkeypatch.setattr(settings, "gemini_api_key", secret)
    monkeypatch.setattr(settings, "gemini_model", "test-gemini-model")
    assert not hasattr(settings, "openai_api_key")
    captured = {}

    async def provider(url, kwargs):
        captured.update(url=url, **kwargs)
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"candidates": [{"content": {"parts": [{"text": "Hello from Gemini."}]}}]},
        )

    _install_provider_mock(monkeypatch, voice_assistant, provider)
    response = client.post(
        "/api/v1/voice-assistant/chat",
        headers=headers,
        json={"messages": [
            {"role": "user", "content": "What can SwarVox do?"},
            {"role": "assistant", "content": "It helps automate business voice workflows."},
            {"role": "user", "content": "Tell me more."},
        ]},
    )

    assert response.status_code == 200
    assert response.json() == {"reply": "Hello from Gemini."}
    assert captured["url"] == "https://generativelanguage.googleapis.com/v1beta/models/test-gemini-model:generateContent"
    assert captured["headers"]["x-goog-api-key"] == secret
    assert secret not in captured["url"]
    payload = captured["json"]
    assert payload["contents"] == [
        {"role": "user", "parts": [{"text": "What can SwarVox do?"}]},
        {"role": "model", "parts": [{"text": "It helps automate business voice workflows."}]},
        {"role": "user", "parts": [{"text": "Tell me more."}]},
    ]
    assert "SwarVox AI Demo Assistant" in payload["systemInstruction"]["parts"][0]["text"]
    assert "Telugu-English" in payload["systemInstruction"]["parts"][0]["text"]


@pytest.mark.parametrize(
    ("provider_status", "provider_error", "expected_category", "expected_message"),
    [
        (400, {"code": 400, "status": "INVALID_ARGUMENT", "message": "Invalid request"}, "provider_error", "returned an error"),
        (401, {"code": 401, "status": "UNAUTHENTICATED", "message": "Invalid API key"}, "authentication", "authentication failed"),
        (429, {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "Quota exceeded for this project"}, "quota", "quota is exhausted"),
        (429, {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "Rate limit exceeded"}, "rate_limit", "rate limiting"),
        (500, {"code": 500, "status": "INTERNAL", "message": "Provider failure"}, "provider_error", "returned an error"),
    ],
)
def test_gemini_provider_errors_are_safe(
    authenticated_client, monkeypatch, caplog,
    provider_status, provider_error, expected_category, expected_message,
):
    from app.api.routes import voice_assistant
    from app.core.config import get_settings

    client, _user, _business, headers = authenticated_client
    secret = "gemini-secret-test-value"
    monkeypatch.setattr(get_settings(), "gemini_api_key", secret)

    async def provider(url, _kwargs):
        return httpx.Response(
            provider_status,
            request=httpx.Request("POST", url),
            json={"error": {
                **provider_error,
                "message": f"{provider_error['message']}; api_key={secret}; Authorization: Bearer {secret}",
            }},
        )

    _install_provider_mock(monkeypatch, voice_assistant, provider)
    caplog.set_level(logging.WARNING, logger=voice_assistant.__name__)
    response = client.post(
        "/api/v1/voice-assistant/chat",
        headers=headers,
        json={"messages": [{"role": "user", "content": "Hello"}]},
    )

    assert response.status_code == 502
    assert response.json()["detail"]["category"] == expected_category
    assert expected_message in response.json()["detail"]["message"]
    assert secret not in response.text
    assert "Bearer" not in response.text
    assert secret not in caplog.text
    assert "Authorization" not in caplog.text
    assert str(provider_error["code"]) in caplog.text
    assert provider_error["status"] in caplog.text


@pytest.mark.parametrize("failure", [httpx.TimeoutException("provider timeout"), httpx.ConnectError("connection failed")])
def test_gemini_timeout_and_network_errors_are_safe(authenticated_client, monkeypatch, caplog, failure):
    from app.api.routes import voice_assistant
    from app.core.config import get_settings

    client, _user, _business, headers = authenticated_client
    secret = "gemini-secret-test-value"
    monkeypatch.setattr(get_settings(), "gemini_api_key", secret)

    async def provider(_url, _kwargs):
        raise failure

    _install_provider_mock(monkeypatch, voice_assistant, provider)
    caplog.set_level(logging.WARNING, logger=voice_assistant.__name__)
    response = client.post(
        "/api/v1/voice-assistant/chat",
        headers=headers,
        json={"messages": [{"role": "user", "content": "Hello"}]},
    )
    assert response.status_code == 502
    assert response.json()["detail"]["category"] == "provider_error"
    assert secret not in response.text
    assert secret not in caplog.text
    assert "provider timeout" not in response.text
    assert "connection failed" not in response.text


@pytest.mark.parametrize("payload", [{}, {"candidates": []}, {"candidates": [{"content": {"parts": []}}]}, {"candidates": "invalid"}])
def test_gemini_empty_or_malformed_responses_are_safe(authenticated_client, monkeypatch, payload):
    from app.api.routes import voice_assistant
    from app.core.config import get_settings

    client, _user, _business, headers = authenticated_client
    secret = "gemini-secret-test-value"
    monkeypatch.setattr(get_settings(), "gemini_api_key", secret)

    async def provider(url, _kwargs):
        return httpx.Response(200, request=httpx.Request("POST", url), json=payload)

    _install_provider_mock(monkeypatch, voice_assistant, provider)
    response = client.post(
        "/api/v1/voice-assistant/chat",
        headers=headers,
        json={"messages": [{"role": "user", "content": "Hello"}]},
    )
    assert response.status_code == 502
    assert response.json()["detail"]["category"] == "provider_error"
    assert "unreadable response" in response.json()["detail"]["message"]
    assert secret not in response.text


def test_voice_assistant_limits_history_and_message_size(authenticated_client):
    client, _user, _business, headers = authenticated_client
    too_many = client.post(
        "/api/v1/voice-assistant/chat", headers=headers,
        json={"messages": [{"role": "user", "content": "hi"}] * 21},
    )
    too_long = client.post(
        "/api/v1/voice-assistant/chat", headers=headers,
        json={"messages": [{"role": "user", "content": "x" * 4001}]},
    )
    assert too_many.status_code == 422
    assert too_long.status_code == 422
