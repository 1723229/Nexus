import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { mkdir, writeFile } from "node:fs/promises";
import { join, relative, sep } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import translations from "../src/i18n/translation.json" with { type: "json" };

export { expect, test };

// A colored bar chart makes failed or empty image previews visible in screenshots.
export const sampleChartPng = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAANwAAACECAIAAAB05dJMAAAB20lEQVR42u3csW3CQBSA4edTVmAJFskIVLTUkSgyQ4pI1LRUjJBFGIIUdNQZIcJ+Z59839dzRtbPnQH7hvvzEdCS4hQgShAlogRRIkoQJaIEUYIoESWIElGCKFm5t9zhtoedc9qh2/maONqQcj+lFkmssyiS1pbKokha67Iokta6HH9NqchFfH99pIxz/Dw1e31ZFNlhkblDpUdSFNlhkY136cdzwj86kB2ltZvawZgpsXyDKBEliBJRgigRJYgSRIkoQZSIEkSJKEGUhG1biDU9Q2imVGS09qyWKBWpS1EiShAliBJRgigRJYgSUYIoESWIEkSJKEGUiBJEiShBlIjSKUCUIErCZgRhCwBWOlPaAkCUtgBAlCBKRAmiRJQgSkQJogRRIkoQJaIEUSJKECWiBFGCKBEliBJRgigRJYgSRIkoQZSIEkSJKOeTvqPk6AG9k/kN9+fjpRdsD7vpR/29/JgPGrfZv2cNdTtfLd+E7aWX/BTimhJEiShBlDA5yle/3tO5EcGYKbF8Q40oreBUTaXMeTAUWXf51iWV8ihLHRhF1vqio0vSkygtvAkUGVPup4z6d1vSZ4u1ooTw4zmiBFEiShAliBJRgigRJYgSUYIoEaVTgCjhH39OgHD0wLmAegAAAABJRU5ErkJggg==",
  "base64",
);

test.afterEach(async ({ page }, info) => {
  if (
    !process.env.NEXUS_E2E_GALLERY ||
    info.status !== "passed" ||
    page.isClosed() ||
    page.url() === "about:blank"
  )
    return;
  const slug = `${relative(info.project.testDir, info.file)}-${info.title}`
    .replaceAll(sep, "-")
    .replace(/[^\w\p{L}-]+/gu, "-")
    .slice(0, 90);
  await capturePlatformEvidence(page, `case-${slug}-${info.testId.slice(-8)}`, {
    case: info.title,
  });
});

export async function capturePlatformEvidence(
  page: Page,
  name: string,
  source: Record<string, unknown>,
  screenshot?: Buffer,
) {
  const gallery = process.env.NEXUS_E2E_GALLERY;
  if (!gallery) return;
  const directory = join(gallery, "platform-evidence");
  await mkdir(directory, { recursive: true });
  await writeFile(
    join(directory, `${name}.png`),
    screenshot ?? (await page.screenshot()),
  );
  await writeFile(
    join(directory, `${name}.json`),
    JSON.stringify(
      { ...source, capturedAt: new Date().toISOString(), url: page.url() },
      null,
      2,
    ),
  );
}

export function sandboxContainerId(conversationId: string): string {
  const deployment = process.env.SANDBOX_DEPLOYMENT;
  return execFileSync(
    "docker",
    [
      "ps",
      "-aq",
      "--filter",
      deployment
        ? `label=nexus.deployment=${deployment}`
        : "label=nexus.deployment",
      "--filter",
      `label=nexus.conversation=${conversationId}`,
    ],
    { encoding: "utf8" },
  ).trim();
}

/** Read just the adapter identifier from the isolated engine, with its session key kept inside the sandbox. */
export function runtimeExecutor(conversationId: string): string {
  const inspect = [
    "import json, os, sys, urllib.request",
    "req = urllib.request.Request('http://127.0.0.1:8000/api/conversations/' + sys.argv[1], headers={'x-session-api-key': os.environ['NEXUS_SESSION_API_KEYS_0']})",
    "with urllib.request.urlopen(req, timeout=10) as response: print(json.load(response)['agent']['acp_server'])",
  ].join("\n");
  return execFileSync(
    "docker",
    [
      "exec",
      sandboxContainerId(conversationId),
      "python",
      "-c",
      inspect,
      conversationId,
    ],
    { encoding: "utf8" },
  ).trim();
}

export function label(key: keyof typeof translations) {
  const words = [...new Set(Object.values(translations[key]))];
  return new RegExp(
    `^(?:${words.map((word) => word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})$`,
  );
}

type Role =
  | "admin"
  | "adminops"
  | "authuser"
  | "user"
  | "chatuser"
  | "voice"
  | "workbench"
  | "outsider";
type Account = { username: string; password: string };

