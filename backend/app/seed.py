import asyncio
import hashlib
import uuid
from datetime import datetime, timezone
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.database import AsyncSessionLocal
from app.models import (
    Device,
    DeviceCredential,
    Location,
    Operator,
    OperatorRole,
    Organization,
    Rule,
)

SEED_NAMESPACE = uuid.UUID("7f3b9a10-4c2e-4f1a-9b8d-112233445566")


def stable_uuid(key: str) -> uuid.UUID:
    """Return a deterministic UUIDv5 for idempotent seeding."""
    return uuid.uuid5(SEED_NAMESPACE, key)


def hash_secret(raw_secret: str) -> str:
    """Hash device secret using SHA-256 for prototype credential storage."""
    return hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()


LOCATIONS_SEED = [
    ("warehouse-north", "Warehouse North", "warehouse", "Primary northern cold-storage hub"),
    ("warehouse-south", "Warehouse South", "warehouse", "Southern distribution cold-storage hub"),
    ("truck-01", "Truck-01", "vehicle", "Refrigerated transport unit 01"),
    ("truck-02", "Truck-02", "vehicle", "Refrigerated transport unit 02"),
    ("truck-03", "Truck-03", "vehicle", "Refrigerated transport unit 03"),
]

# 32 devices: 10 temperature, 4 humidity, 5 door, 3 GPS, 5 refrigeration_controller, 2 power_monitor, 3 gateway
DEVICES_SEED = [
    # 10 temperature sensors (4 warehouse-north, 3 warehouse-south, 3 trucks)
    ("TEMP-101", "WH North Zone A Temp", "temperature_sensor", "warehouse-north", 60),
    ("TEMP-102", "WH North Zone B Temp", "temperature_sensor", "warehouse-north", 60),
    ("TEMP-103", "WH North Freezer Temp", "temperature_sensor", "warehouse-north", 60),
    ("TEMP-104", "WH North Dock Temp", "temperature_sensor", "warehouse-north", 60),
    ("TEMP-105", "WH South Zone A Temp", "temperature_sensor", "warehouse-south", 60),
    ("TEMP-106", "WH South Zone B Temp", "temperature_sensor", "warehouse-south", 60),
    ("TEMP-107", "WH South Freezer Temp", "temperature_sensor", "warehouse-south", 60),
    ("TEMP-108", "Truck-01 Cargo Temp", "temperature_sensor", "truck-01", 60),
    ("TEMP-109", "Truck-02 Cargo Temp", "temperature_sensor", "truck-02", 60),
    ("TEMP-110", "Truck-03 Cargo Temp", "temperature_sensor", "truck-03", 60),
    # 4 humidity sensors
    ("HUM-201", "WH North Zone A Humidity", "humidity_sensor", "warehouse-north", 60),
    ("HUM-202", "WH North Zone B Humidity", "humidity_sensor", "warehouse-north", 60),
    ("HUM-203", "WH South Zone A Humidity", "humidity_sensor", "warehouse-south", 60),
    ("HUM-204", "WH South Zone B Humidity", "humidity_sensor", "warehouse-south", 60),
    # 5 door sensors
    ("DOOR-301", "WH North Bay 1 Door", "door_sensor", "warehouse-north", 60),
    ("DOOR-302", "WH South Bay 1 Door", "door_sensor", "warehouse-south", 60),
    ("DOOR-303", "Truck-01 Cargo Door", "door_sensor", "truck-01", 60),
    ("DOOR-304", "Truck-02 Cargo Door", "door_sensor", "truck-02", 60),
    ("DOOR-305", "Truck-03 Cargo Door", "door_sensor", "truck-03", 60),
    # 3 GPS trackers
    ("GPS-401", "Truck-01 GPS Tracker", "gps_tracker", "truck-01", 60),
    ("GPS-402", "Truck-02 GPS Tracker", "gps_tracker", "truck-02", 60),
    ("GPS-403", "Truck-03 GPS Tracker", "gps_tracker", "truck-03", 60),
    # 5 refrigeration controllers
    ("REFRIG-501", "WH North Compressor Unit", "refrigeration_controller", "warehouse-north", 60),
    ("REFRIG-502", "WH South Compressor Unit", "refrigeration_controller", "warehouse-south", 60),
    ("REFRIG-503", "Truck-01 Reefer Unit", "refrigeration_controller", "truck-01", 60),
    ("REFRIG-504", "Truck-02 Reefer Unit", "refrigeration_controller", "truck-02", 60),
    ("REFRIG-505", "Truck-03 Reefer Unit", "refrigeration_controller", "truck-03", 60),
    # 2 power monitors
    ("PWR-601", "WH North Power Monitor", "power_monitor", "warehouse-north", 60),
    ("PWR-602", "WH South Power Monitor", "power_monitor", "warehouse-south", 60),
    # 3 IoT gateways
    ("GW-701", "WH North Primary Gateway", "gateway", "warehouse-north", 60),
    ("GW-702", "WH South Primary Gateway", "gateway", "warehouse-south", 60),
    ("GW-703", "Fleet Mobile Gateway", "gateway", "truck-01", 60),
]

