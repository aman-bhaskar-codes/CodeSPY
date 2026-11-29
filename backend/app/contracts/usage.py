"""The usage ledger's wire shapes (BIZ-0): one metered fact, and a summary over a range."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

Source = Literal[
    "agent_model",
    "agent_sandbox",
    "agent_terminal",
    "investigation_model",
    "embedding",
    "analysis_job",
]
Unit = Literal["tokens", "seconds", "gb_seconds", "jobs"]
GroupBy = Literal["day", "meter", "principal", "session"]


class UsageEventV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: UUID
    source: Source
    source_id: str = Field(max_length=200)
    meter: str = Field(pattern=r"^[a-z0-9_]{1,60}$")
    quantity: int = Field(ge=0)
    unit: Unit
    cost_micros: int = Field(ge=0)
    principal_id: UUID | None = None
    repository_id: UUID | None = None
    session_id: UUID | None = None
    model_id: str | None = None
    occurred_at: datetime


class UsageGroupV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str
    meter: str | None = None
    quantity: int = Field(ge=0)
    cost_micros: int = Field(ge=0)
    events: int = Field(ge=0)


class UsageSummaryV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    start: datetime
    end: datetime
    group_by: GroupBy
    total_cost_micros: int = Field(ge=0)
    groups: list[UsageGroupV1]
