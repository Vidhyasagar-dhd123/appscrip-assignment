from datetime import datetime
from typing import Any, Literal
import uuid
from pydantic import BaseModel, ConfigDict, Field

DeviceCategory = Literal[
    "temperature_sensor",
    "humidity_sensor",
    "door_sensor",
    "gps_tracker",
    "refrigeration_controller",
    "power_monitor",
    "gateway",
]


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


class DeviceCreate(BaseModel):
    device_key: str = Field(min_length=2, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=2, max_length=200)
    category: DeviceCategory
    location_id: uuid.UUID
    expected_interval_seconds: int = Field(default=60, ge=5, le=86400)


class DeviceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    category: DeviceCategory | None = None
    location_id: uuid.UUID | None = None
    expected_interval_seconds: int | None = Field(default=None, ge=5, le=86400)


class DeviceProvisionResponse(BaseModel):
    device: DeviceRead
    device_secret: str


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
