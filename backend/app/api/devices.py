import uuid
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import authenticate_device, require_roles
from app.infrastructure.database import get_db
from app.models import Device, Operator
from app.services.health_monitor_service import record_device_heartbeat
from app.schemas.devices import (
    DeviceCreate,
    DeviceDetailResponse,
    DeviceListResponse,
    DeviceProvisionResponse,
    DeviceRead,
    DeviceUpdate,
    LocationRead,
)
from app.services.device_service import (
    get_device_detail,
    list_devices,
    list_locations,
    register_device,
    update_device,
)

router = APIRouter(prefix="/api/v1", tags=["devices"])


@router.get("/locations", response_model=list[LocationRead])
async def get_locations(session: AsyncSession = Depends(get_db)) -> list[LocationRead]:
    """List seeded/configured locations (warehouses and vehicles)."""
    return await list_locations(session)


@router.get("/devices", response_model=DeviceListResponse)
async def get_devices(
    location_id: uuid.UUID | None = Query(default=None),
    category: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    search: str | None = Query(default=None),
    session: AsyncSession = Depends(get_db),
) -> DeviceListResponse:
    """List and filter devices across locations, categories, and statuses."""
    items = await list_devices(
        session,
        location_id=location_id,
        category=category,
        status=status_filter,
        search=search,
    )
    return DeviceListResponse(items=items, total=len(items))


@router.post(
    "/devices",
    response_model=DeviceProvisionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_device(
    payload: DeviceCreate,
    operator: Operator = Depends(require_roles("system_administrator")),
    session: AsyncSession = Depends(get_db),
) -> DeviceProvisionResponse:
    """Register a new device and return its one-time credential secret (System Administrator only)."""
    return await register_device(session, payload, actor_login=operator.login_identity)


@router.get("/devices/{device_id}", response_model=DeviceDetailResponse)
async def get_device(
    device_id: str,
    session: AsyncSession = Depends(get_db),
) -> DeviceDetailResponse:
    """Get a single device by UUID or device_key with recent events."""
    detail = await get_device_detail(session, device_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Device '{device_id}' not found")
    return detail


@router.patch("/devices/{device_id}", response_model=DeviceRead)
async def patch_device(
    device_id: str,
    payload: DeviceUpdate,
    operator: Operator = Depends(require_roles("system_administrator")),
    session: AsyncSession = Depends(get_db),
) -> DeviceRead:
    """Update editable device metadata/configuration (System Administrator only)."""
    return await update_device(
        session,
        device_id,
        payload,
        actor_login=operator.login_identity,
    )


@router.post("/devices/{device_id}/heartbeat")
async def device_heartbeat(
    device_id: str,
    device: Device = Depends(authenticate_device),
    session: AsyncSession = Depends(get_db),
) -> dict:
    """Accept an authenticated current liveness/reconnect heartbeat."""
    if device_id != device.device_key and device_id != str(device.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Path device_id does not match authenticated device credential",
        )
    return await record_device_heartbeat(session, device)
