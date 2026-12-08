# Running the browser acceptance suite

Run `npm run test:e2e:all` to execute the platform browser suite, backend HTTP contracts, and twelve published-extension scenarios. Configure the accounts and services below and the [catalog dependencies](../catalog-e2e/README.md) first. `npm run test:e2e` runs the platform suite alone. See [coverage by feature](COVERAGE.md) for the operations asserted through the UI and the API-only or external boundaries.

The [ACP and workbench fixtures](acp-workbench.md) exercise real engine events, repository changes and browser snapshots. The Automations page tests also wait for the worker to execute an actual one-minute cron schedule and open its result conversation.

Run from `web` against a dedicated deployment. The suite uses the running web app, API, database, sandbox and model endpoints. Configure Claude Code and Codex with working model credentials. Wait for the model endpoints and the sandbox image to be ready.

The ACP lifecycle and sandbox profile tests use the Docker CLI to inspect their conversation's container. On a shared daemon, set `SANDBOX_DEPLOYMENT` to restrict the lookup to the API's deployment label.

```sh
npm ci
npx playwright install chromium
npm run test:e2e -- --list
```

Set `WEB_BASE_URL` to the web origin, including its port. The frontend must proxy the API and session WebSockets on this origin. Supply dedicated accounts through an untracked JSON file outside the repo using `NEXUS_E2E_ACCOUNTS`:

```json
{
  "accounts": {
    "admin": { "username": "qa-admin", "password": "<admin password>" },
    "owner": { "username": "qa-user", "password": "<ordinary user password>" },
    "chatuser": { "username": "qa-chat", "password": "<ordinary chat user password>" },
    "member": { "username": "qa-voice", "password": "<ordinary voice user password>" }
  }
}
```

Alternatively, set the `NEXUS_E2E_ADMIN_USERNAME` and `NEXUS_E2E_ADMIN_PASSWORD` environment variables and the corresponding pairs for `USER`, `CHATUSER` and `VOICE`. Use distinct accounts. To run with an installed Chrome, set `PLAYWRIGHT_CHANNEL=chrome`.

```powershell
$env:WEB_BASE_URL = 'http://127.0.0.1:61450'
$env:NEXUS_E2E_ACCOUNTS = 'C:\qa\accounts.json'
npm run test:e2e
npm run test:e2e -- e2e/extensions.spec.ts
```

The history tests observe real WebSocket deltas and visible text changes, upload a file through the picker, reopen a stopped sandbox and append an event during delivery of the first history page. They expect the current engine to include `tail_seq` on that page. For a compatibility run targeting an older sandbox image, set `NEXUS_E2E_HISTORY_PROTOCOL=legacy` and run `e2e/conversation-history.spec.ts`. Clear that variable for the normal release gate.

### Sandbox acceptance

Use the running Nexus deployment with recent migrations and verified routes for both Claude Code and Codex. Set `SANDBOX_DEPLOYMENT` to its container ownership label, `NEXUS_E2E_API_CONTAINER` to its API container name, and `NEXUS_TEST_SANDBOX_IMAGE` to the image under acceptance. The lifecycle suite checks that new test conversations use that image. The `authuser` account must have no active sandboxes before these tests, and the platform must have at least two slots free. Fault cases modify files only in a newly created test conversation after its sandbox stops. The worker reconciliation cases remove their own test containers and create one labeled orphan for the worker to stop.

```sh
npm run test:e2e -- e2e/sandbox-lifecycle.spec.ts e2e/runtime-opening.spec.ts e2e/conversation-history.spec.ts e2e/admin-sandbox.spec.ts e2e/acp-lifecycle.spec.ts e2e/project-history-access.spec.ts e2e/scheduled-chat.spec.ts e2e/automations.spec.ts
npm run test:e2e:api -- api-e2e/message-delivery.spec.ts
npm run test:e2e -- e2e/sandbox-review.spec.ts e2e/new-conversation-entry.spec.ts
npm run test:e2e -- e2e/delivery.spec.ts e2e/home-launch.spec.ts
```

The last command adds controlled transport and startup faults. Its success and retry paths use real file uploads and model turns.

Record the executor and model route configured before the run so you can restore them after the tests that switch between adapters.

Project and conversation controls are exercised with isolated workspaces. Git menu actions are verified by inspecting the generated draft and checking that the event count stays unchanged. The scheduled-chat tests need the platform schedule MCP enabled for new private chats and use annual schedules. The voice tests require the deployment's ASR and TTS services.

The extension tests exercise scope filters, the same definition bound in two scopes, different same-name definitions, persistence, role permissions and CRUD. They publish temporary invoice review skills and register a sandbox-local STDIO MCP using the Python MCP SDK bundled in the sandbox. Each provider receives a fresh conversation before and after disabling the account's overrides. The tests assert both the final answer and the completed tool events, including the returned invoice total. The fixture uses private randomized approval references and distinct tax rates so selecting the wrong binding fails the assertions.

