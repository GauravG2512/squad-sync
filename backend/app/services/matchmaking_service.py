"""
Matchmaking Service orchestrating candidate ingestion, compatibility scoring,
team balance analysis, missing role detection, and squad recommendations.
"""

from typing import Sequence
import uuid

from fastapi import HTTPException, status
from sqlalchemy import String, cast, exists, func, or_, select

from app.core.matchmaking.engine import MatchmakingEngine, SquadOptimizer
from app.core.matchmaking.rank_scaler import normalize_rank_to_mmr
from app.models.friendship import Friendship, FriendshipStatus
from app.models.game_account import GameAccount
from app.models.gamer_dna import GamerDNA
from app.models.gamer_profile import GamerProfile
from app.models.player_stat import PlayerStat
from app.models.user import User
from app.schemas.matchmaking import (
    CompatibilityResponse,
    MatchmakingCandidate,
    SquadComposition,
    SquadRecommendationResponse,
)
from app.services.base import BaseService


class MatchmakingService(BaseService[User]):
    """
    Coordinates multi-signal data aggregation across Stats, Survey, DNA, Profile,
    and runs the Matchmaking Engine.
    """

    def __init__(self, db) -> None:
        super().__init__(db)
        self.engine = MatchmakingEngine()
        self.optimizer = SquadOptimizer(self.engine)

    async def build_candidate_profile(
        self, user_id: uuid.UUID, game_name: str = "Valorant"
    ) -> MatchmakingCandidate:
        """
        Gathers user identity, stats for this game, Gamer DNA and profile preferences
        into a MatchmakingCandidate. Missing data stays empty instead of being made up.
        """
        # 1. Fetch User
        user = await self.db.scalar(select(User).where(User.id == user_id, User.is_active.is_(True)))
        if not user:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Player not found.")

        # 2. Fetch GamerProfile (if any)
        stmt_profile = select(GamerProfile).where(GamerProfile.user_id == user_id)
        prof_res = await self.db.execute(stmt_profile)
        profile = prof_res.scalar_one_or_none()

        # 3. Fetch GamerDNA (if any)
        stmt_dna = select(GamerDNA).where(GamerDNA.user_id == user_id)
        dna_res = await self.db.execute(stmt_dna)
        dna = dna_res.scalar_one_or_none()

        # 4. Fetch stats for the requested game (if any)
        stmt_stat = (
            select(PlayerStat)
            .join(GameAccount, PlayerStat.game_account_id == GameAccount.id)
            .where(PlayerStat.user_id == user_id, func.lower(GameAccount.game_name) == game_name.lower())
            .order_by(PlayerStat.matches_played.desc())
        )
        stat_res = await self.db.execute(stmt_stat)
        stat = stat_res.scalars().first()

        # Normalization and Defaults
        username = str(user.username) if (hasattr(user, "username") and isinstance(user.username, str)) else f"player_{str(user_id)[:8]}"
        display_name = str(profile.display_name) if (profile and hasattr(profile, "display_name") and isinstance(profile.display_name, str)) else username
        avatar_url = None
        if profile and hasattr(profile, "avatar") and isinstance(profile.avatar, str):
            avatar_url = profile.avatar
        elif profile and hasattr(profile, "avatar_url") and isinstance(profile.avatar_url, str):
            avatar_url = profile.avatar_url

        # Stats mapping
        rank = stat.current_rank if stat else None
        if not rank and profile:
            # The typed rank names no game, so it counts only if the player has this single game
            games = [profile.favorite_game] if profile.favorite_game else (profile.preferred_games or [])
            if [g.lower() for g in games] == [game_name.lower()]:
                rank = profile.rank
        if rank and rank.lower() == "unranked":
            rank = None

        mmr = normalize_rank_to_mmr(rank, stat.rank_rating if stat else 0)
        win_rate = stat.win_rate if stat else 50.0
        matches_played = stat.matches_played if stat else 0
        kd_ratio = stat.kd_ratio if stat else 1.0

        # DNA mapping
        leadership = int(dna.leadership) if (dna and hasattr(dna, "leadership") and isinstance(dna.leadership, int)) else 50
        communication = int(dna.communication) if (dna and hasattr(dna, "communication") and isinstance(dna.communication, int)) else 50
        strategy = int(dna.strategy) if (dna and hasattr(dna, "strategy") and isinstance(dna.strategy, int)) else 50
        teamwork = int(dna.teamwork) if (dna and hasattr(dna, "teamwork") and isinstance(dna.teamwork, int)) else 50
        aggression = int(dna.aggression) if (dna and hasattr(dna, "aggression") and isinstance(dna.aggression, int)) else 50
        raw_conf = getattr(dna, "confidence", None) if dna else None
        confidence = int(raw_conf) if isinstance(raw_conf, int) else 50

        primary_role = dna.primary_role if (dna and hasattr(dna, "primary_role") and isinstance(dna.primary_role, str)) else "Flex"
        secondary_role = dna.secondary_role if (dna and hasattr(dna, "secondary_role") and isinstance(dna.secondary_role, str)) else None
        personality = dna.personality if (dna and hasattr(dna, "personality") and isinstance(dna.personality, str)) else "No Gamer DNA yet"
        role_affinities = (
            dna.raw_evaluation.get("role_affinities", {})
            if (dna and hasattr(dna, "raw_evaluation") and isinstance(dna.raw_evaluation, dict))
            else {}
        )

        # Profile / Regional / Schedule mapping
        region = profile.region if (profile and hasattr(profile, "region") and isinstance(profile.region, str)) else ""
        languages = [profile.language] if (profile and hasattr(profile, "language") and isinstance(profile.language, str)) else ["en"]
        schedule_str = None
        if profile and hasattr(profile, "availability") and isinstance(profile.availability, str):
            schedule_str = profile.availability
        elif profile and hasattr(profile, "gaming_schedule") and isinstance(profile.gaming_schedule, str):
            schedule_str = profile.gaming_schedule

        schedule_tags = [s.strip().lower() for s in schedule_str.split(",") if s.strip()] if schedule_str else []
        preferred_games = (
            profile.preferred_games
            if (profile and hasattr(profile, "preferred_games") and isinstance(profile.preferred_games, list))
            else []
        )
        preferred_roles = (
            profile.preferred_roles
            if (profile and hasattr(profile, "preferred_roles") and isinstance(profile.preferred_roles, list))
            else [primary_role]
        )

        return MatchmakingCandidate(
            user_id=user_id,
            username=username,
            display_name=display_name,
            avatar_url=avatar_url,
            rank=rank,
            mmr=mmr,
            win_rate=win_rate,
            matches_played=matches_played,
            kd_ratio=kd_ratio,
            leadership=leadership,
            communication=communication,
            strategy=strategy,
            teamwork=teamwork,
            aggression=aggression,
            confidence=confidence,
            primary_role=primary_role,
            secondary_role=secondary_role,
            personality=personality,
            role_affinities=role_affinities,
            region=region,
            languages=languages,
            schedule_tags=schedule_tags,
            preferred_games=preferred_games,
            preferred_roles=preferred_roles,
        )

    async def calculate_player_compatibility(
        self,
        user_a_id: uuid.UUID,
        user_b_id: uuid.UUID,
        game_name: str = "Valorant",
    ) -> CompatibilityResponse:
        """Evaluates pairwise compatibility between two specific players."""
        if user_a_id == user_b_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot evaluate compatibility between a player and themselves.",
            )

        candidate_a = await self.build_candidate_profile(user_a_id, game_name)
        candidate_b = await self.build_candidate_profile(user_b_id, game_name)

        return self.engine.evaluate_pair(candidate_a, candidate_b)

    async def evaluate_team(
        self,
        user_ids: Sequence[uuid.UUID],
        game_name: str = "Valorant",
    ) -> SquadComposition:
        """
        Evaluates a group of real players: overall balance %, missing roles, skill spread,
        reasons and warnings.
        """
        members = [await self.build_candidate_profile(uid, game_name) for uid in dict.fromkeys(user_ids)]
        return self.engine.evaluate_squad(members, game_name=game_name, target_size=len(members))

    async def find_candidates(
        self,
        user_id: uuid.UUID,
        game_name: str,
        limit: int,
        target_region: str | None = None,
    ) -> list[MatchmakingCandidate]:
        """Returns active players of this game, without anyone blocked by or blocking the user."""
        game = game_name.lower()
        stmt = (
            select(User.id)
            .outerjoin(GamerProfile, GamerProfile.user_id == User.id)
            .where(
                User.id != user_id,
                User.is_active.is_(True),
                User.is_locked.is_(False),
                or_(
                    exists().where(GameAccount.user_id == User.id, func.lower(GameAccount.game_name) == game),
                    func.lower(GamerProfile.favorite_game) == game,
                    func.lower(cast(GamerProfile.preferred_games, String)).contains(f'"{game}"', autoescape=True),
                ),
                ~exists().where(
                    Friendship.between(user_id, User.id),
                    Friendship.status == FriendshipStatus.BLOCKED.value,
                ),
            )
            .order_by(User.created_at.desc())
            .limit(limit)
        )
        if target_region:
            stmt = stmt.where(func.lower(GamerProfile.region) == target_region.lower())
        ids = (await self.db.scalars(stmt)).all()
        return [await self.build_candidate_profile(uid, game_name) for uid in ids]

    async def recommend_squads(
        self,
        user_id: uuid.UUID,
        game_name: str = "Valorant",
        squad_size: int = 5,
        candidate_pool_limit: int = 30,
        target_region: str | None = None,
    ) -> SquadRecommendationResponse:
        """
        Gathers candidate pool from the database, runs combinatorial squad optimization,
        and returns the top recommended squads for the requesting player.
        """
        requester = await self.build_candidate_profile(user_id, game_name)
        candidates = await self.find_candidates(user_id, game_name, candidate_pool_limit, target_region)

        top_squads = [] if not candidates else self.optimizer.recommend_squads(
            requester=requester,
            candidates=candidates,
            game_name=game_name,
            squad_size=squad_size,
            top_k=3,
        )

        return SquadRecommendationResponse(
            requesting_user_id=user_id,
            game_name=game_name,
            top_squads=top_squads,
            total_candidates_analyzed=len(candidates),
        )
