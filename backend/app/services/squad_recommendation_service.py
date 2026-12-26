"""
Squad Recommendation Service.
Finds candidates with the MatchmakingService and runs the SquadRecommendationEngine.
"""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.squad_recommendation.config import SquadRecommendationConfig, default_squad_config
from app.core.squad_recommendation.engine import (
    SquadRecommendationEngine,
    SquadRecommendationResult,
)
from app.models.user import User
from app.services.base import BaseService
from app.services.matchmaking_service import MatchmakingService


class SquadRecommendationService(BaseService[User]):
    """
    Service layer coordinating candidate querying and 5-player squad optimization.
    """

    def __init__(
        self,
        db: AsyncSession,
        matchmaking: MatchmakingService | None = None,
        engine: SquadRecommendationEngine | None = None,
        config: SquadRecommendationConfig | None = None,
    ) -> None:
        super().__init__(db)
        self.config = config or default_squad_config
        self.matchmaking = matchmaking or MatchmakingService(db)
        self.engine = engine or SquadRecommendationEngine(config=self.config)

    async def recommend_for_user(
        self,
        user_id: uuid.UUID,
        game_name: str = "Valorant",
        target_region: str | None = None,
        pool_limit: int = 40,
    ) -> SquadRecommendationResult:
        """
        Finds real players of this game and generates the Top 10 teammates and the best squad.
        With fewer than 4 matching players the squad is smaller; nobody is made up.
        """
        current_user = await self.matchmaking.build_candidate_profile(user_id, game_name)
        candidates = await self.matchmaking.find_candidates(user_id, game_name, pool_limit, target_region)
        return self.engine.generate_recommendation(
            current_user=current_user,
            candidates=candidates,
            game_name=game_name,
        )
