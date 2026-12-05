import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";
import translations from "../src/i18n/translation.json" with { type: "json" };

export { expect, test };

export function sandboxContainerId(conversationId: string): string {
  const deployment = process.env.SANDBOX_DEPLOYMENT;
  return execFileSync(
    "docker",
    [
      "ps", "-aq",
      "--filter", deployment ? `label=nexus.deployment=${deployment}` : "label=nexus.deployment",
      "--filter", `label=nexus.conversation=${conversationId}`,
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

type Role = "admin" | "adminops" | "authuser" | "user" | "chatuser" | "voice";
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
): Promise<{ id: number; csrfToken: string }> {
  if (!process.env.WEB_BASE_URL)
    throw new Error("Set WEB_BASE_URL to the isolated test deployment.");
  const { username, password } = accountFor(role);
  await page.goto("/login");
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
  await expect(page.getByTestId("login-form")).not.toBeVisible();
  return { id: user.id, csrfToken };
}
