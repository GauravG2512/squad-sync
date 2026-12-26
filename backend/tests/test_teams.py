"""
Automated unit & integration tests for Team/Squad Management and BR-3 isolation.
"""

import uuid
from httpx import AsyncClient
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_password_hash
from app.models.friendship import Friendship
from app.models.user import User
from app.schemas.team import TeamCreate
from app.services.team_service import TeamService


@pytest.mark.asyncio
async def test_team_creation_and_roster(authenticated_client: AsyncClient, db_session: AsyncSession, mock_user: User):
    """Test squad creation and initial roster validation."""
    payload = {
        "name": "Alpha Strike",
        "game": "VALORANT",
        "description": "Immortal push squad",
        "synergy_score": 92.5,
        "member_ids": [],
        "member_roles": {str(mock_user.id): "Duelist"},
    }

    res = await authenticated_client.post("/api/v1/teams", json=payload)
    assert res.status_code == 201
    data = res.json()["data"]
    assert data["name"] == "Alpha Strike"
    assert data["game"] == "VALORANT"
    assert data["owner_id"] == str(mock_user.id)
    assert len(data["members"]) == 1
    assert data["members"][0]["user_id"] == str(mock_user.id)
    assert data["members"][0]["role"] == "Duelist"


@pytest.mark.asyncio
async def test_team_dashboard_access_isolation_br3(authenticated_client: AsyncClient, db_session: AsyncSession, mock_user: User):
    """Test BR-3: non-members cannot access squad dashboard."""
    # Create an external team owned by someone else
    other_owner = User(
        id=uuid.uuid4(),
        username="other_leader",
        email="leader@squadsync.gg",
        password_hash=get_password_hash("Pass1234!"),
        is_active=True,
    )
    db_session.add(other_owner)
    await db_session.commit()

    from app.models.team import Team, TeamMember
    secret_team = Team(
        id=uuid.uuid4(),
        name="Secret Squad",
        game="CS2",
        owner_id=other_owner.id,
        synergy_score=80.0,
    )
    db_session.add(secret_team)
    db_session.add(TeamMember(team_id=secret_team.id, user_id=other_owner.id, role="Captain"))
    await db_session.commit()

    # Authenticated user is NOT in secret_team -> must be 403 Forbidden
    res = await authenticated_client.get(f"/api/v1/teams/{secret_team.id}")
    assert res.status_code == 403
    assert "not a member" in res.json().get("message", res.json().get("detail", "")).lower()


@pytest.mark.asyncio
async def test_team_invite_and_remove(authenticated_client: AsyncClient, db_session: AsyncSession, mock_user: User):
    """Test inviting a member and removing a member."""
    # 1. Create team
    create_res = await authenticated_client.post("/api/v1/teams", json={
        "name": "Delta Force",
        "game": "Apex Legends",
    })
    assert create_res.status_code == 201
    team_id = create_res.json()["data"]["id"]

    # 2. Create player to invite
    recruit = User(
        id=uuid.uuid4(),
        username="recruit_player",
        email="recruit@squadsync.gg",
        password_hash=get_password_hash("Pass1234!"),
        is_active=True,
    )
    db_session.add(recruit)
    await db_session.commit()

    # 3. Invite member
    inv_res = await authenticated_client.post(
        f"/api/v1/teams/{team_id}/invite",
        json={"user_id": str(recruit.id), "role": "Recon"}
    )
    assert inv_res.status_code == 200
    data = inv_res.json()["data"]
    assert len(data["members"]) == 1  # not a member before accepting
    assert [i["username"] for i in data["pending_invites"]] == ["recruit_player"]

    # The leader cannot accept for the player; the player can
    service = TeamService(db_session)
    invite = (await service.get_my_invites(recruit.id))[0]
    stolen = await authenticated_client.put(f"/api/v1/teams/invites/{invite.id}", json={"action": "ACCEPT"})
    assert stolen.status_code == 404
    assert await service.respond_to_invite(invite.id, recruit.id, "ACCEPT")
    roster = (await authenticated_client.get(f"/api/v1/teams/{team_id}")).json()["data"]
    assert any(m["user_id"] == str(recruit.id) and m["role"] == "Recon" for m in roster["members"])
    assert roster["pending_invites"] == []

    # The leader cannot leave their own squad
    leave_res = await authenticated_client.delete(f"/api/v1/teams/{team_id}/members/{mock_user.id}")
    assert leave_res.status_code == 400

    # 4. Remove member
    del_res = await authenticated_client.delete(f"/api/v1/teams/{team_id}/members/{recruit.id}")
    assert del_res.status_code == 200

    # 5. Squad leader disbands team
    disband_res = await authenticated_client.delete(f"/api/v1/teams/{team_id}")
    assert disband_res.status_code == 200
    assert disband_res.json()["data"] is True

    # 6. Verifying team no longer exists
    get_res = await authenticated_client.get(f"/api/v1/teams/{team_id}")
    assert get_res.status_code == 404