The voice suite requires an origin on localhost or HTTPS with real ASR and TTS enabled. It synthesizes a short Chinese WAV through the configured service and supplies it to Chromium's native microphone emulator. A live test edits the resulting transcript, sends it to the model and exercises playback of new and historical replies. Separate tests use controlled network errors, empty or damaged responses and media events to check cancellation, retries, capability changes and navigation during pending requests.

The sidebar test requires account registration. It creates two disposable accounts and a private project, checks the exact visible conversation IDs before bulk confirmation, and verifies another account's conversation survives. It deactivates both disposable accounts after cleanup.

Fresh extension definitions use unique names and are cleaned up by their creators. Model runs consume tokens. A failed test produces a screenshot in Playwright's output directory. Missing credentials and an empty test selection fail the command.

The admin/settings suite needs two additional isolated accounts: `accounts.adminops` (administrator, using platform defaults) and `accounts.authuser` (ordinary user, initially using platform defaults for both adapters). The corresponding environment-variable prefixes are `NEXUS_E2E_ADMINOPS_` and `NEXUS_E2E_AUTHUSER_`. Set `NEXUS_E2E_MODEL_KEY` to a model credential that works with the two configured QA defaults, or pass separate `NEXUS_E2E_CODEX_KEY` and `NEXUS_E2E_CLAUDE_CODE_KEY`. Do not commit these credentials. The tests temporarily select a working default endpoint and sandbox profile, restore the prior defaults and remove the records they created. Use the normal single-worker suite on the dedicated deployment. Its scoped Docker image store should be reclaimed when that deployment is retired.

The extension detail tests exercise real versioned Skill files and the HTTP MCP connection test. The API must be able to reach `https://mcp.deepwiki.com/mcp`, or set `NEXUS_E2E_PUBLIC_MCP_URL` to a public Streamable HTTP MCP endpoint with at least one available tool. The error case calls a nonexistent path at the same public origin.


The external catalog is a separate Playwright configuration with 12 real publisher scenarios and its own environment prerequisites. See [external catalog setup](../catalog-e2e/README.md) and run `npm run test:e2e:catalog` in addition to the core suite.

Set `NEXUS_E2E_REPORT_DIR` to an output directory to retain separate Playwright JSON results for the platform, API and catalog runs. The final status of each case, its steps and its duration are recorded there.

The API access-control test provisions its own disposable account, role, key, tier and rate rule. Tier and rule creation have no public creation route, so supply the Docker name of the isolated PostgreSQL fixture as `NEXUS_E2E_PG_CONTAINER`. This container must carry the QA label `nexus.qa`. The runner needs Docker CLI access and the test database's psql credentials. The defaults for `NEXUS_E2E_PG_USER` and `NEXUS_E2E_PG_DB` are both `qa`. It seeds and removes only its randomly named rows. All app operations, including both 429 responses, role membership changes, key revocation and password change, go through the normal REST endpoints.

The API contract suite runs independently with `npm run test:e2e:api`. Set `NEXUS_E2E_API_URL` to the direct QA backend origin for health and OpenAPI checks, and `NEXUS_E2E_PG_CONTAINER` to its explicitly labeled disposable PostgreSQL test container for tier/rate-limit fixture setup. Set `NEXUS_E2E_PG_USER` and `NEXUS_E2E_PG_DB` if the fixture uses custom credentials or database names as described in the suite. The project withdrawal endpoint is exercised through HTTP because the current page exposes cancellation only before submission.

The email browser test requires `NEXUS_E2E_MAILPIT_URL` for a dedicated local Mailpit server, plus the deployment's SMTP sender and email worker pointed at that same mailbox. The test uses a disposable account and verifies actual verification, reset and address change messages in an independent browser context. Use a fresh fixture database for repeated runs within an hour because email change requests have a per-IP budget. The test is skipped when the mailbox URL is absent.

The idle-session case waits for the API's actual idle timeout, with a browser context that keeps its session cookie. It uses the default 30 minutes unless `NEXUS_E2E_IDLE_TIMEOUT_MINUTES` matches a different `SESSION_TIMEOUT_MINUTES`. For a shorter run, point `NEXUS_E2E_IDLE_WEB_URL` at a separate QA frontend/API pair configured with a one-minute timeout and set `NEXUS_E2E_IDLE_TIMEOUT_MINUTES=1`. Repeated complete runs on a shared test IP can exhaust the verification-email quota. Allow its hourly window to expire before rerunning the real email cases.


### OpenDesign interaction review

`e2e/settings-interactions.spec.ts` exercises the desktop and mobile login, avatar menus, account provisioning and revocation, personal settings and native model verification. Run it against a dedicated deployment with a verified global route. Supply `NEXUS_E2E_MODEL_URL`, `NEXUS_E2E_MODEL` and `NEXUS_E2E_MODEL_KEY` for the provider used in the test. Set `NEXUS_UI_GALLERY` to an output directory for the screenshots and visible control inventories. Credentials belong in the runner environment.

To build the local side-by-side gallery, pass the evidence directory and the OpenDesign reference directory (containing `screens.json` and `screens/`) to `node scripts/ui-review-gallery.mjs`. The index keeps the reference IDs, direct image links, and the tested state for each capture. `npm run test:e2e:all` runs the platform, API and published catalog suites.
