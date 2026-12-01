"""Configuration for integration tests.

The real PostgreSQL of the dedicated test stack is shared by every integration test that needs a database.  It is started
once per session and removed together with its volume afterwards, so nothing outlives the run and the development
database is never touched.
"""

import asyncio
import subprocess
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.pool import NullPool

from src.infrastructure.database.registry import import_models
from src.infrastructure.database.session import Base, build_engine

STACK_COMPOSE = Path(__file__).resolve().parents[1] / "stack" / "docker-compose.yml"
DATABASE_URL = "postgresql+asyncpg://test:test@127.0.0.1:56532/test"


def pytest_configure(config):
    """Configure pytest markers for integration tests."""
    config.addinivalue_line("markers", "slow: marks tests as slow (deselect with '-m \"not slow\"')")
    config.addinivalue_line("markers", "integration: marks tests as integration tests")
    config.addinivalue_line("markers", "performance: marks tests as performance tests")
    config.addinivalue_line("markers", "stress: marks tests as stress tests")


def pytest_collection_modifyitems(config, items):
    """Automatically mark tests based on their location and name."""
    for item in items:
        # Mark all tests in integration folder as integration tests
        if "integration" in str(item.fspath):
            item.add_marker(pytest.mark.integration)

        # Mark performance tests
        if "performance" in str(item.fspath) or "performance" in item.name:
            item.add_marker(pytest.mark.performance)

        # Mark stress tests
        if "stress" in item.name.lower():
            item.add_marker(pytest.mark.stress)
            item.add_marker(pytest.mark.slow)


def _compose(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", "compose", "-f", str(STACK_COMPOSE), *args],
        capture_output=True,
        text=True,
        timeout=300,
    )


async def _create_schema() -> None:
    import_models()
    engine = build_engine(DATABASE_URL, poolclass=NullPool)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
    finally:
        await engine.dispose()


@pytest.fixture(scope="session")
def postgres_stack():
    started = _compose("up", "-d", "--wait", "postgres")
    if started.returncode != 0:
        pytest.fail("The test stack did not start: " + (started.stderr or started.stdout)[-2000:])
    try:
        asyncio.run(_create_schema())
        yield DATABASE_URL
    finally:
        _compose("down", "-v")


@pytest_asyncio.fixture
async def session_factory(postgres_stack):
    engine = build_engine(postgres_stack, poolclass=NullPool)
    yield async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()
