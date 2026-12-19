from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.infrastructure.database import get_db
from app.models import Operator
from app.services.dashboard_service import get_dashboard_snapshot
from app.services.notification_service import list_notifications

router = APIRouter(prefix="/api/v1", tags=["dashboard"])


async def _resolve_optional_operator(
    x_operator_login: str | None = Header(default=None, alias="X-Operator-Login"),
    session: AsyncSession = Depends(get_db),
) -> Operator | None:
    if not x_operator_login:
        return None
    stmt = (
        select(Operator)
        .options(selectinload(Operator.roles))
        .where(Operator.login_identity == x_operator_login, Operator.enabled.is_(True))
    )
    return (await session.execute(stmt)).scalar_one_or_none()


@router.get("/dashboard/snapshot")
async def dashboard_snapshot(
    scope: str = Query(default="role", pattern="^(role|all)$"),
    operator: Operator | None = Depends(_resolve_optional_operator),
    session: AsyncSession = Depends(get_db),
) -> dict:
    """Return authoritative operational snapshot for /dashboard, scoped by operator role."""
    return await get_dashboard_snapshot(session, operator=operator, scope=scope)


@router.get("/operations/notifications")
async def get_notifications(session: AsyncSession = Depends(get_db)) -> list[dict]:
    """Return recent notification delivery and retry statuses."""
    return await list_notifications(session, limit=50)
