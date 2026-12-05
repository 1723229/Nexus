import { randomUUID } from "node:crypto";
import { type APIRequestContext, type Page } from "@playwright/test";
import { expect, login, test } from "./fixtures";

function freshAccount() {
  const username = "qaacct" + randomUUID().slice(0, 8);
  return {
    username,
    email: username + "@example.org",
    password: "Qa9!" + randomUUID(),
  };
}

test("registration rejects a weak password and an existing username in the form", async ({
  page,
}) => {
  await login(page, "user");
  const identity = await page.request.get("/api/v1/auth/check-auth");
  const username = (await identity.json()).user.username;
  await page.getByTestId("sidebar-sign-out").click();
  await expect(page.getByTestId("login-form")).toBeVisible();
  await page.getByTestId("login-toggle").click();
  const other = freshAccount();
  for (const [name, password, status] of [
    [other.username, "a", 422],
    [username, other.password, 409],
  ] as const) {
    await page.getByTestId("login-name").fill(other.username);
    await page.getByTestId("login-email").fill(other.email);
    await page.getByTestId("login-username").fill(name);
    await page.getByTestId("login-password").fill(password);
    const [response] = await Promise.all([
      page.waitForResponse(
        (r) =>
          new URL(r.url()).pathname === "/api/v1/users/" &&
          r.request().method() === "POST",
      ),
      page.getByTestId("login-submit").click(),
    ]);
    expect(response.status()).toBe(status);
    await expect(page.getByTestId("login-error")).toBeVisible();
    expect(
      (await (await page.request.get("/api/v1/auth/check-auth")).json())
        .authenticated,
    ).toBe(false);
  }
});

async function signUp(page: Page, account: ReturnType<typeof freshAccount>) {
  await page.goto("/login?next=/projects");
  await page.getByTestId("login-toggle").click();
  await page.getByTestId("login-name").fill(account.username);
  await page.getByTestId("login-email").fill(account.email);
  await page.getByTestId("login-username").fill(account.username);
  await page.getByTestId("login-password").fill(account.password);
  const [response] = await Promise.all([
    page.waitForResponse(
      (r) =>
        new URL(r.url()).pathname === "/api/v1/users/" &&
        r.request().method() === "POST",
    ),
    page.getByTestId("login-submit").click(),
  ]);
  expect(response.status()).toBe(201);
  await expect(page.getByTestId("projects-page")).toBeVisible();
}

async function signIn(
  page: Page,
  account: ReturnType<typeof freshAccount>,
  status = 200,
) {
  await page.getByTestId("login-username").fill(account.username);
  await page.getByTestId("login-password").fill(account.password);
  const [r] = await Promise.all([
    page.waitForResponse(
      (r) =>
        new URL(r.url()).pathname === "/api/v1/auth/login" &&
        r.request().method() === "POST",
    ),
    page.getByTestId("login-submit").click(),
  ]);
  expect(r.status()).toBe(status);
  if (status === 200)
    await expect(page.getByTestId("projects-page")).toBeVisible();
  else await expect(page.getByTestId("login-error")).toBeVisible();
}

async function csrf(page: Page) {
  const cookie = (await page.context().cookies()).find(
    (c) => c.name === "csrf_token",
  );
  expect(cookie).toBeDefined();
  return { "X-CSRF-Token": decodeURIComponent(cookie!.value) };
}

async function deactivate(
  api: APIRequestContext,
  user: ReturnType<typeof freshAccount>,
) {
  const login = await api.post("/api/v1/auth/login", {
    form: { username: user.username, password: user.password },
  });
  expect(login.status(), "authenticate disposable account for teardown").toBe(
    200,
  );
  expect(
    (
      await api.delete("/api/v1/users/" + user.username, {
        headers: { "X-CSRF-Token": (await login.json()).csrf_token },
      })
    ).status(),
  ).toBe(200);
}

async function armRevokedForm(page: Page) {
  await page.goto("/projects?new=1");
  await page.getByTestId("project-name").fill("Pending QA project");
}

async function assertRevokedForm(page: Page) {
  const [r] = await Promise.all([
    page.waitForResponse(
      (r) =>
        new URL(r.url()).pathname === "/api/v1/projects" &&
        r.request().method() === "POST",
    ),
    page.getByTestId("project-save").click(),
  ]);
  expect(r.status()).toBe(401);
  await expect(page.getByTestId("login-form")).toBeVisible();
  expect(new URL(page.url()).searchParams.get("next")).toMatch(
    /^\/projects(?:\?|$)/,
  );
}

