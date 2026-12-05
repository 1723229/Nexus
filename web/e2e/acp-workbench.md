# ACP lifecycle and workbench acceptance

Run from `web` with the base URL, accounts and browser channel described in [the suite guide](README.md).

```sh
npm run test:e2e -- acp-lifecycle.spec.ts workbench-data.spec.ts
```

The lifecycle tests use both installed ACP providers. Each provider must advertise at least one alternate model with thinking-effort choices. The test interrupts an actual foreground tool call, sends a replacement turn, resumes a second interrupted turn through the play control, and checks the stored log for late events. The model and effort selectors are exercised through the UI and checked against the engine's actual state.

Keep the Docker CLI pointed at the isolated deployment's daemon. The test uses the deployment and conversation labels with `docker ps` to verify that the status menu removes its container, then checks that reopening preserves the chat ID and assigns a new container ID.

The Git test requires a checkout containing public project root commit `377b16a61602516f85129db91d12c6efa473e26f` and a local Git executable. It streams this existing object pack into its own disposable conversation, reads the committed LICENSE diff, uploads a modified LICENSE, and checks the uncommitted diff. No remote credentials are needed.

The screenshot test registers a temporary, per-user STDIO MCP backed by [capture-mcp.py](fixtures/capture-mcp.py). It sends the model a unique URL. Its two tool operations navigate a separate Playwright context to the fixture page and return an actual PNG. The workbench must render those exact bytes, display the same address, and open the real page in a separate browser tab. This fixture exercises browser-tool integration on both ACP channels.

The screenshot runner and its browser must share loopback. Docker Desktop sandboxes reach the runner through `host.docker.internal` by default. On other networks, set `NEXUS_E2E_SANDBOX_HOST` to the runner address reachable from the sandbox and `NEXUS_E2E_CALLBACK_BIND` to its private test interface address. The callback uses an ephemeral port and an unguessable path. Its browser can open only the generated fixture URL. Test servers, browser contexts, conversations and registry entries are cleaned up at the end.
