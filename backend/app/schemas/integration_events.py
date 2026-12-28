import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.events import CustomerPayload, EventCreate


class IntegrationCustomerPayload(CustomerPayload):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class IntegrationEventCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    event_type: Literal["lead.created", "appointment.created"]
    customer: IntegrationCustomerPayload
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=255)
    data: dict[str, Any] = Field(default_factory=dict)

    @field_validator("idempotency_key")
    @classmethod
    def validate_idempotency_key(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("Idempotency key must not be blank")
        return value

    @field_validator("data")
    @classmethod
    def validate_json_data(cls, value: dict[str, Any]) -> dict[str, Any]:
        try:
            json.dumps(value, allow_nan=False)
        except (ValueError, TypeError) as exc:
            raise ValueError("Data must contain valid JSON values") from exc
        return value

    def to_event(self) -> EventCreate:
        return EventCreate(
            event_type=self.event_type,
            customer=self.customer,
            idempotency_key=self.idempotency_key,
            payload=self.data,
            source="integration",
        )
