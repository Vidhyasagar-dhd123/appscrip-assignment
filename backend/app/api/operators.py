import uuid
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.infrastructure.database import get_db
from app.models import Operator

router = APIRouter(prefix="/api/v1", tags=["operators"])


class OperatorRead(BaseModel):
    id: uuid.UUID
    login_identity: str
    display_name: str
    email: str
    enabled: bool
    roles: list[str]


@router.get("/operators", response_model=list[OperatorRead])
async def list_operators(session: AsyncSession = Depends(get_db)) -> list[OperatorRead]:
    """List prototype operators and their application roles."""
    stmt = (
        select(Operator)
        .options(selectinload(Operator.roles))
        .where(Operator.enabled.is_(True))
        .order_by(Operator.display_name)
    )
    rows = (await session.execute(stmt)).scalars().all()
    return [
        OperatorRead(
            id=op.id,
            login_identity=op.login_identity,
            display_name=op.display_name,
            email=op.email,
            enabled=op.enabled,
            roles=sorted(r.role_name for r in op.roles),
        )
        for op in rows
    ]
