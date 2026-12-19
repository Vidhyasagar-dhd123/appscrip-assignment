from datetime import datetime, timedelta, timezone
from sqlalchemy import desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import Notification


async def process_pending_notifications(
    session: AsyncSession,
    *,
    now: datetime | None = None,
    force_fail: bool | None = None,
    max_attempts: int = 5,
    limit: int = 25,
) -> dict[str, int]:
    """
    Attempt delivery of pending/retriable notifications independently of incident creation.
    Returns counts of sent and failed notifications.
    """
    settings = get_settings()
    current = now or datetime.now(timezone.utc)
    should_fail = settings.notification_stub_fail if force_fail is None else force_fail

    stmt = (
        select(Notification)
        .where(
            Notification.status.in_(["pending", "retrying"]),
            or_(Notification.next_attempt_at.is_(None), Notification.next_attempt_at <= current),
        )
        .order_by(Notification.created_at)
        .limit(limit)
    )
    items = (await session.execute(stmt)).scalars().all()
    sent_count = 0
    failed_count = 0

    for notif in items:
        notif.attempts += 1
        if should_fail or notif.recipient == "fail_stub":
            backoff_seconds = min(300, 15 * (2 ** (notif.attempts - 1)))
            notif.last_error = "Simulated notification provider failure"
            if notif.attempts >= max_attempts:
                notif.status = "failed"
                notif.next_attempt_at = None
            else:
                notif.status = "retrying"
                notif.next_attempt_at = current + timedelta(seconds=backoff_seconds)
            failed_count += 1
        else:
            notif.status = "sent"
            notif.sent_at = current
            notif.last_error = None
            notif.next_attempt_at = None
            sent_count += 1

    if items:
        await session.commit()

    return {"processed": len(items), "sent": sent_count, "failed": failed_count}


async def list_notifications(session: AsyncSession, *, limit: int = 30) -> list[dict]:
    rows = (
        await session.execute(
            select(Notification).order_by(desc(Notification.created_at)).limit(limit)
        )
    ).scalars().all()
    return [
        {
            "id": str(n.id),
            "incident_id": str(n.incident_id) if n.incident_id else None,
            "action": n.action,
            "recipient": n.recipient,
            "channel": n.channel,
            "status": n.status,
            "attempts": n.attempts,
            "last_error": n.last_error,
            "sent_at": n.sent_at.isoformat() if n.sent_at else None,
            "created_at": n.created_at.isoformat(),
        }
        for n in rows
    ]