function accountFor(role: Role): Account {
  const prefix = `NEXUS_E2E_${role.toUpperCase()}`;
  const file = process.env.NEXUS_E2E_ACCOUNTS;
  const account = file
    ? JSON.parse(readFileSync(file, "utf8").replace(/^\uFEFF/, "")).accounts?.[
        role === "user" ? "owner" : role === "voice" ? "member" : role
      ]
    : {
        username: process.env[`${prefix}_USERNAME`],
        password: process.env[`${prefix}_PASSWORD`],
      };
  if (!account?.username || !account.password) {
    throw new Error(
      `Provide the isolated ${role} account using ${prefix}_USERNAME and ${prefix}_PASSWORD, or NEXUS_E2E_ACCOUNTS.`,
    );
  }
  return account;
}

export async function login(
  page: Page,
  role: Role,
  { currentForm = false }: { currentForm?: boolean } = {},
): Promise<{ id: number; csrfToken: string }> {
  if (!process.env.WEB_BASE_URL)
    throw new Error("Set WEB_BASE_URL to the isolated test deployment.");
  const { username, password } = accountFor(role);
  if (!currentForm) await page.goto("/login");
  await page.getByTestId("login-username").fill(username);
  await page.getByTestId("login-password").fill(password);
  const [response] = await Promise.all([
    page.waitForResponse(
      (r) =>
        new URL(r.url()).pathname === "/api/v1/auth/login" &&
        r.request().method() === "POST",
    ),
    page.getByTestId("login-submit").click(),
  ]);
  expect(response.status(), `Login for ${role}`).toBe(200);
  const { csrf_token: csrfToken } = await response.json();
  const identity = await page.request.get("/api/v1/auth/check-auth");
  await expect(identity).toBeOK();
  const { user } = await identity.json();
  expect(user.username).toBe(username);
  expect(user.is_superuser).toBe(role === "admin" || role === "adminops");
  expect(typeof csrfToken).toBe("string");
  await expect(page.getByTestId("login-form")).not.toBeVisible({
    timeout: 30_000,
  });
  return { id: user.id, csrfToken };
}

/** Select a preconfigured, natively verified platform route using a distinct administrator session. */
export async function selectPlatformExecutor(
  page: Page,
  executor: "claude-code" | "codex",
  routeId?: number,
) {
  const { request } = await import("@playwright/test");
  const management = await request.newContext({
    baseURL: process.env.WEB_BASE_URL,
  });
  try {
    const session = await management.post("/api/v1/auth/login", {
      form: accountFor("admin"),
    });
    await expect(session).toBeOK();
    const headers = { "X-CSRF-Token": (await session.json()).csrf_token };
    const policy = await (await management.get("/api/execution-policy")).json();
    const routes = await (
      await management.get("/api/model-routes?scope=global")
    ).json();
    const candidate = routes.items.find(
      (r: { id: number; verified: boolean; tested_executor?: string }) =>
        r.verified &&
        r.tested_executor === executor &&
        (routeId === undefined || r.id === routeId),
    );
    expect(
      candidate,
      `The dedicated deployment needs a tested ${executor} route`,
    ).toBeDefined();
    if (
      policy.executor_id !== executor ||
      policy.active_route_id !== candidate.id
    ) {
      if (process.env.NEXUS_E2E_READ_ONLY_POLICY === "1")
        throw new Error(
          `Existing platform policy must select ${executor} for this run.`,
        );
      // A long suite can outlive a model's verification window. Refresh the real
      // native proof when the policy asks for it, without changing the credentials.
      const select = () =>
        management.put("/api/execution-policy", {
          headers,
          data: {
            executor_id: executor,
            expected_revision: policy.revision,
            route_id: candidate.id,
          },
        });
      let res = await select();
      if (
        res.status() === 409 &&
        (await res.json()).detail ===
          "Test a compatible platform model before switching executors."
      ) {
        const proof = await management.post(
          `/api/model-routes/${candidate.id}/probe`,
          {
            headers,
            data: {
              expected_revision: candidate.revision,
              executor_id: executor,
            },
            timeout: 200_000,
          },
        );
        await expect(proof).toBeOK();
        expect((await proof.json()).tested_executor).toBe(executor);
        res = await select();
      }
      await expect(res).toBeOK();
    }
    const current = await (
      await management.get("/api/execution-policy")
    ).json();
    expect(current.executor_id).toBe(executor);
    expect((await page.request.get("/api/model-routes/effective")).ok()).toBe(
      true,
    );
  } finally {
    const csrf = (await management.storageState()).cookies.find(
      (cookie) => cookie.name === "csrf_token",
    );
    try {
      if (csrf)
        await management.post("/api/v1/auth/logout", {
          headers: { "X-CSRF-Token": decodeURIComponent(csrf.value) },
        });
    } finally {
      await management.dispose();
    }
  }
}
