"""What the image carries, for the migrations and scripts it runs inside a container.

Nothing in CI builds the image, so this reads the Dockerfile.
"""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
DOCKERFILE = REPO_ROOT / "deploy" / "images" / "api" / "Dockerfile"

BASE_STAGE = re.compile(r"^FROM .*? AS base$(.*?)^FROM ", re.DOTALL | re.MULTILINE)


def _base_stage() -> str:
    """The stage every other one builds on, so what it copies is in all of them."""
    found = BASE_STAGE.search(DOCKERFILE.read_text())
    assert found is not None, "no base stage in the Dockerfile"

    return found.group(1)


def test_the_image_carries_the_scripts_and_the_migrations():
    stage = _base_stage()

    assert "COPY server/api/scripts ./scripts" in stage
    assert "COPY server/api/migrations ./migrations" in stage
    assert "COPY server/api/alembic.ini ." in stage


def test_alembic_finds_its_configuration_from_the_working_directory_the_stages_use():
    """``docker compose exec api alembic upgrade head`` runs from ``/app/src``, where there is none."""
    stage = _base_stage()

    assert "ENV ALEMBIC_CONFIG=/app/alembic.ini" in stage
