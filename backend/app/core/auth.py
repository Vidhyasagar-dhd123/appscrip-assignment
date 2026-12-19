import hashlib
import hmac
from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.infrastructure.database import get_db
from app.models import Device, DeviceCredential, Operator


def hash_device_secret(raw_secret: str) -> str:
    """Hash a device secret using SHA-256."""
    return hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()


async def authenticate_device(
    x_device_key: str | None = Header(default=None, alias="X-Device-Key"),
    x_device_secret: str | None = Header(default=None, alias="X-Device-Secret"),
    session: AsyncSession = Depends(get_db),
) -> Device:
    """Authenticate a device via X-Device-Key and X-Device-Secret headers."""
    if not x_device_key or not x_device_secret:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing device credentials (X-Device-Key and X-Device-Secret required)",
        )

    stmt = (
        select(Device)
        .options(selectinload(Device.credentials))
        .where(Device.device_key == x_device_key)
    )
    device = (await session.execute(stmt)).scalar_one_or_none()
    if device is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid device credentials",
        )

    candidate_hash = hash_device_secret(x_device_secret)
    valid = any(
        cred.enabled
        and cred.revoked_at is None
        and hmac.compare_digest(cred.secret_hash, candidate_hash)
        for cred in device.credentials
    )
    if not valid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or revoked device credentials",
        )
    return device


async def get_current_operator(
    x_operator_login: str | None = Header(default=None, alias="X-Operator-Login"),
    session: AsyncSession = Depends(get_db),
) -> Operator:
    """Resolve the prototype operator from X-Operator-Login header."""
    if not x_operator_login:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing operator identity header (X-Operator-Login)",
        )

    stmt = (
        select(Operator)
        .options(selectinload(Operator.roles))
        .where(Operator.login_identity == x_operator_login, Operator.enabled.is_(True))
    )
    operator = (await session.execute(stmt)).scalar_one_or_none()
    if operator is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unknown or disabled operator",
        )
    return operator


def require_roles(*allowed_roles: str):
    """Dependency factory enforcing that the current operator holds at least one allowed role."""

    async def _check_roles(operator: Operator = Depends(get_current_operator)) -> Operator:
        operator_roles = {r.role_name for r in operator.roles}
        if not operator_roles.intersection(allowed_roles):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requires one of roles: {', '.join(allowed_roles)}",
            )
        return operator

    return _check_roles
