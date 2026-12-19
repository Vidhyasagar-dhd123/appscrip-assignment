from datetime import datetime, timezone
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import require_roles
from app.infrastructure.database import get_db
from app.models import Operator, Organization, Rule
from app.schemas.rules import RuleCreate, RuleRead, RuleUpdate
from app.services.audit_service import record_audit

router = APIRouter(prefix="/api/v1/rules", tags=["rules"])


@router.get("", response_model=list[RuleRead])
async def list_rules(
    enabled: bool | None = Query(default=None),
    event_type: str | None = Query(default=None),
    session: AsyncSession = Depends(get_db),
) -> list[RuleRead]:
    stmt = select(Rule).order_by(Rule.is_system.desc(), Rule.name)
    if enabled is not None:
        stmt = stmt.where(Rule.enabled.is_(enabled))
    if event_type:
        stmt = stmt.where(Rule.event_type == event_type)
    rows = (await session.execute(stmt)).scalars().all()
    return [RuleRead.model_validate(r) for r in rows]


@router.post("", response_model=RuleRead, status_code=status.HTTP_201_CREATED)
async def create_rule(
    payload: RuleCreate,
    operator: Operator = Depends(require_roles("operations_manager", "system_administrator")),
    session: AsyncSession = Depends(get_db),
) -> RuleRead:
    existing = (await session.execute(select(Rule).where(Rule.name == payload.name))).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=409, detail=f"Rule '{payload.name}' already exists")

    org = (await session.execute(select(Organization).limit(1))).scalar_one_or_none()
    now = datetime.now(timezone.utc)
    rule = Rule(
        id=uuid.uuid4(),
        organization_id=org.id if org else None,
        name=payload.name,
        description=payload.description,
        event_type=payload.event_type,
        scope=payload.scope,
        condition=payload.condition,
        actions=payload.actions or [{"type": "create_incident", "severity": payload.severity}],
        severity=payload.severity,
        enabled=payload.enabled,
        is_system=False,
        version=1,
        location_id=payload.location_id,
        device_category=payload.device_category,
        created_by=operator.login_identity,
        created_at=now,
        updated_at=now,
    )
    session.add(rule)
    await record_audit(
        session,
        actor_type="operator",
        actor_id=operator.login_identity,
        action="rule_created",
        entity_type="rule",
        entity_id=str(rule.id),
        details={"name": rule.name, "event_type": rule.event_type, "severity": rule.severity},
    )
    await session.commit()
    await session.refresh(rule)
    return RuleRead.model_validate(rule)


@router.get("/{rule_id}", response_model=RuleRead)
async def get_rule(rule_id: uuid.UUID, session: AsyncSession = Depends(get_db)) -> RuleRead:
    rule = await session.get(Rule, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="Rule not found")
    return RuleRead.model_validate(rule)


@router.patch("/{rule_id}", response_model=RuleRead)
async def update_rule(
    rule_id: uuid.UUID,
    payload: RuleUpdate,
    operator: Operator = Depends(require_roles("operations_manager", "system_administrator")),
    session: AsyncSession = Depends(get_db),
) -> RuleRead:
    rule = await session.get(Rule, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="Rule not found")

    update_data = payload.model_dump(exclude_unset=True)
    if update_data:
        for field, val in update_data.items():
            setattr(rule, field, val)
        rule.version += 1
        rule.updated_at = datetime.now(timezone.utc)
        await record_audit(
            session,
            actor_type="operator",
            actor_id=operator.login_identity,
            action="rule_updated",
            entity_type="rule",
            entity_id=str(rule.id),
            details={"version": rule.version, "updated_fields": sorted(update_data.keys())},
        )
        await session.commit()
        await session.refresh(rule)

    return RuleRead.model_validate(rule)


@router.delete("/{rule_id}", response_model=RuleRead)
async def disable_rule(
    rule_id: uuid.UUID,
    operator: Operator = Depends(require_roles("operations_manager", "system_administrator")),
    session: AsyncSession = Depends(get_db),
) -> RuleRead:
    """Soft-disable a rule to preserve incident history."""
    rule = await session.get(Rule, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="Rule not found")

    rule.enabled = False
    rule.version += 1
    rule.updated_at = datetime.now(timezone.utc)
    await record_audit(
        session,
        actor_type="operator",
        actor_id=operator.login_identity,
        action="rule_disabled",
        entity_type="rule",
        entity_id=str(rule.id),
        details={"name": rule.name, "version": rule.version},
    )
    await session.commit()
    await session.refresh(rule)
    return RuleRead.model_validate(rule)
