import uuid
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.database import get_db
from app.schemas.devices import DeviceDetailResponse, DeviceListResponse, LocationRead
from app.services.device_service import get_device_detail, list_devices, list_locations

router = APIRouter(prefix="/api/v1", tags=["devices"])


@router.get("/locations", response_model=list[LocationRead])
async def get_locations(session: AsyncSession = Depends(get_db)) -> list[LocationRead]:
    """List seeded/configured locations (warehouses and vehicles)."""
    return await list_locations(session)


@router.get("/devices", response_model=DeviceListResponse)
async def get_devices(
    location_id: uuid.UUID | None = Query(default=None),
    category: str | None = Query(default=None),
    status: str | None = Query(default=None),
    search: str | None = Query(default=None),
    session: AsyncSession = Depends(get_db),
) -> DeviceListResponse:
    """List and filter devices across locations, categories, and statuses."""
    items = await list_devices(
        session,
        location_id=location_id,
        category=category,
        status=status,
        search=search,
    )
    return DeviceListResponse(items=items, total=len(items))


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
