from datetime import datetime
from typing import Any, Literal
import uuid
from pydantic import BaseModel, Field, ValidationError


# --- Fixed, strongly-validated payload schemas ---


class TemperatureReadingPayload(BaseModel):
    temperature: float = Field(ge=-100.0, le=100.0)
    unit: Literal["celsius", "fahrenheit"] = "celsius"


class HumidityReadingPayload(BaseModel):
    humidity: float = Field(ge=0.0, le=100.0)


class DoorEventPayload(BaseModel):
    door_id: str | None = Field(default=None, max_length=64)
    is_open: bool | None = None


class FailureEventPayload(BaseModel):
    reason: str | None = Field(default=None, max_length=250)
    code: str | None = Field(default=None, max_length=64)


class BatteryCriticalPayload(BaseModel):
    battery_percent: float = Field(ge=0.0, le=100.0)


class VehicleLocationPayload(BaseModel):
    latitude: float = Field(ge=-90.0, le=90.0)
    longitude: float = Field(ge=-180.0, le=180.0)
    speed_kmh: float | None = Field(default=None, ge=0.0, le=300.0)


class VehicleRouteDeviationPayload(BaseModel):
    latitude: float = Field(ge=-90.0, le=90.0)
    longitude: float = Field(ge=-180.0, le=180.0)
    deviation_meters: float | None = Field(default=None, ge=0.0)


class HeartbeatEventPayload(BaseModel):
    uptime_seconds: int | None = Field(default=None, ge=0)


PAYLOAD_SCHEMAS: dict[str, type[BaseModel]] = {
    "temperature_reading": TemperatureReadingPayload,
    "humidity_reading": HumidityReadingPayload,
    "cargo_door_opened": DoorEventPayload,
    "cargo_door_closed": DoorEventPayload,
    "compressor_failure": FailureEventPayload,
    "power_failure": FailureEventPayload,
    "power_restored": FailureEventPayload,
    "device_battery_critical": BatteryCriticalPayload,
    "vehicle_location_updated": VehicleLocationPayload,
    "vehicle_route_deviation": VehicleRouteDeviationPayload,
    "device_heartbeat": HeartbeatEventPayload,
    "gateway_online": HeartbeatEventPayload,
    "gateway_offline": FailureEventPayload,
}


class EventIngestRequest(BaseModel):
    event_id: uuid.UUID
    device_id: str | None = None
    event_type: str = Field(min_length=1, max_length=100)
    event_timestamp: datetime
    sequence_number: int | None = Field(default=None, ge=0)
    payload: dict[str, Any] = Field(default_factory=dict)


class BatchIngestRequest(BaseModel):
    events: list[dict[str, Any]]


class EventIngestOutcome(BaseModel):
    event_id: uuid.UUID
    device_key: str
    event_type: str
    status: Literal["accepted", "duplicate"]
    received_at: datetime
    stream_id: str | None = None


class BatchItemOutcome(BaseModel):
    index: int
    event_id: str | None = None
    status: Literal["accepted", "duplicate", "rejected"]
    stream_id: str | None = None
    error_code: str | None = None
    error_detail: str | None = None


class BatchIngestResponse(BaseModel):
    total: int
    accepted_count: int
    duplicate_count: int
    rejected_count: int
    outcomes: list[BatchItemOutcome]


class EventHistoryItem(BaseModel):
    id: uuid.UUID
    event_id: uuid.UUID
    device_id: uuid.UUID
    device_key: str
    event_type: str
    event_timestamp: datetime
    received_at: datetime
    sequence_number: int | None = None
    payload: dict[str, Any]


class EventHistoryResponse(BaseModel):
    items: list[EventHistoryItem]
    total: int
    limit: int
    offset: int


def validate_event_payload(event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Validate event_type against the fixed registry and return normalized payload."""
    schema_cls = PAYLOAD_SCHEMAS.get(event_type)
    if schema_cls is None:
        raise ValueError(f"Unsupported event_type '{event_type}'")
    try:
        validated = schema_cls.model_validate(payload)
    except ValidationError as exc:
        raise ValueError(f"Invalid payload for '{event_type}': {exc.errors()[0]['msg']}") from exc
    return validated.model_dump()