@pytest.mark.asyncio
async def test_team_disband_unauthorized(authenticated_client: AsyncClient, db_session: AsyncSession, mock_user: User):
    """Test that non-leaders cannot disband a squad."""
    from app.models.team import Team, TeamMember

    # Create team owned by another user
    other_owner = User(
        id=uuid.uuid4(),
        username="foreign_leader",
        email="foreign_leader@squadsync.gg",
        password_hash=get_password_hash("Pass1234!"),
        is_active=True,
    )
    db_session.add(other_owner)
    await db_session.commit()

    team = Team(
        id=uuid.uuid4(),
        name="Foreign Squad",
        game="VALORANT",
        owner_id=other_owner.id,
        synergy_score=85.0,
    )
    db_session.add(team)
    # Add authenticated mock_user as normal member
    db_session.add(TeamMember(team_id=team.id, user_id=other_owner.id, role="Captain"))
    db_session.add(TeamMember(team_id=team.id, user_id=mock_user.id, role="Flex"))
    await db_session.commit()

    # Authenticated user tries to disband team owned by foreign_leader -> must be 403 Forbidden
    res = await authenticated_client.delete(f"/api/v1/teams/{team.id}")
    assert res.status_code == 403
    assert "leader" in res.json().get("detail", res.json().get("message", "")).lower()


@pytest.mark.asyncio
async def test_squad_size_block_and_answer_rules(authenticated_client: AsyncClient, db_session: AsyncSession, mock_user: User):
    """At most 5 players, blocked players cannot be invited, and invitations can be read and declined."""
    players = [
        User(id=uuid.uuid4(), username=f"size_{i}", email=f"size_{i}@squadsync.gg", password_hash="x", is_active=True)
        for i in range(6)
    ]
    leader, blocker = players[0], players[5]
    db_session.add_all(players)
    await db_session.flush()
    db_session.add(Friendship(requester_id=blocker.id, addressee_id=mock_user.id, status="BLOCKED"))
    await db_session.commit()
    ids = [str(p.id) for p in players]

    async def create(member_ids):
        return await authenticated_client.post("/api/v1/teams", json={"name": "Five", "game": "CS2", "member_ids": member_ids})

    assert (await create(ids[:5])).status_code == 400
    assert (await create([ids[5]])).status_code == 403
    assert (await create([str(uuid.uuid4())])).status_code == 404

    team_id = uuid.UUID((await create(ids[:4])).json()["data"]["id"])
    service = TeamService(db_session)
    for p in players[:4]:
        await service.respond_to_invite((await service.get_my_invites(p.id))[0].id, p.id, "ACCEPT")
    full = await authenticated_client.post(f"/api/v1/teams/{team_id}/invite", json={"user_id": ids[4]})
    assert full.status_code == 400

    # Someone else invites mock_user and is then blocked: joining is refused, declining still works
    await service.create_team(leader, TeamCreate(name="Other", game="CS2", member_ids=[mock_user.id]))
    db_session.add(Friendship(requester_id=leader.id, addressee_id=mock_user.id, status="BLOCKED"))
    await db_session.commit()
    invites = (await authenticated_client.get("/api/v1/teams/invites")).json()["data"]
    assert [i["team_name"] for i in invites] == ["Other"]
    url = f"/api/v1/teams/invites/{invites[0]['id']}"
    assert (await authenticated_client.put(url, json={"action": "ACCEPT"})).status_code == 403
    res = await authenticated_client.put(url, json={"action": "REJECT"})
    assert res.json()["data"] is False
    assert (await authenticated_client.get("/api/v1/teams/invites")).json()["data"] == []


@pytest.mark.asyncio
async def test_only_the_leader_can_cancel_an_invitation(authenticated_client: AsyncClient, db_session: AsyncSession, mock_user: User):
    other = User(id=uuid.uuid4(), username="cancel_me", email="cancel_me@squadsync.gg", password_hash="x", is_active=True)
    db_session.add(other)
    await db_session.commit()
    service = TeamService(db_session)

    payload = {"name": "Mine", "game": "CS2", "member_ids": [str(other.id)]}
    mine = (await authenticated_client.post("/api/v1/teams", json=payload)).json()["data"]
    url = f"/api/v1/teams/invites/{mine['pending_invites'][0]['id']}"
    assert (await authenticated_client.delete(url)).status_code == 200
    assert await service.get_my_invites(other.id) == []
    assert (await authenticated_client.delete(url)).status_code == 404

    theirs = await service.create_team(other, TeamCreate(name="Theirs", game="CS2", member_ids=[mock_user.id]))
    url = f"/api/v1/teams/invites/{theirs.pending_invites[0].id}"
    assert (await authenticated_client.delete(url)).status_code == 404
