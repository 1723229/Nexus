# Nexus

Nexus is a multi-user platform for running coding agents (Claude Code and Codex, over ACP) in isolated sandboxes. It has projects with member roles, skills and MCP servers scoped globally or per user, model endpoints set by an administrator, and scheduled (cron) tasks.

This repository is under construction. The design and milestones are tracked outside the repository for now.

## Layout

```text
nexus/
├── server/                 # the Python workspace: its own pyproject.toml and uv.lock
│   ├── api/                # API and worker (FastAPI, Postgres, Redis, taskiq)
│   └── agent/              # the session engine that runs inside a sandbox (sdk, tools, server)
├── web/                    # the web client
├── deploy/                 # compose file, scripts, data/ and the Dockerfiles (images/api, images/sandbox)
├── tools/                  # repository tooling (removal_drill)
├── docs/                   # contributing notes, third-party notices
├── LICENSE.md
└── README.md
```

## Run it

See [`deploy/README.md`](deploy/README.md): `deploy/script/start.sh` starts the whole stack on one host.

## Develop the API

```bash
cd server
uv sync --all-packages --all-extras
cp api/.env.example api/.env
cd api
uv run --no-sync alembic upgrade head
uv run --no-sync fastapi dev src/interfaces/main.py
```

Tests:

```bash
cd server/api && uv run --no-sync pytest
```

## License

[MIT](LICENSE.md). Third-party code and its licenses are listed in [docs/THIRD_PARTY_NOTICES.md](docs/THIRD_PARTY_NOTICES.md).
