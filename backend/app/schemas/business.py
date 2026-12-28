from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class BusinessProfileRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    timezone: str
    phone_number: str | None
    settings: dict[str, Any]


class BusinessProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    phone_number: str | None = Field(default=None, min_length=7, max_length=32)

    @field_validator("name", "timezone", "phone_number")
    @classmethod
    def strip_profile_values(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Value must not be blank")
        return value

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str | None) -> str | None:
        if value is None:
            return value
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Timezone must be a valid IANA timezone") from exc
        return value

    @model_validator(mode="after")
    def validate_requested_fields(self) -> "BusinessProfileUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one profile field must be provided")
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("Business name cannot be null")
        if "timezone" in self.model_fields_set and self.timezone is None:
            raise ValueError("Timezone cannot be null")
        return self
