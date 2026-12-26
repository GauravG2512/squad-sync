"""
Real-Time Chat & WebSocket API endpoints.
Provides instant messaging (<1s latency per NF-1.4), presence tracking, and persistent chat logs.
"""

import logging
import uuid
from fastapi import APIRouter, HTTPException, Query, WebSocket, WebSocketDisconnect, status
from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.core.dependencies import CurrentUser, DatabaseSession, get_current_active_user, get_current_user
from app.core.websocket_manager import ws_manager
from app.models.team import TeamMember
from app.schemas.chat import ChatMessageCreate, ChatMessageResponse, MarkReadRequest
from app.schemas.common import ApiResponse
from app.services.chat_service import ChatService
from app.services.user_service import UserService

logger = logging.getLogger("squadsync.chat")
router = APIRouter()


async def _handle_event(websocket: WebSocket, user_id: uuid.UUID, data: dict) -> None:
    """Processes one chat event from an authenticated user."""
    msg_type = data.get("type", "direct_message")

    if msg_type == "ping":
        await websocket.send_json({"type": "pong"})

    elif msg_type == "typing":
        if data.get("recipient_id"):
            await ws_manager.send_direct_message(
                {"type": "user_typing", "sender_id": str(user_id)},
                uuid.UUID(data["recipient_id"]),
            )

    elif msg_type in ("direct_message", "team_message"):
        is_team = msg_type == "team_message"
        msg = ChatMessageCreate.model_validate(data)
        async with AsyncSessionLocal() as session:
            # save_message enforces blocks (BR-2) and squad membership (BR-3)
            saved_msg = await ChatService(session).save_message(
                sender_id=user_id,
                content=msg.content,
                recipient_id=None if is_team else msg.recipient_id,
                team_id=msg.team_id if is_team else None,
            )
            if is_team:
                res = await session.execute(select(TeamMember.user_id).where(TeamMember.team_id == msg.team_id))
                targets = res.scalars().all()
            else:
                targets = [msg.recipient_id, user_id]  # echo back to the sender's own sockets

        event = {
            "type": "new_team_message" if is_team else "new_direct_message",
            "data": saved_msg.model_dump(mode="json"),
        }
        await ws_manager.broadcast_to_users(event, targets)


@router.websocket("/ws")
async def websocket_chat_endpoint(
    websocket: WebSocket,
    token: str = Query(..., description="JWT Bearer token for authentication"),
):
    """
    Authenticated WebSocket endpoint for real-time bi-directional messaging.
    Enforces JWT security (NF-3.1) and delivers sub-second message delivery (NF-1.4).
    """
    # 1. Authenticate JWT token
    try:
        async with AsyncSessionLocal() as session:
            user = await get_current_active_user(await get_current_user(token, UserService(session)))
    except HTTPException:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    user_id = user.id

    # 2. Register socket connection
    await ws_manager.connect(websocket, user_id)

    try:
        while True:
            try:
                await _handle_event(websocket, user_id, await websocket.receive_json())
            except HTTPException as e:
                await websocket.send_json({"type": "error", "message": e.detail})
            except ValueError:  # bad JSON, bad UUID, or content that is empty or too long
                await websocket.send_json({"type": "error", "message": "Invalid message."})

    except WebSocketDisconnect:
        await ws_manager.disconnect(websocket, user_id)
    except Exception as e:
        logger.warning("Error in WebSocket session for user %s: %s", user_id, e)
        await ws_manager.disconnect(websocket, user_id)


@router.get(
    "/direct/{other_user_id}",
    response_model=ApiResponse[list[ChatMessageResponse]],
    summary="Get 1-on-1 Chat History",
    description="Fetches chronological direct message history between authenticated user and another player.",
)
async def get_direct_history(
    other_user_id: uuid.UUID,
    current_user: CurrentUser,
    db: DatabaseSession,
    limit: int = Query(50, ge=1, le=200),
):
    service = ChatService(db)
    messages = await service.get_direct_history(
        user_a_id=current_user.id,
        user_b_id=other_user_id,
        limit=limit,
    )
    return ApiResponse.ok(data=messages, message=f"Retrieved {len(messages)} messages.")


@router.get(
    "/team/{team_id}",
    response_model=ApiResponse[list[ChatMessageResponse]],
    summary="Get Squad Channel Chat History",
    description="Fetches squad channel chat logs. Enforces BR-3 (restricted strictly to squad members).",
)
async def get_team_history(
    team_id: uuid.UUID,
    current_user: CurrentUser,
    db: DatabaseSession,
    limit: int = Query(50, ge=1, le=200),
):
    service = ChatService(db)
    messages = await service.get_team_history(
        team_id=team_id,
        current_user_id=current_user.id,
        limit=limit,
    )
    return ApiResponse.ok(data=messages, message=f"Retrieved {len(messages)} squad messages.")


@router.post(
    "/read",
    response_model=ApiResponse[int],
    summary="Mark Messages Read",
    description="Marks direct or team channel messages as read.",
)
async def mark_messages_read(
    payload: MarkReadRequest,
    current_user: CurrentUser,
    db: DatabaseSession,
):
    service = ChatService(db)
    count = await service.mark_read(
        user_id=current_user.id,
        sender_id=payload.sender_id,
        team_id=payload.team_id,
    )
    return ApiResponse.ok(data=count, message=f"Marked {count} messages as read.")


@router.get(
    "/presence/{target_user_id}",
    response_model=ApiResponse[dict],
    summary="Check Player Online Status",
    description="Checks if a player currently has an active WebSocket session.",
)
async def check_player_presence(
    target_user_id: uuid.UUID,
    current_user: CurrentUser,
):
    online = ws_manager.is_user_online(target_user_id)
    return ApiResponse.ok(
        data={"user_id": target_user_id, "is_online": online},
        message="Presence status retrieved.",
    )
