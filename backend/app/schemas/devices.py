from datetime import datetime
from typing import Any
import uuid
from pydantic import BaseModel, ConfigDict


class LocationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    kind: str
    description: str | None = None


class DeviceRead(BaseModel):
    id: uuid.UUID
    device_key: str
    name: str
    category: str
    location_id: uuid.UUID
    location_name: str
    location_kind: str
    status: str
    last_seen_at: datetime | None = None
    expected_interval_seconds: int
    created_at: datetime
    updated_at: datetime


class DeviceListResponse(BaseModel):
    items: list[DeviceRead]
    total: int


class DeviceEventSummary(BaseModel):
    id: uuid.UUID
    event_id: uuid.UUID
    event_type: str
    event_timestamp: datetime
    received_at: datetime
    sequence_number: int | None = None
    payload: dict[str, Any]


class DeviceDetailResponse(DeviceRead):
    recent_events: list[DeviceEventSummary] = []
