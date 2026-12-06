import { randomUUID } from "node:crypto";
import {
  type APIRequestContext,
  type Page,
  type Response,
} from "@playwright/test";
import { capturePlatformEvidence, expect, login, test } from "./fixtures";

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
  const existing = freshAccount();
  await signUp(page, existing);
  const username = existing.username;
  try {
    await page.getByTestId("account-menu").click();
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
  } finally {
    await deactivate(page.request, existing);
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

test("email verification, password reset and address change finish through SMTP links", async ({
  page,
  browser,
  baseURL,
}) => {
  const mailbox = process.env.NEXUS_E2E_MAILPIT_URL;
  test.skip(!mailbox, "The isolated SMTP mailbox URL is required.");
  if (!mailbox || !baseURL)
    throw new Error("Provide the test web and isolated Mailpit origins.");
  const account = freshAccount();
  const nextAddress = `changed-${account.email}`;
  const nextPassword = freshAccount().password;
  const otherDevice = await browser.newContext({ baseURL });
  const fromMail = await browser.newContext({ baseURL });
  const mailboxPage = await fromMail.newPage();
  let password = account.password;
  const post = (path: string) => (response: Response) =>
    new URL(response.url()).pathname === `/api/v1/auth/${path}` &&
    response.request().method() === "POST";
  const form = () => mailboxPage.locator("main form");
  const submit = () => form().locator('button[type="submit"]');
  async function followMail(address: string, path: string) {
    let route = "";
    await expect
      .poll(
        async () => {
          const listed = await page.request.get(`${mailbox}/api/v1/messages`);
          await expect(listed).toBeOK();
          const { messages } = (await listed.json()) as {
            messages: { ID: string; To: { Address: string }[] }[];
          };
          for (const message of messages.filter((item) =>
            item.To.some((recipient) => recipient.Address === address),
          )) {
            const read = await page.request.get(
              `${mailbox}/api/v1/message/${message.ID}`,
            );
            await expect(read).toBeOK();
            const { Text = "" } = (await read.json()) as { Text?: string };
            for (const raw of Text.match(/https?:\/\/[^\s]+/g) ?? []) {
              const candidate = new URL(raw);
              if (
                candidate.origin === new URL(baseURL!).origin &&
                candidate.pathname === path &&
                candidate.searchParams.has("token")
              )
                route = candidate.href;
            }
          }
          return route.length > 0;
        },
        { timeout: 30_000 },
      )
      .toBe(true);
    await mailboxPage.goto(route);
  }
  async function reloadAccount() {
    await page.goto("/settings/account");
    return page.getByTestId("account-email-status");
  }
  try {
    await signUp(page, account);
    const status = await reloadAccount();
    await expect(status).toHaveAttribute("data-verified", "false");
    const request = page.waitForResponse(post("email/verify-request"));
    await page.getByTestId("account-email-verify").click();
    expect((await request).ok()).toBe(true);
    await followMail(account.email, "/verify-email");
    const confirmed = mailboxPage.waitForResponse(post("email/verify-confirm"));
    await submit().click();
    expect((await confirmed).ok()).toBe(true);
    await expect(form().getByRole("status")).toBeVisible();
    await mailboxPage.reload();
    await submit().click();
    await expect(form().getByRole("alert")).toBeVisible();
    await reloadAccount();
    await expect(status).toHaveAttribute("data-verified", "true");
    await expect(page.getByTestId("account-email-verify")).toHaveCount(0);
    await capturePlatformEvidence(page, "account-email-verified", {
      flow: "SMTP verification link confirmed",
    });

    await mailboxPage.goto("/forgot-password");
    await form().locator("input[name=email]").fill(account.email);
    const reset = mailboxPage.waitForResponse(post("password/reset-request"));
    await submit().click();
    expect((await reset).ok()).toBe(true);
    await followMail(account.email, "/reset-password");
    await form().locator("input[name=password]").fill(nextPassword);
    const changed = mailboxPage.waitForResponse(post("password/reset-confirm"));
    await submit().click();
    expect((await changed).ok()).toBe(true);
    password = nextPassword;
    await expect(form().getByRole("status")).toBeVisible();
    expect((await page.request.get("/api/v1/users/me")).status()).toBe(401);
    await page.goto("/login?next=/settings/account");
    await signIn(page, { ...account, password: account.password }, 401);
    await page.getByTestId("login-username").fill(account.username);
    await page.getByTestId("login-password").fill(password);
    await page.getByTestId("login-submit").click();
    await expect(status).toHaveAttribute("data-verified", "true");

    const second = await otherDevice.request.post("/api/v1/auth/login", {
      form: { username: account.username, password },
    });
    await expect(second).toBeOK();
    const changeForm = page.getByTestId("account-email-change");
    await changeForm.locator("..").locator("summary").click();
    await changeForm.locator("input[name=new_email]").fill(nextAddress);
    await changeForm.locator("input[name=password]").fill("Wrong-Password-9!");
    const rejected = page.waitForResponse(post("email/change-request"));
    await changeForm.locator('button[type="submit"]').click();
    expect((await rejected).status()).toBe(400);
    await expect(changeForm.getByRole("alert")).toBeVisible();
    await changeForm.locator("input[name=password]").fill(password);
    const change = page.waitForResponse(post("email/change-request"));
    await changeForm.locator('button[type="submit"]').click();
    expect((await change).ok()).toBe(true);
    await expect(changeForm.getByRole("status")).toBeVisible();
    await followMail(nextAddress, "/confirm-email-change");
    const replacement = mailboxPage.waitForResponse(
      post("email/change-confirm"),
    );
    await submit().click();
    expect((await replacement).ok()).toBe(true);
    await expect(form().getByRole("status")).toBeVisible();
    expect((await page.request.get("/api/v1/users/me")).status()).toBe(401);
    expect((await otherDevice.request.get("/api/v1/users/me")).status()).toBe(
      401,
    );
    await page.goto("/login?next=/settings/account");
    await page.getByTestId("login-username").fill(nextAddress);
    await page.getByTestId("login-password").fill(password);
    await page.getByTestId("login-submit").click();
    await expect(page.getByText(nextAddress, { exact: true })).toBeVisible();
    await expect(status).toHaveAttribute("data-verified", "true");
    await capturePlatformEvidence(page, "account-email-replaced", {
      flow: "New email signed in after earlier sessions were invalidated",
    });
  } finally {
    await otherDevice.close();
    await fromMail.close();
    await deactivate(page.request, { ...account, password });
  }
});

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
    await device.getByTestId("account-menu").click();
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
    await expect(
      page.getByRole("heading", { name: title, exact: true }),
    ).toBeVisible();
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
      if (pid) {
        const auth = await device.request.post("/api/v1/auth/login", {
          form: { username: owner.username, password: owner.password },
        });
        await expect(auth).toBeOK();
        await expect(
          await device.request.delete("/api/v1/projects/" + pid, {
            headers: await csrf(device),
          }),
        ).toBeOK();
      }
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
