import re
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator


_EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=254)
    password: SecretStr = Field(min_length=1, max_length=1024)

    @field_validator("email")
    @classmethod
    def validate_email_shape(cls, value: str) -> str:
        value = value.strip()
        if not value.isascii() or not _EMAIL_PATTERN.fullmatch(value):
            raise ValueError("A valid email address is required")
        return value


class AuthenticatedUserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    business_id: UUID
    email: str
    full_name: str
    role: str


class AuthResponse(BaseModel):
    user: AuthenticatedUserRead
    csrf_token: str
