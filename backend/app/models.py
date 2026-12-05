from pydantic import BaseModel, Field
from typing import Any

class TrialRecord(BaseModel):
    registry: str
    registry_id: str
    title: str = ""
    status: str = ""
    sponsor: str = ""
    sponsor_type: str = "unknown"
    conditions: list[str] = Field(default_factory=list)
    interventions: list[dict[str, Any]] = Field(default_factory=list)
    phase: list[str] = Field(default_factory=list)
    study_type: str = ""
    start_date: str | None = None
    completion_date: str | None = None
    first_posted: str | None = None
    last_updated: str | None = None
    country_names: list[str] = Field(default_factory=list)
    source_url: str = ""
    retrieved_at: str = ""
    raw: dict[str, Any] = Field(default_factory=dict)

class SyncSummary(BaseModel):
    registry: str
    found: int
    accepted: int
    rejected: int
    errors: list[str] = Field(default_factory=list)
