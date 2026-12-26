"""
Production safety: unsafe defaults, demo data and mock sign-ins must stay out of production.
"""

from unittest.mock import patch

from pydantic import ValidationError
import pytest

from app.constants import Environment
from app.core.config import Settings, settings
from app.providers.exceptions import ProviderAuthException
from app.providers.riot_provider import RiotProvider
from app.schemas.profile import GamerProfileUpdate
import seed_data


def test_production_is_default_and_rejects_placeholder_keys(monkeypatch):
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.delenv("SECRET_KEY", raising=False)
    with pytest.raises(ValidationError, match="SECRET_KEY"):
        Settings(_env_file=None)
    with pytest.raises(ValidationError, match="SECRET_KEY"):
        Settings(_env_file=None, SECRET_KEY="change-me-to-a-secure-random-secret-key-in-production-min-32-chars")
    assert Settings(_env_file=None, SECRET_KEY="k" * 40).ENVIRONMENT == Environment.PRODUCTION


@pytest.mark.asyncio
async def test_no_demo_data_or_mock_riot_login_in_production(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", Environment.PRODUCTION)
    with patch.object(seed_data, "AsyncSessionLocal") as session:
        await seed_data.seed()
    session.assert_not_called()

    provider = RiotProvider(client_id="", client_secret="")
    with pytest.raises(ProviderAuthException):
        await provider.exchange_code_for_tokens("anything")


def test_uploaded_avatar_path_is_accepted():
    path = "/static/avatars/avatar_1.png"
    assert GamerProfileUpdate(avatar=path, avatar_url=path).avatar_url == path