# 11 demo operators across 6 roles
OPERATORS_SEED = [
    ("ops.manager", "Elena Rostova", "elena.rostova@frostwatch.local", "operations_manager"),
    ("wh.op1", "Marcus Vance", "marcus.vance@frostwatch.local", "warehouse_operator"),
    ("wh.op2", "Priya Nair", "priya.nair@frostwatch.local", "warehouse_operator"),
    ("wh.op3", "Lucas Meyer", "lucas.meyer@frostwatch.local", "warehouse_operator"),
    ("wh.op4", "Hannah Kim", "hannah.kim@frostwatch.local", "warehouse_operator"),
    ("fleet.disp1", "Devon Brooks", "devon.brooks@frostwatch.local", "fleet_dispatcher"),
    ("fleet.disp2", "Sofia Alvarez", "sofia.alvarez@frostwatch.local", "fleet_dispatcher"),
    ("maint.tech1", "Arjun Patel", "arjun.patel@frostwatch.local", "maintenance_technician"),
    ("maint.tech2", "Liam O'Connor", "liam.oconnor@frostwatch.local", "maintenance_technician"),
    ("qa.officer", "Claire Dupont", "claire.dupont@frostwatch.local", "quality_compliance_officer"),
    ("sys.admin", "Noah Takahashi", "noah.takahashi@frostwatch.local", "system_administrator"),
]

# Initial 12 rules from 01-Requirements.md Section 3
RULES_SEED = [
    {
        "key": "rule-temp-high",
        "name": "Temperature above configured maximum",
        "description": "Triggers when a temperature reading exceeds the permitted upper limit (8.0 C).",
        "event_type": "temperature_reading",
        "condition": {"type": "threshold", "field": "temperature", "operator": "gt", "value": 8.0},
        "severity": "critical",
        "device_category": "temperature_sensor",
    },
    {
        "key": "rule-temp-low",
        "name": "Temperature below configured minimum",
        "description": "Triggers when a temperature reading drops below the permitted lower limit (-25.0 C).",
        "event_type": "temperature_reading",
        "condition": {"type": "threshold", "field": "temperature", "operator": "lt", "value": -25.0},
        "severity": "major",
        "device_category": "temperature_sensor",
    },
    {
        "key": "rule-device-offline",
        "name": "Device offline for 60 seconds",
        "description": "Triggers when a device misses expected heartbeats beyond 60 seconds.",
        "event_type": "device_offline",
        "condition": {"type": "event_match", "timeout_seconds": 60},
        "severity": "major",
        "device_category": None,
    },
    {
        "key": "rule-cargo-door-open",
        "name": "Cargo door open for 5 minutes",
        "description": "Triggers when a cargo or bay door remains open continuously for 300 seconds.",
        "event_type": "cargo_door_opened",
        "condition": {
            "type": "duration",
            "state_open_event": "cargo_door_opened",
            "state_close_event": "cargo_door_closed",
            "duration_seconds": 300,
        },
        "severity": "major",
        "device_category": "door_sensor",
    },
    {
        "key": "rule-compressor-failure",
        "name": "Compressor failure",
        "description": "Triggers immediately on compressor_failure event.",
        "event_type": "compressor_failure",
        "condition": {"type": "event_match"},
        "severity": "critical",
        "device_category": "refrigeration_controller",
    },
    {
        "key": "rule-humidity-range",
        "name": "Humidity outside permitted range",
        "description": "Triggers when relative humidity is below 30% or above 85%.",
        "event_type": "humidity_reading",
        "condition": {"type": "range_outside", "field": "humidity", "min": 30.0, "max": 85.0},
        "severity": "warning",
        "device_category": "humidity_sensor",
    },
    {
        "key": "rule-power-failure",
        "name": "Power failure",
        "description": "Triggers immediately on power_failure event.",
        "event_type": "power_failure",
        "condition": {"type": "event_match"},
        "severity": "critical",
        "device_category": "power_monitor",
    },
    {
        "key": "rule-battery-critical",
        "name": "Backup battery critically low",
        "description": "Triggers on device_battery_critical or battery level <= 15%.",
        "event_type": "device_battery_critical",
        "condition": {"type": "threshold", "field": "battery_percent", "operator": "lte", "value": 15.0},
        "severity": "major",
        "device_category": None,
    },
    {
        "key": "rule-route-deviation",
        "name": "Vehicle deviates from route",
        "description": "Triggers on vehicle_route_deviation event.",
        "event_type": "vehicle_route_deviation",
        "condition": {"type": "event_match"},
        "severity": "warning",
        "device_category": "gps_tracker",
    },
    {
        "key": "rule-gateway-offline",
        "name": "Gateway offline",
        "description": "Triggers on gateway_offline event or gateway liveness timeout.",
        "event_type": "gateway_offline",
        "condition": {"type": "event_match", "timeout_seconds": 60},
        "severity": "major",
        "device_category": "gateway",
    },
    {
        "key": "rule-temp-sustained-abnormal",
        "name": "Temperature remains abnormal for 5 minutes",
        "description": "Triggers when temperature remains above 8.0 C continuously for 300 seconds.",
        "event_type": "temperature_reading",
        "condition": {
            "type": "sustained_threshold",
            "field": "temperature",
            "operator": "gt",
            "value": 8.0,
            "duration_seconds": 300,
        },
        "severity": "critical",
        "device_category": "temperature_sensor",
    },
    {
        "key": "rule-temp-window-count",
        "name": "Multiple abnormal readings within a time window",
        "description": "Triggers when 3 or more abnormal temperature readings (> 8.0 C) occur within 600 seconds.",
        "event_type": "temperature_reading",
        "condition": {
            "type": "rolling_count",
            "field": "temperature",
            "operator": "gt",
            "value": 8.0,
            "count": 3,
            "window_seconds": 600,
        },
        "severity": "major",
        "device_category": "temperature_sensor",
    },
]


