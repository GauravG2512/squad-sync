"""
Team & Squad Service implementing team creation, roster management, and BR-3 isolation.
"""

import uuid
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload
from fastapi import HTTPException, status

from app.models.friendship import Friendship, FriendshipStatus
from app.models.team import Team, TeamInvite, TeamMember
from app.models.user import User
from app.schemas.team import (
    TeamCreate,
    TeamInviteRequest,
    TeamInviteResponse,
    TeamMemberResponse,
    TeamResponse,
)

MAX_SQUAD_SIZE = 5
SQUAD_FULL_MSG = f"Squad roster is already full (max {MAX_SQUAD_SIZE} players)."


class TeamService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_team(self, owner: User, payload: TeamCreate) -> TeamResponse:
        """Creates a persistent squad with its owner and invites the other players."""
        invited_ids = [uid for uid in dict.fromkeys(payload.member_ids) if uid != owner.id]
        if len(invited_ids) >= MAX_SQUAD_SIZE:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"A squad has at most {MAX_SQUAD_SIZE} players, including you.",
            )

        team = Team(
            name=payload.name,
            game=payload.game,
            owner_id=owner.id,
            description=payload.description,
            synergy_score=payload.synergy_score,
            max_members=MAX_SQUAD_SIZE,
        )
        self.db.add(team)
        await self.db.flush()

        # Add owner as first team member
        owner_role = payload.member_roles.get(str(owner.id), "Captain")
        owner_member = TeamMember(
            team_id=team.id,
            user_id=owner.id,
            role=owner_role,
        )
        self.db.add(owner_member)

        for uid in invited_ids:
            await self._add_invite(team.id, owner.id, uid, payload.member_roles.get(str(uid), "Flex"))

        await self.db.commit()
        return await self.get_team(team.id, owner.id, bypass_member_check=True)

    async def get_team(self, team_id: uuid.UUID, current_user_id: uuid.UUID, bypass_member_check: bool = False) -> TeamResponse:
        """Retrieves squad details while enforcing BR-3 (squad dashboard access limited to members)."""
        stmt = select(Team).where(Team.id == team_id).options(
            selectinload(Team.owner),
            selectinload(Team.members).selectinload(TeamMember.user).selectinload(User.profile),
        )
        res = await self.db.execute(stmt)
        team = res.scalar_one_or_none()

        if not team:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Squad not found.")

        # Check membership (BR-3)
        member_ids = {m.user_id for m in team.members}
        if not bypass_member_check and current_user_id not in member_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access restricted: you are not a member of this squad."
            )

        member_responses = []
        for m in team.members:
            u = m.user
            prof = u.profile if u else None
            member_responses.append(
                TeamMemberResponse(
                    user_id=m.user_id,
                    username=u.username if u else "Player",
                    gamer_tag=prof.gamer_tag if prof else (u.username if u else None),
                    avatar_url=prof.avatar_url if prof else None,
                    role=m.role,
                    joined_at=m.created_at,
                )
            )

        return TeamResponse(
            id=team.id,
            name=team.name,
            game=team.game,
            owner_id=team.owner_id,
            owner_username=team.owner.username if team.owner else None,
            description=team.description,
            synergy_score=team.synergy_score,
            max_members=team.max_members,
            members=member_responses,
            pending_invites=await self._list_invites(TeamInvite.team_id == team.id),
            created_at=team.created_at,
        )

    async def get_my_teams(self, user_id: uuid.UUID) -> list[TeamResponse]:
        """Lists all squads the user currently belongs to."""
        stmt = select(TeamMember.team_id).where(TeamMember.user_id == user_id)
        res = await self.db.execute(stmt)
        team_ids = res.scalars().all()

        teams = []
        for tid in team_ids:
            try:
                t = await self.get_team(tid, user_id, bypass_member_check=True)
                teams.append(t)
            except Exception:
                continue
        return teams

    async def add_member(self, team_id: uuid.UUID, current_user_id: uuid.UUID, invite: TeamInviteRequest) -> TeamResponse:
        """Invites a player. They join only after accepting."""
        team = await self.db.get(Team, team_id)
        if not team:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Squad not found.")

        res = await self.db.execute(select(TeamMember.user_id).where(TeamMember.team_id == team_id))
        member_ids = res.scalars().all()

        # Enforce authorization: only leader or current squad members can invite
        if current_user_id != team.owner_id and current_user_id not in member_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only squad members or the squad leader can invite new players."
            )

        if len(member_ids) >= team.max_members:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=SQUAD_FULL_MSG)

        if invite.user_id in member_ids:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Player is already in this squad.")

        already_invited = await self.db.scalar(
            select(TeamInvite.id).where(TeamInvite.team_id == team_id, TeamInvite.user_id == invite.user_id)
        )
        if already_invited:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Player has already been invited.")

        await self._add_invite(team_id, current_user_id, invite.user_id, invite.role)
        await self.db.commit()
        return await self.get_team(team_id, current_user_id, bypass_member_check=True)

    async def _add_invite(self, team_id: uuid.UUID, inviter_id: uuid.UUID, user_id: uuid.UUID, role: str) -> None:
        """Adds an invitation without committing. Players who blocked each other cannot invite (BR-2)."""
        exists = await self.db.scalar(select(User.id).where(User.id == user_id, User.is_active.is_(True)))
        if not exists:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Player not found.")

        await self._check_not_blocked(inviter_id, user_id)
        self.db.add(TeamInvite(team_id=team_id, inviter_id=inviter_id, user_id=user_id, role=role))

    async def _check_not_blocked(self, inviter_id: uuid.UUID, user_id: uuid.UUID) -> None:
        blocked = await self.db.scalar(
            select(Friendship.id).where(
                Friendship.between(inviter_id, user_id),
                Friendship.status == FriendshipStatus.BLOCKED.value,
            ).limit(1)
        )
        if blocked:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Player communication is restricted.")

    async def _list_invites(self, condition) -> list[TeamInviteResponse]:
        invited, inviter = aliased(User), aliased(User)
        stmt = (
            select(TeamInvite, Team.name, Team.game, invited.username, inviter.username)
            .join(Team, Team.id == TeamInvite.team_id)
            .join(invited, invited.id == TeamInvite.user_id)
            .join(inviter, inviter.id == TeamInvite.inviter_id)
            .where(condition)
            .order_by(TeamInvite.created_at)
        )
        return [
            TeamInviteResponse(
                id=inv.id,
                team_id=inv.team_id,
                team_name=team_name,
                game=game,
                role=inv.role,
                user_id=inv.user_id,
                username=username,
                inviter_username=inviter_username,
                created_at=inv.created_at,
            )
            for inv, team_name, game, username, inviter_username in (await self.db.execute(stmt)).all()
        ]

    async def get_my_invites(self, user_id: uuid.UUID) -> list[TeamInviteResponse]:
        """Lists squad invitations waiting for the user's answer."""
        return await self._list_invites(TeamInvite.user_id == user_id)

    async def respond_to_invite(self, invite_id: uuid.UUID, user_id: uuid.UUID, action: str) -> bool:
        """Accepts or declines an invitation. Returns whether the player joined."""
        invite = await self.db.scalar(
            select(TeamInvite).where(TeamInvite.id == invite_id, TeamInvite.user_id == user_id)
        )
        if not invite:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This invitation no longer exists.")

        accepted = action == "ACCEPT"
        if accepted:
            await self._check_not_blocked(invite.inviter_id, user_id)  # a block may be newer than the invite
            # Lock the squad so two players accepting at once cannot both take the last place
            max_members = await self.db.scalar(
                select(Team.max_members).where(Team.id == invite.team_id).with_for_update()
            )
            count = await self.db.scalar(
                select(func.count()).select_from(TeamMember).where(TeamMember.team_id == invite.team_id)
            )
            if count >= max_members:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=SQUAD_FULL_MSG)
            self.db.add(TeamMember(team_id=invite.team_id, user_id=user_id, role=invite.role))

        await self.db.delete(invite)
        await self.db.commit()
        return accepted

    async def cancel_invite(self, invite_id: uuid.UUID, current_user_id: uuid.UUID) -> None:
        """Withdraws a pending invitation (squad leader only)."""
        invite = await self.db.scalar(
            select(TeamInvite)
            .join(Team, Team.id == TeamInvite.team_id)
            .where(TeamInvite.id == invite_id, Team.owner_id == current_user_id)
        )
        if not invite:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This invitation no longer exists.")
        await self.db.delete(invite)
        await self.db.commit()

    async def remove_member(self, team_id: uuid.UUID, current_user_id: uuid.UUID, target_user_id: uuid.UUID) -> bool:
        """Removes a member from squad (owner or self-removal)."""
        team = await self.db.get(Team, team_id)
        if not team:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Squad not found.")

        if current_user_id != team.owner_id and current_user_id != target_user_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the squad leader can remove other members.")

        if target_user_id == team.owner_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="The squad leader cannot leave. Disband the squad instead.",
            )

        stmt = select(TeamMember).where((TeamMember.team_id == team_id) & (TeamMember.user_id == target_user_id))
        res = await self.db.execute(stmt)
        member = res.scalar_one_or_none()
        if not member:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Player not found in this squad.")

        await self.db.delete(member)
        await self.db.commit()
        return True

    async def delete_team(self, team_id: uuid.UUID, current_user_id: uuid.UUID) -> bool:
        """Disbands and permanently deletes a squad roster (restricted to squad leader)."""
        team = await self.db.get(Team, team_id)
        if not team:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Squad not found.")

        if current_user_id != team.owner_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the squad leader can disband this squad."
            )

        # Notify active members via WebSocket before deletion if connected
        try:
            from app.core.websocket_manager import ws_manager
            stmt = select(TeamMember.user_id).where(TeamMember.team_id == team_id)
            res = await self.db.execute(stmt)
            member_ids = res.scalars().all()
            if member_ids:
                event = {
                    "type": "squad_disbanded",
                    "data": {"team_id": str(team_id), "team_name": team.name}
                }
                await ws_manager.broadcast_to_users(event, member_ids)
        except Exception:
            pass

        await self.db.delete(team)
        await self.db.commit()
        return True
