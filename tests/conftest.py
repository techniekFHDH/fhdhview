# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import os
from collections.abc import AsyncGenerator, Iterator

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlmodel import SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession

os.environ["API_PASSWORD"] = "test-password"  # before the settings load; wins over a local .env

from fhdhview import main
from fhdhview.api.deps import get_session
from fhdhview.core.config import settings
from fhdhview.main import app

test_engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
test_session_maker = async_sessionmaker(test_engine, class_=AsyncSession, expire_on_commit=False)


@pytest.fixture(autouse=True)
def no_background_posters(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never fetch posters from the internet in the background during tests."""
    monkeypatch.setattr(settings, "posters_enabled", False)


@pytest.fixture(autouse=True)
def no_activation_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    """The loop works on the real database; tests call activate_next themselves."""
    async def nothing() -> None:
        pass

    monkeypatch.setattr(main, "activation_loop", nothing)


@pytest.fixture(autouse=True)
def setup_test_db() -> Iterator[None]:
    """Creates tables before each test and drops them after."""
    async def _setup():
        async with test_engine.begin() as conn:
            await conn.run_sync(SQLModel.metadata.create_all)

    async def _teardown():
        async with test_engine.begin() as conn:
            await conn.run_sync(SQLModel.metadata.drop_all)

    asyncio.run(_setup())
    yield
    asyncio.run(_teardown())


@pytest.fixture
def client() -> Iterator[TestClient]:
    """Test client that uses the in-memory database."""
    async def override_get_session():
        async with test_session_maker() as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def db_session() -> AsyncGenerator[AsyncSession]:
    """Async session for tests that need to seed or query data directly."""
    async with test_session_maker() as session:
        yield session
