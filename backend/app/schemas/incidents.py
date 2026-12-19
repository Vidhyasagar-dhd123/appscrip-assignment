from datetime import datetime
from typing import Any
import uuid
from pydantic import BaseModel, ConfigDict


class IncidentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    device_id: uuid.UUID
    device_key: str | None = None
    location_name: str | None = None
    rule_id: uuid.UUID | None = None
    rule_version: int | None = None
    title: str
    severity: str
    status: str
    assignee_operator_id: uuid.UUID | None = None
    assignee_team: str | None = None
    triggered_at: datetime
    updated_at: datetime
    acknowledged_at: datetime | None = None
    acknowledged_by_id: uuid.UUID | None = None
    resolved_at: datetime | None = None
    resolved_by_id: uuid.UUID | None = None
    resolution_note: str | None = None
    occurrence_count: int
    latest_event_id: uuid.UUID | None = None
    details: dict[str, Any]


class IncidentListResponse(BaseModel):
    items: list[IncidentRead]
    total: int


class IncidentEvidenceEvent(BaseModel):
    id: uuid.UUID
    event_id: uuid.UUID
    event_type: str
    event_timestamp: datetime
    received_at: datetime
    payload: dict[str, Any]


class IncidentAuditItem(BaseModel):
    id: uuid.UUID
    actor_type: str
    actor_id: str | None = None
    action: str
    occurred_at: datetime
    details: dict[str, Any]


class IncidentDetailResponse(IncidentRead):
    evidence_events: list[IncidentEvidenceEvent] = []
    audit_logs: list[IncidentAuditItem] = []


class IncidentResolveRequest(BaseModel):
    resolution_note: str | None = None


class IncidentAssignRequest(BaseModel):
    assignee_operator_id: uuid.UUID | None = None
    assignee_team: str | None = None
