import path from 'node:path';
import playwrightTest from 'playwright/test';

const { defineConfig, devices } = playwrightTest;

/**
 * The browser tests: a real browser against the real API, with nothing intercepted. One config for all of them.
 *
 * By default it starts what it needs: the API on the test-stack PostgreSQL and Redis with the scripted agent as the provider
 * (tests/e2e/serve_api.py), and the dev server in front of it, on ports of their own (E2E_API_PORT, E2E_WEB_PORT) so a dev
 * setup that is running is left alone. The test stack has to be up first:
 *   docker compose -f backend/tests/stack/docker-compose.yml up -d --wait postgres redis
 *
 * To run against services that are already running (a real dsh, say), set E2E_BASE_URL to the page, E2E_API_URL to the API and
 * E2E_EMAIL / E2E_PASSWORD to an account of it; nothing is started then. Run it from frontend/:
 *   npx playwright test                                  the scripted-agent suite (session.spec.ts)
 *   E2E_SPECS="real-backend" E2E_BASE_URL=... npx playwright test   the specs that need a real backend and its account
 * The paths are absolute and quoted because the shell that starts a web server is cmd on Windows.
 */
const root = path.resolve(process.cwd(), '..');
const python =
  process.env.E2E_PYTHON ??
  path.join(root, '.venv', process.platform === 'win32' ? 'Scripts' : 'bin', process.platform === 'win32' ? 'python.exe' : 'python');
const serveApi = path.join(root, 'backend', 'tests', 'e2e', 'serve_api.py');

const external = process.env.E2E_BASE_URL != null;
const apiPort = process.env.E2E_API_PORT ?? '8100';
const webPort = process.env.E2E_WEB_PORT ?? '5273';
const baseURL = process.env.E2E_BASE_URL ?? `http://127.0.0.1:${webPort}`;

export default defineConfig({
  testDir: './tests',
  /** The scripted-agent suite by default; the specs that need a real backend and its account are named with E2E_SPECS. */
  testMatch: process.env.E2E_SPECS != null ? new RegExp(process.env.E2E_SPECS) : /session\.spec\.ts/,
  timeout: 120_000,
  expect: { timeout: 30_000 },
  fullyParallel: false,
  workers: 1,
  reporter: [['list']],
  use: {
    baseURL,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  webServer: external
    ? undefined
    : [
        {
          command: `"${python}" "${serveApi}" ${apiPort}`,
          url: `http://127.0.0.1:${apiPort}/health`,
          env: { E2E_WEB_PORT: webPort },
          reuseExistingServer: false,
          timeout: 180_000,
        },
        {
          command: `npm run dev -- --host 127.0.0.1 --port ${webPort} --bypass-lock`,
          url: `http://127.0.0.1:${webPort}`,
          env: { BACKEND_PORT: apiPort, HOST: '127.0.0.1' },
          reuseExistingServer: false,
          timeout: 180_000,
        },
      ],
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
});
