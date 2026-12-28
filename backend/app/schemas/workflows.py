
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class WorkflowRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    trigger: str
    action: str
    agent_id: UUID | None
    timing: str
    config: dict[str, Any]
    enabled: bool
    created_at: datetime

class WorkflowEnabledUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool

class WorkflowCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    trigger: Literal["lead.created", "appointment.created"]
    action: Literal["outbound_call"]
    agent_id: UUID | None = None
    timing: Literal["immediate"] = "immediate"
    config: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True