test("revoking one browser device denies its pending write; a new login cannot see the previous owner's cached project", async ({
  page,
  browser,
  baseURL,
}) => {
  if (!baseURL) throw Error("Set WEB_BASE_URL.");
  const other = await browser.newContext({ baseURL }),
    device = await other.newPage();
  const owner = freshAccount(),
    stranger = freshAccount();
  const registered: ReturnType<typeof freshAccount>[] = [];
  let pid: number | undefined;
  try {
    await signUp(device, stranger);
    registered.push(stranger);
    await device.getByTestId("sidebar-sign-out").click();
    await signUp(page, owner);
    registered.push(owner);
    const title = "Private " + randomUUID();
    const r = await page.request.post("/api/v1/projects", {
      headers: await csrf(page),
      data: { name: title, visibility: "private" },
    });
    expect(r.status()).toBe(201);
    pid = (await r.json()).id;
    await page.reload();
    await expect(page.getByText(title, { exact: true })).toBeVisible();
    await armRevokedForm(page);
    await device.goto("/login?next=/projects");
    await signIn(device, owner);
    const sessions = await (
      await device.request.get("/api/v1/auth/sessions")
    ).json();
    expect(sessions).toHaveLength(2);
    const target = sessions.find((s: { current: boolean }) => !s.current);
    expect(
      (
        await device.request.delete("/api/v1/auth/sessions/" + target.id, {
          headers: await csrf(device),
        })
      ).ok(),
    ).toBe(true);
    await assertRevokedForm(page);
    await page.evaluate((text) => {
      new MutationObserver(() => {
        if (document.body.innerText.includes(text))
          document.body.dataset.exposedPreviousProject = "yes";
      }).observe(document.body, {
        childList: true,
        characterData: true,
        subtree: true,
      });
    }, title);
    await signIn(page, stranger);
    await expect(page.getByText(title, { exact: true })).toHaveCount(0);
    expect(
      await page.locator("body").getAttribute("data-exposed-previous-project"),
    ).toBeNull();
    expect((await page.request.get("/api/v1/projects/" + pid)).status()).toBe(
      404,
    );
    expect((await device.request.get("/api/v1/projects/" + pid)).status()).toBe(
      200,
    );
  } finally {
    try {
      if (pid)
        await expect(
          await device.request.delete("/api/v1/projects/" + pid, {
            headers: await csrf(device),
          }),
        ).toBeOK();
      for (const user of registered) await deactivate(device.request, user);
    } finally {
      await other.close();
    }
  }
});

test("remembered sessions have a persistent HttpOnly cookie, refresh CSRF and can sign out every device", async ({
  page,
  browser,
  baseURL,
}) => {
  if (!baseURL) throw Error("Set WEB_BASE_URL");
  const other = await browser.newContext({ baseURL }),
    second = await other.newPage();
  const user = freshAccount();
  let created = false;
  try {
    await signUp(page, user);
    created = true;
    await second.goto("/login?next=/projects");
    await signIn(second, user);
    const initialSession = (await page.context().cookies()).find(
      (c) => c.name === "session_id",
    );
    expect(initialSession?.httpOnly).toBe(true);
    expect(initialSession!.expires).toBeGreaterThan(Date.now() / 1000);
    const fresh = await page.request.post("/api/v1/auth/csrf/refresh");
    expect(fresh.status()).toBe(200);
    const token = (await fresh.json()).csrf_token;
    expect(typeof token).toBe("string");
    const currentSession = (await page.context().cookies()).find(
      (c) => c.name === "session_id",
    );
    expect(currentSession?.value === initialSession?.value).toBe(true);
    const ended = await page.request.post("/api/v1/auth/logout-all", {
      headers: { "X-CSRF-Token": token },
    });
    expect(ended.ok()).toBe(true);
    for (const device of [page, second]) {
      expect((await device.request.get("/api/v1/users/me")).status()).toBe(401);
      await device.goto("/projects");
      await expect(device.getByTestId("login-form")).toBeVisible();
    }
  } finally {
    try {
      if (created) await deactivate(page.request, user);
    } finally {
      await other.close();
    }
  }
});