async def seed_all(session: AsyncSession) -> dict[str, int]:
    """Idempotently seed organization, locations, 32 devices, 11 operators, and 12 rules."""
    now = datetime.now(timezone.utc)

    # 1. Organization
    org_id = stable_uuid("org:frostwatch-logistics")
    org = await session.get(Organization, org_id)
    if org is None:
        org = Organization(id=org_id, name="FrostWatch Logistics", created_at=now)
        session.add(org)

    # 2. Locations (2 warehouses + 3 trucks)
    location_ids: dict[str, uuid.UUID] = {}
    for slug, name, kind, desc in LOCATIONS_SEED:
        loc_id = stable_uuid(f"loc:{slug}")
        location_ids[slug] = loc_id
        loc = await session.get(Location, loc_id)
        if loc is None:
            session.add(
                Location(
                    id=loc_id,
                    organization_id=org_id,
                    name=name,
                    kind=kind,
                    description=desc,
                    metadata_={"slug": slug},
                    created_at=now,
                )
            )

    # 3. 32 Devices + default dev credentials
    for device_key, name, category, loc_slug, interval in DEVICES_SEED:
        dev_id = stable_uuid(f"device:{device_key}")
        dev = await session.get(Device, dev_id)
        if dev is None:
            session.add(
                Device(
                    id=dev_id,
                    device_key=device_key,
                    name=name,
                    category=category,
                    location_id=location_ids[loc_slug],
                    status="online",
                    last_seen_at=now,
                    expected_interval_seconds=interval,
                    created_at=now,
                    updated_at=now,
                )
            )
            cred_id = stable_uuid(f"cred:{device_key}:primary")
            session.add(
                DeviceCredential(
                    id=cred_id,
                    device_id=dev_id,
                    secret_hash=hash_secret(f"fw-dev-secret-{device_key}"),
                    label="primary",
                    enabled=True,
                    created_at=now,
                )
            )

    # 4. 11 Operators across 6 roles
    for login_identity, display_name, email, role_name in OPERATORS_SEED:
        op_id = stable_uuid(f"op:{login_identity}")
        op = await session.get(Operator, op_id)
        if op is None:
            session.add(
                Operator(
                    id=op_id,
                    display_name=display_name,
                    login_identity=login_identity,
                    email=email,
                    enabled=True,
                    created_at=now,
                )
            )
            role_id = stable_uuid(f"oprole:{login_identity}:{role_name}")
            session.add(
                OperatorRole(
                    id=role_id,
                    operator_id=op_id,
                    role_name=role_name,
                )
            )

    # 5. Initial 12 Rules
    for rule_def in RULES_SEED:
        rule_id = stable_uuid(f"rule:{rule_def['key']}")
        rule = await session.get(Rule, rule_id)
        if rule is None:
            session.add(
                Rule(
                    id=rule_id,
                    organization_id=org_id,
                    name=rule_def["name"],
                    description=rule_def["description"],
                    event_type=rule_def["event_type"],
                    scope={"device_category": rule_def["device_category"]} if rule_def["device_category"] else {},
                    condition=rule_def["condition"],
                    actions=[{"type": "create_incident", "severity": rule_def["severity"]}],
                    severity=rule_def["severity"],
                    enabled=True,
                    is_system=True,
                    version=1,
                    location_id=None,
                    device_category=rule_def["device_category"],
                    created_by="system-seed",
                    created_at=now,
                    updated_at=now,
                )
            )

    await session.commit()

    return {
        "organizations": len((await session.execute(select(Organization))).scalars().all()),
        "locations": len((await session.execute(select(Location))).scalars().all()),
        "devices": len((await session.execute(select(Device))).scalars().all()),
        "operators": len((await session.execute(select(Operator))).scalars().all()),
        "rules": len((await session.execute(select(Rule))).scalars().all()),
    }


async def main() -> None:
    async with AsyncSessionLocal() as session:
        counts = await seed_all(session)
        print("Seed complete:", counts)


if __name__ == "__main__":
    asyncio.run(main())
