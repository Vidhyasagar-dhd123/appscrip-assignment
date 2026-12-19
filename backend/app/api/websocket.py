from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect, status
from sqlalchemy import select

from app.infrastructure.database import AsyncSessionLocal
from app.infrastructure.websocket_broker import ws_manager
from app.models import Operator

router = APIRouter(tags=["websocket"])


@router.websocket("/ws/operations")
async def operations_websocket(
    websocket: WebSocket,
    operator: str = Query(default=""),
) -> None:
    """Authenticated WebSocket channel for live operational updates."""
    if not operator:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Missing operator query parameter")
        return

    async with AsyncSessionLocal() as session:
        op = (
            await session.execute(
                select(Operator).where(Operator.login_identity == operator, Operator.enabled.is_(True))
            )
        ).scalar_one_or_none()
        if op is None:
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Unknown or disabled operator")
            return

    await ws_manager.connect(websocket)
    try:
        while True:
            # Keep connection open; ignore client pings or echo keepalive
            await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
