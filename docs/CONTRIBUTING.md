# Contributing to Nexus

## Setup

Nexus uses uv for dependency management. The Python workspace is `server/`:

```sh
cd server
uv sync --all-packages --all-extras
```

`--all-packages` installs every workspace member, and `--all-extras` brings in the dev tools: a plain `uv sync` leaves you without ruff, mypy or pytest.

## Tests

Run the API tests from `server/api/`:

```sh
cd server/api
uv run --no-sync pytest
```

`--no-sync` skips uv's implicit sync, so the command starts straight away and neither the environment nor the lockfile changes under you.

New tests run against real services (Postgres, Redis, Docker sandboxes). They do not use sqlite, `dependency_overrides` or `monkeypatch`. A missing prerequisite fails the test; it is never skipped.

## Style and checks

```sh
cd server
uv run --no-sync ruff check --fix
uv run --no-sync ruff format
cd api && uv run --no-sync mypy src scripts migrations tests --config-file pyproject.toml
```

Ensure all three pass before submitting.

## Code of Conduct

Please follow the [Code of Conduct](CODE_OF_CONDUCT.md).
