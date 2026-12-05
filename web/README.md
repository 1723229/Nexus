# Nexus web

The browser client of Nexus: conversations with coding agents, projects, skills, MCP servers, scheduled tasks and the model settings. It talks only to the Nexus API (`/api` and `/sockets`), with the session cookie.

Built from Agent Canvas (MIT, see `../docs/THIRD_PARTY_NOTICES.md`) and trimmed to what Nexus uses.

## Develop

```sh
npm ci --ignore-scripts
cp .env.sample .env      # points the dev proxy at the API
npm run dev              # http://127.0.0.1:3001
```

## Check

```sh
npm run typecheck
npm test
npm run build
```

For browser layout regressions, point `WEB_BASE_URL` at an isolated Nexus deployment with the current API. Set `NEXUS_E2E_ADMIN_USERNAME` / `NEXUS_E2E_ADMIN_PASSWORD` and `NEXUS_E2E_USER_USERNAME` / `NEXUS_E2E_USER_PASSWORD` to dedicated test accounts, then run:

```sh
npx playwright install chromium
npm run test:e2e -- e2e/visual-layout.spec.ts
```

The suite creates and removes a temporary project. It checks mobile and desktop layout, theme application, dialog scrolling, localized navigation, and the admin-only state in Chromium.

`src/i18n/translation.json` holds every text; run `npm run make-i18n` after changing it (the scripts do). `scripts/add-i18n-keys.py` adds keys with English and Chinese text.
