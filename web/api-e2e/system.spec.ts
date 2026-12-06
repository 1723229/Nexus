import { randomUUID } from "node:crypto";
import { capturePlatformEvidence, expect, login, test } from "../e2e/fixtures";

test("an idle server session expires while the browser still has its cookie", async ({
  browser,
}) => {
  const baseURL =
    process.env.NEXUS_E2E_IDLE_WEB_URL || process.env.WEB_BASE_URL;
  if (!baseURL) throw Error("Set WEB_BASE_URL to the QA web origin.");
  const minutes = Number(process.env.NEXUS_E2E_IDLE_TIMEOUT_MINUTES || 30);
  if (!Number.isSafeInteger(minutes) || minutes < 1)
    throw Error("Use the tested API's positive SESSION_TIMEOUT_MINUTES.");
  const idleMs = minutes * 60_000 + 2_000;
  test.setTimeout(idleMs + 90_000);
  const context = await browser.newContext({ baseURL });
  const page = await context.newPage();
  const username = "qaidle" + randomUUID().slice(0, 8);
  const password = "Qa9!" + randomUUID();
  const form = { username, password, remember_me: "false" };
  let registered = false;
  try {
    const created = await context.request.post("/api/v1/users/", {
      data: {
        username,
        name: username,
        email: username + "@example.org",
        password,
      },
    });
    expect(created.status()).toBe(201);
    registered = true;
    await expect(
      await context.request.post("/api/v1/auth/login", { form }),
    ).toBeOK();
    await expect(await context.request.get("/api/v1/users/me")).toBeOK();
    const session = (await context.cookies()).find(
      (c) => c.name === "session_id",
    );
    expect(session?.httpOnly).toBe(true);
    expect(session?.expires).toBe(-1);
    // Leave the page on about:blank so background requests cannot renew activity.
    // Polling the server here would itself extend the idle window.
    await new Promise((resolve) => setTimeout(resolve, idleMs));
    expect(
      (await context.cookies()).some(
        (c) => c.name === "session_id" && c.value === session?.value,
      ),
    ).toBe(true);
    expect((await context.request.get("/api/v1/users/me")).status()).toBe(401);
    await page.goto("/projects");
    await expect(page.getByTestId("login-form")).toBeVisible();
    expect(new URL(page.url()).searchParams.get("next")).toMatch(
      /^\/projects(?:\?|$)/,
    );
    await capturePlatformEvidence(page, "account-idle-session-expired", {
      timeoutMinutes: minutes,
      retainedHttpOnlyCookie: true,
      protectedResponse: 401,
    });
  } finally {
    try {
      if (registered) {
        const login = await context.request.post("/api/v1/auth/login", {
          form,
        });
        await expect(login).toBeOK();
        await expect(
          await context.request.delete("/api/v1/users/" + username, {
            headers: { "X-CSRF-Token": (await login.json()).csrf_token },
          }),
        ).toBeOK();
      }
    } finally {
      await context.close();
    }
  }
});

test("a signed-in user can discover tools before saving a public MCP server", async ({
  page,
}) => {
  const { csrfToken } = await login(page, "user");
  const response = await page.request.post("/api/mcp/test", {
    headers: { "X-CSRF-Token": csrfToken },
    data: {
      server: {
        type: "http",
        url:
          process.env.NEXUS_E2E_PUBLIC_MCP_URL ||
          "https://mcp.deepwiki.com/mcp",
      },
      timeout: 20,
    },
  });
  await expect(response).toBeOK();
  const result = await response.json();
  expect(result.ok, result.error_kind).toBe(true);
  expect(result.tools).toContainEqual(expect.stringMatching(/\S/));
});

test("renaming a personal skill persists across registry list and detail reads", async ({
  page,
}) => {
  const { csrfToken } = await login(page, "user");
  const headers = { "X-CSRF-Token": csrfToken };
  const base = "/api/skills";
  const name = `qa-label-${randomUUID()}`;
  const create = await page.request.post(base, {
    headers,
    data: {
      name,
      scope: "user",
      description: "QA name persistence",
      content: "Summarize the attached text.",
    },
  });
  expect(create.status()).toBe(201);
  const id = (await create.json()).id;
  try {
    const changed = await page.request.patch(`${base}/${id}`, {
      headers,
      data: { name: name + "-updated" },
    });
    await expect(changed).toBeOK();
    const detail = await page.request.get(`${base}/${id}`);
    await expect(detail).toBeOK();
    expect((await detail.json()).name).toBe(name + "-updated");
    const list = await page.request.get(base);
    await expect(list).toBeOK();
    expect(await list.json()).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ id, name: name + "-updated" }),
      ]),
    );
  } finally {
    await expect(
      await page.request.delete(`${base}/${id}`, { headers }),
    ).toBeOK();
  }
});

test("the QA API reports live and ready and publishes its contract", async ({
  request,
}) => {
  const origin = process.env.NEXUS_E2E_API_URL;
  if (!origin)
    throw new Error(
      "Set NEXUS_E2E_API_URL to the direct HTTP origin of the QA API.",
    );
  for (const [path, status] of [
    ["/health", "healthy"],
    ["/health/ready", "ready"],
  ]) {
    const response = await request.get(new URL(path, origin).href);
    expect(response.status()).toBe(200);
    expect(await response.json()).toEqual({ status });
  }
  const response = await request.get(new URL("/openapi.json", origin).href);
  await expect(response).toBeOK();
  const contract = await response.json();
  expect(contract.openapi).toMatch(/^3\./);
  for (const [path, method] of [
    ["/api/conversations", "post"],
    ["/api/schedules", "post"],
    ["/api/skills", "get"],
    ["/api/mcp/servers", "get"],
  ]) {
    expect(contract.paths[path]?.[method]?.operationId).toBeTruthy();
  }
});
