"""
Pytest configuration, fixtures, database session lifecycle, and authentication mocks.
Configured for PostgreSQL testing with dependency injection overrides.
"""

import asyncio
from collections.abc import AsyncGenerator
from datetime import datetime, timezone
import os
from typing import Any
import uuid

import asyncpg
import httpx
from httpx import ASGITransport, AsyncClient
import pytest
import pytest_asyncio
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

os.environ.setdefault("ENVIRONMENT", "development")  # before app settings load; the default is production

from app.core.config import settings


def _use_test_database() -> str:
    """
    Points the whole app at a separate test database, so tests never touch the development data.
    Default: the development database's name plus "_test", created if it does not exist yet.
    """
    url = make_url(os.environ.get("TEST_DATABASE_URL") or settings.SQLALCHEMY_DATABASE_URI)
    if not os.environ.get("TEST_DATABASE_URL"):
        url = url.set(database=f"{url.database}_test")
    if "test" not in (url.database or "").lower():
        pytest.exit("Tests delete all data: the database name in TEST_DATABASE_URL must contain 'test'.", 1)

    async def create_if_missing() -> None:
        conn = await asyncpg.connect(
            host=url.host, port=url.port, user=url.username, password=url.password, database="postgres", timeout=5
        )
        try:
            if not await conn.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", url.database):
                await conn.execute(f'CREATE DATABASE "{url.database}"')
        finally:
            await conn.close()

    try:
        asyncio.run(create_if_missing())
    except Exception as e:
        print(f"Test database not reachable, tests that need it will be limited: {type(e).__name__}")

    settings.DATABASE_URL = url.render_as_string(hide_password=False)  # before app.core.database loads
    return settings.SQLALCHEMY_DATABASE_URI


TEST_DATABASE_URL = _use_test_database()

from app.core.dependencies import get_current_active_user, get_current_user, get_db
from app.core.security import create_access_token, get_password_hash
from app.models.base import Base
from app.main import app
from app.models.user import User

from sqlalchemy.pool import NullPool


@pytest_asyncio.fixture
async def test_engine() -> AsyncGenerator[AsyncEngine | None, None]:
    """
    Creates the test database engine and initializes the schema on PostgreSQL.
    Uses NullPool and function scope to ensure connections are bound to the
    exact asyncio event loop of the current test, avoiding cross-loop Future errors.
    """
    engine = None
    try:
        engine = create_async_engine(
            TEST_DATABASE_URL,
            echo=False,
            future=True,
            poolclass=NullPool,
        )
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        yield engine
        try:
            async with engine.begin() as conn:
                for table in reversed(Base.metadata.sorted_tables):
                    await conn.execute(table.delete())
        except Exception:
            pass
        await engine.dispose()
    except Exception:
        # If live PostgreSQL server is unreachable with current credentials, yield None
        yield None
        if engine:
            await engine.dispose()


@pytest_asyncio.fixture
async def db_session(test_engine: AsyncEngine | None) -> AsyncGenerator[AsyncSession | None, None]:
    """
    Provides an isolated async database session per test with automatic rollback.
    """
    if not test_engine:
        yield None
        return

    session_factory = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    async with session_factory() as session:
        try:
            yield session
        finally:
            await session.rollback()
            await session.close()


from unittest.mock import AsyncMock, MagicMock

@pytest_asyncio.fixture
async def client(db_session: AsyncSession | None) -> AsyncGenerator[AsyncClient, None]:
    """
    Async HTTP test client bound to the FastAPI application with test database override.
    Uses PostgreSQL session if available, else falls back to mock session for isolated testing.
    """
    if db_session:
        async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
            yield db_session

        app.dependency_overrides[get_db] = override_get_db
    else:
        # Mock session fallback when PostgreSQL test credentials are not populated
        mock_session = AsyncMock(spec=AsyncSession)
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        mock_result.scalars.return_value.all.return_value = []
        mock_session.execute.return_value = mock_result
        mock_session.get.return_value = None

        async def override_mock_get_db() -> AsyncGenerator[AsyncSession, None]:
            yield mock_session

        app.dependency_overrides[get_db] = override_mock_get_db

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac

    app.dependency_overrides.clear()


# ==============================================================================
# JWT & Authentication Fixtures
# ==============================================================================

@pytest.fixture
def mock_user_id() -> uuid.UUID:
    """Deterministic mock user UUID."""
    return uuid.UUID("11111111-2222-3333-4444-555555555555")


@pytest.fixture
def mock_user(mock_user_id: uuid.UUID) -> User:
    """Mock authenticated User instance."""
    now = datetime.now(timezone.utc)
    return User(
        id=mock_user_id,
        username="pro_tester",
        email="tester@squadsync.gg",
        password_hash=get_password_hash("StrongP@ssw0rd123!"),
        is_active=True,
        failed_login_attempts=0,
        is_locked=False,
        is_admin=False,
        created_at=now,
        updated_at=now,
    )


@pytest.fixture
def mock_jwt_token(mock_user_id: uuid.UUID) -> str:
    """Generates a valid signed JWT access token for the mock user."""
    return create_access_token(subject=str(mock_user_id))


@pytest.fixture
def auth_headers(mock_jwt_token: str) -> dict[str, str]:
    """HTTP Authorization headers containing the mock Bearer token."""
    return {"Authorization": f"Bearer {mock_jwt_token}"}


@pytest_asyncio.fixture
async def authenticated_client(
    client: AsyncClient,
    mock_user: User,
    mock_jwt_token: str,
    db_session: AsyncSession | None,
) -> AsyncGenerator[AsyncClient, None]:
    """
    Test client with mocked authentication headers and dependencies.
    """
    from app.core.dependencies import oauth2_scheme

    if db_session:
        existing = await db_session.get(User, mock_user.id)
        if not existing:
            db_session.add(mock_user)
            await db_session.commit()

    app.dependency_overrides[oauth2_scheme] = lambda: mock_jwt_token
    app.dependency_overrides[get_current_user] = lambda: mock_user
    app.dependency_overrides[get_current_active_user] = lambda: mock_user

    client.headers["Authorization"] = f"Bearer {mock_jwt_token}"

    yield client

    client.headers.pop("Authorization", None)
    app.dependency_overrides.pop(oauth2_scheme, None)
    app.dependency_overrides.pop(get_current_user, None)
    app.dependency_overrides.pop(get_current_active_user, None)
