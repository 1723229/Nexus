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

## OpenDesign interface assets

The following front-end components adapt OpenDesign revision `b393040189833387f68fdff2db84375fbf09f38f`. The Apache 2.0 license is distributed in `web/public/licenses/OpenDesign-Apache-2.0.txt`.

- Skill directory, initials, detail reader and typography use `PluginsView.tsx`, `SkillDetailView.tsx` and `styles/home/plugin-marketplace-demo.css`. Nexus supplies registry versions, scope, attachments and draft editing.
- The home composer, resource chips, send and stop states adapt `HomeHero.tsx`, `ChatComposer.tsx`, and the corresponding home and chat styles. The in-chat plan disclosure adapts `chat/ExecutionShell.tsx` and consumes Nexus ACP task events. The dot-matrix loader includes Nexus reduced-motion support.
- The installed MCP list and template picker adapt `McpClientSection.tsx` and `styles/viewer/templates-plugins.css`. Authorization and publication use the Nexus API.
- The sign-in illustration is the original `apps/web/public/onboarding/registration-invite-art.webp`, also used in `EntryShell.tsx`. Nexus serves a local copy from `web/public/onboarding`.
- The shell and administrator controls follow `EntryNavRail.tsx` and `SettingsDialog.tsx`. Nexus supplies project membership, model and executor permissions, and provider validation.

Albert Sans is distributed with its SIL Open Font License in `web/public/fonts`.
