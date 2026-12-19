import uuid
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_operator, require_roles
from app.infrastructure.database import get_db
from app.models import Operator
from app.schemas.incidents import (
    IncidentAssignRequest,
    IncidentDetailResponse,
    IncidentListResponse,
    IncidentRead,
    IncidentResolveRequest,
)
from app.services.incident_service import (
    acknowledge_incident,
    assign_incident,
    escalate_overdue_critical_incidents,
    get_incident_detail,
    list_incidents,
    resolve_incident,
)

router = APIRouter(prefix="/api/v1/incidents", tags=["incidents"])


@router.get("", response_model=IncidentListResponse)
async def get_incidents(
    status_filter: str | None = Query(default=None, alias="status"),
    severity: str | None = Query(default=None),
    device_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db),
) -> IncidentListResponse:
    return await list_incidents(
        session,
        status_filter=status_filter,
        severity=severity,
        device_id=device_id,
        limit=limit,
        offset=offset,
    )


@router.get("/{incident_id}", response_model=IncidentDetailResponse)
async def get_incident(
    incident_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
) -> IncidentDetailResponse:
    detail = await get_incident_detail(session, incident_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    return detail


@router.post("/{incident_id}/acknowledge", response_model=IncidentRead)
async def post_acknowledge_incident(
    incident_id: uuid.UUID,
    operator: Operator = Depends(get_current_operator),
    session: AsyncSession = Depends(get_db),
) -> IncidentRead:
    return await acknowledge_incident(session, incident_id, operator)


@router.post("/{incident_id}/resolve", response_model=IncidentRead)
async def post_resolve_incident(
    incident_id: uuid.UUID,
    payload: IncidentResolveRequest | None = None,
    operator: Operator = Depends(get_current_operator),
    session: AsyncSession = Depends(get_db),
) -> IncidentRead:
    return await resolve_incident(
        session,
        incident_id,
        operator,
        resolution_note=payload.resolution_note if payload else None,
    )


@router.post("/{incident_id}/assign", response_model=IncidentRead)
async def post_assign_incident(
    incident_id: uuid.UUID,
    payload: IncidentAssignRequest,
    operator: Operator = Depends(
        require_roles("operations_manager", "system_administrator", "fleet_dispatcher")
    ),
    session: AsyncSession = Depends(get_db),
) -> IncidentRead:
    return await assign_incident(
        session,
        incident_id,
        operator,
        assignee_operator_id=payload.assignee_operator_id,
        assignee_team=payload.assignee_team,
    )


@router.post("/escalate-overdue")
async def post_escalate_overdue(
    operator: Operator = Depends(require_roles("operations_manager", "system_administrator")),
    session: AsyncSession = Depends(get_db),
) -> dict[str, int]:
    count = await escalate_overdue_critical_incidents(session)
    return {"escalated_count": count}
