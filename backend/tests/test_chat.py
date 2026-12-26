"""
Automated unit & integration tests for Real-Time Chat & WebSockets (SRS 4.8 & NF-1.4).
"""

from unittest.mock import AsyncMock, patch
import uuid
from fastapi.testclient import TestClient
from httpx import AsyncClient
import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.websockets import WebSocketDisconnect

from app.core.security import create_access_token, get_password_hash
from app.core.websocket_manager import ws_manager
from app.main import app
from app.models.team import Team, TeamMember
from app.models.user import User


@pytest.mark.asyncio
async def test_direct_chat_history_and_persistence(authenticated_client: AsyncClient, db_session: AsyncSession, mock_user: User):
    """Test saving and retrieving 1-on-1 direct chat history."""
    friend = User(
        id=uuid.uuid4(),
        username="chat_buddy",
        email="buddy@squadsync.gg",
        password_hash=get_password_hash("Pass1234!"),
        is_active=True,
    )
    db_session.add(friend)
    await db_session.commit()

    # Post message via ChatService
    from app.services.chat_service import ChatService
    service = ChatService(db_session)
    msg = await service.save_message(
        sender_id=mock_user.id,
        content="Hey buddy, ready for ranked?",
        recipient_id=friend.id,
    )
    assert msg.content == "Hey buddy, ready for ranked?"
    assert msg.sender_id == mock_user.id

    # Retrieve history via REST API
    res = await authenticated_client.get(f"/api/v1/chat/direct/{friend.id}")
    assert res.status_code == 200
    history = res.json()["data"]
    assert len(history) >= 1
    assert any("ready for ranked" in m["content"] for m in history)


@pytest.mark.asyncio
async def test_squad_chat_history_br3_isolation(authenticated_client: AsyncClient, db_session: AsyncSession, mock_user: User):
    """Test squad chat channel adheres to BR-3 membership boundary."""
    # 1. Team mock_user belongs to
    team = Team(
        id=uuid.uuid4(),
        name="Chat Squad",
        game="VALORANT",
        owner_id=mock_user.id,
    )
    db_session.add(team)
    db_session.add(TeamMember(team_id=team.id, user_id=mock_user.id, role="Captain"))
    await db_session.commit()

    from app.services.chat_service import ChatService
    service = ChatService(db_session)
    await service.save_message(
        sender_id=mock_user.id,
        content="Plant spike on A site!",
        team_id=team.id,
    )

    # Fetch history as squad member -> 200 OK
    res = await authenticated_client.get(f"/api/v1/chat/team/{team.id}")
    assert res.status_code == 200
    assert any("Plant spike" in m["content"] for m in res.json()["data"])

    # 2. Team mock_user does NOT belong to
    other_user = User(
        id=uuid.uuid4(),
        username="enemy_leader",
        email="enemy@squadsync.gg",
        password_hash=get_password_hash("Pass1234!"),
        is_active=True,
    )
    db_session.add(other_user)
    await db_session.commit()

    other_team = Team(
        id=uuid.uuid4(),
        name="Opponent Squad",
        game="VALORANT",
        owner_id=other_user.id,
    )
    db_session.add(other_team)
    await db_session.commit()

    forbidden_res = await authenticated_client.get(f"/api/v1/chat/team/{other_team.id}")
    assert forbidden_res.status_code == 403


@pytest.mark.asyncio
async def test_history_returns_newest_messages(authenticated_client: AsyncClient, db_session: AsyncSession, mock_user: User):
    """A limited history must hold the latest messages, oldest first, with the text unchanged."""
    friend = User(id=uuid.uuid4(), username="long_chat", email="long@squadsync.gg", password_hash="x", is_active=True)
    db_session.add(friend)
    await db_session.commit()

    from app.services.chat_service import ChatService
    service = ChatService(db_session)
    for text in ("first", "it's <3", "last"):
        await service.save_message(sender_id=mock_user.id, content=text, recipient_id=friend.id)

    res = await authenticated_client.get(f"/api/v1/chat/direct/{friend.id}?limit=2")
    assert [m["content"] for m in res.json()["data"]] == ["it's <3", "last"]


def test_websocket_chat_auth_and_messaging():
    """Only active users can connect, and one bad message does not end the session."""
    client = TestClient(app)
    user = User(id=uuid.uuid4(), username="ws_user", email="ws@squadsync.gg", password_hash="x", is_active=True, is_locked=False)
    url = f"/api/v1/chat/ws?token={create_access_token(subject=str(user.id))}"

    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/v1/chat/ws?token=invalid_token"):
            pass

    with patch("app.routers.api_v1.endpoints.chat.get_current_user", AsyncMock(return_value=user)):
        with client.websocket_connect(url) as websocket:
            websocket.send_json({"type": "direct_message", "recipient_id": "not-a-uuid", "content": "hi"})
            assert websocket.receive_json()["type"] == "error"

            websocket.send_json({"type": "ping"})
            assert websocket.receive_json() == {"type": "pong"}
            assert ws_manager.is_user_online(user.id) is True
        assert ws_manager.is_user_online(user.id) is False

        user.is_active = False
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(url):
                pass
