# Third-party code

Nexus includes code taken from the projects below. Each keeps its own license and copyright notice; the
copies of those licenses are in the places named here. Nothing was taken from a project whose license is
not listed.

## Application template

- What: the FastAPI application skeleton in `server/api` (accounts, roles, tiers, rate limits, API keys and
  the layout of the modules).
- Origin: FastAPI-boilerplate by Igor Magalhães.
- License: MIT. The copyright line is kept in [`LICENSE.md`](../LICENSE.md).

## Session engine

- What: the three packages under `server/agent` (`sdk`, `tools`, `server`), and the 42 regression tests in
  `server/agent/tests` that cover the session, ACP and persistence code.
- Origin: the OpenHands `software-agent-sdk` repository, commit `7b954a3e`, packages `openhands-sdk`,
  `openhands-tools` and `openhands-agent-server`, version 1.65.0.
- License: MIT, Copyright (c) 2026 OpenHands contributors. The license text is `server/agent/LICENSE`.
- Changes: taken once and then maintained here, not synchronised with the origin. Parts Nexus does not use
  were removed (the project coordinator, hooks, plugins, vscode, telemetry, the docker runtime, the public
  skill library and several tools), the Python packages are named `nexus.sdk`, `nexus.tools` and
  `nexus.agent_server`, and the environment variables use the `NEXUS_` prefix. The origin's own project and
  lock files are kept in `server/agent/UPSTREAM` for reference only.

## Web client

- What: the application in `web`.
- Origin: the OpenHands `agent-canvas` repository (OpenHands/Canvas), commit
  `9aa6c2c3643b27ba617797cef9a51527dcef4330` of 2026-11-30.
- License: MIT, Copyright (c) 2025 OpenHands contributors. The license text is `web/LICENSE`.
- Changes: taken once and then maintained here. Pages and modules Nexus does not use were removed, the
  requests go to the Nexus API with a cookie session, and a sign-in page was added.

## TypeScript client

- What: the typed client of the engine's API, in `web/vendor/client`.
- Origin: `clients/typescript` of the same `software-agent-sdk` repository, commit `7b954a3e`, the committed
  version without the uncommitted local changes the working copy had.
- License: MIT, Copyright (c) 2025 OpenHands. The license text is `web/vendor/client/LICENSE`.
- Changes: type re-exports were made `export type` so the files transpile one by one; the HTTP client sends
  the session cookie and the CSRF header.

## Read for ideas only

- The enterprise directory of OpenHands-cloud is under the PolyForm license. It was read to understand how
  sandboxes are started and stopped; no line of it was copied.
- The scheduler in the OpenHands `automation` repository (MIT) was read for how due jobs are chosen and when
  a job is switched off; the code here was written for Postgres and this project's layers, not copied.
