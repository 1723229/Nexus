import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { randomUUID } from "node:crypto";
import type { Page } from "@playwright/test";
import { expect, label, login, test } from "./fixtures";

/** Capture after asserting the operation. Files can be combined with the reference gallery by ID. */
async function capture(page: Page, name: string, reference: string) {
  const dir = process.env.NEXUS_UI_GALLERY;
  if (!dir) return;
  mkdirSync(join(dir, "screens"), { recursive: true });
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({
    path: join(dir, "screens", name + ".png"),
    style:
      'input[type=password],input[name="api_key"] { color:transparent!important; text-shadow:none!important; }',
  });
  const controls = await page
    .locator(
      "button:visible,a[href]:visible,input:visible,select:visible,textarea:visible,[role=switch]:visible,[role=tab]:visible",
    )
    .evaluateAll((elements) =>
      elements.map((el) => ({
        tag: el.tagName.toLowerCase(),
        testId: el.getAttribute("data-testid"),
        label:
          el.getAttribute("aria-label") ||
          (el.tagName === "BUTTON"
            ? el.textContent?.trim().slice(0, 90)
            : el.getAttribute("name")),
        disabled: el.matches(":disabled"),
      })),
    );
  writeFileSync(
    join(dir, name + ".json"),
    JSON.stringify(
      {
        name,
        reference,
        path: new URL(page.url()).pathname,
        viewport: page.viewportSize(),
        controls,
        file: `screens/${name}.png`,
      },
      null,
      2,
    ),
  );
}

test("keyboard focus reveals the collapsed desktop rail control and the mobile drawer returns focus", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1500, height: 980 });
  await login(page, "user");
  const toggle = page.getByTestId("sidebar-collapse-toggle");
  await toggle.click();
  await page.mouse.move(1490, 600);
  await page.reload();
  await expect(toggle).toHaveAttribute("aria-pressed", "true");
  await expect(toggle).toHaveCSS("opacity", "0");
  await page.getByRole("link", { name: label("BRANDING$NEXUS_LOGO") }).focus();
  await page.keyboard.press("Tab");
  await expect(toggle).toBeFocused();
  await expect(toggle).toHaveCSS("opacity", "1");
  await page.keyboard.press("Enter");
  await expect(toggle).toHaveAttribute("aria-pressed", "false");

  await page.setViewportSize({ width: 390, height: 844 });
  await expect(toggle).toBeHidden();
  const mobile = page.getByTestId("sidebar-mobile-menu-toggle");
  await mobile.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("sidebar-mobile-drawer")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(mobile).toBeFocused();
});

test("administrators inspect another executor and provider without changing policy", async ({
  page,
}) => {
  await login(page, "admin");
  await page.goto("/manage/executors");
  const executors = page.getByTestId("executor-settings");
  const writes: string[] = [];
  page.on("request", (request) => {
    const path = new URL(request.url()).pathname;
    if (
      request.method() !== "GET" &&
      /^\/api\/(?:execution-policy|executors|model-routes|model-providers)\b/.test(
        path,
      )
    )
      writes.push(path);
  });
  const collapsed = executors.getByRole("button", { expanded: false }).first();
  const controls = await collapsed.getAttribute("aria-controls");
  await collapsed.click();
  await expect(
    executors.getByRole("button", { expanded: true }),
  ).toHaveAttribute("aria-controls", controls!);
  await page.getByRole("link", { name: label("MODEL$PROVIDERS") }).click();
  const models = page.getByTestId("global-model-settings");
  await expect(models).toBeVisible();
  const other = models
    .getByRole("group", { name: label("MODEL$PROVIDERS") })
    .getByRole("button", { pressed: false })
    .first();
  const name = await other.innerText();
  await other.click();
  await expect(
    models.getByRole("heading", { name, exact: true }),
  ).toBeVisible();
  expect(writes).toEqual([]);
});

test("member account menu, theme persistence, personal providers, skills and MCP editors", async ({
  page,
}) => {
  await login(page, "user");
  await page.getByTestId("account-menu").click();
  await expect(page.getByTestId("manage-link")).toHaveCount(0);
  await capture(page, "10-member-menu", "019");
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("settings-link")).toHaveCount(0);
  await expect(page.getByTestId("account-menu")).toBeFocused();
  await page.getByTestId("account-menu").click();
  await page.getByTestId("settings-link").click();
  await expect(page).toHaveURL(/\/settings\/account$/);
  await expect(page.getByText(label("ACCOUNT$THIS_DEVICE"))).toBeVisible();
  await capture(page, "11-account-security", "019");
  await page.getByTestId("sidebar-settings-/settings/appearance").click();
  const themes = page.getByRole("radio");
  await expect(themes).toHaveCount(6);
  for (const radio of await themes.all()) {
    await radio.check();
    const themeKey = await page.evaluate(() =>
      localStorage.getItem("nexus-color-theme"),
    );
    expect(themeKey).toBeTruthy();
    await expect(
      page.locator(`[data-agent-server-ui][data-color-theme="${themeKey}"]`),
    ).toBeVisible();
    await page.reload();
    await expect(radio).toBeChecked();
    await capture(page, `12-theme-${themeKey}`, "019");
  }
  await themes.first().check();
  await page.reload();
  await expect(themes.first()).toBeChecked();
  await capture(page, "12-appearance-dark", "019");
  await page.getByTestId("sidebar-settings-/settings/llm").click();
  await expect(page.getByTestId("personal-model-settings")).toBeVisible();
  await capture(page, "13-personal-models", "064");
  await page.getByRole("button", { name: label("MODEL$ADD_PROVIDER") }).click();
  await expect(page.locator('input[name="api_key"]')).toHaveAttribute(
    "type",
    "password",
  );
  await capture(page, "14-personal-provider-editor", "065");
  await page.goto("/manage/executors");
  await expect(page).toHaveURL(/\/conversations$/);
  expect((await page.request.get("/api/executors")).status()).toBe(403);
  await page.goto("/skills");
  await expect(page.getByTestId("skill-add")).toBeVisible();
  await capture(page, "15-skills", "013");
  await page.getByTestId("skill-add").click();
  await expect(page.getByTestId("skill-name")).toBeVisible();
  await capture(page, "16-skill-editor", "030");
  await page.getByTestId("skill-editor-close").click();
  await page.getByTestId("skill-import").click();
  await expect(page.getByTestId("skill-package-import")).toBeVisible();
  await capture(page, "17-skill-import", "035");
  await page.goto("/mcp");
  await expect(page.getByTestId("mcp-add-custom-server")).toBeVisible();
  await capture(page, "18-mcp-directory", "021");
  await page.getByTestId("mcp-add-custom-server").click();
  await expect(page.getByTestId("mcp-transport")).toBeVisible();
  await capture(page, "19-mcp-editor", "023");
});

test("administrator account lifecycle and first password change before a session is issued", async ({
  page,
  browser,
  baseURL,
}) => {
  const { csrfToken } = await login(page, "admin");
  await page.getByTestId("account-menu").click();
  await expect(page.getByTestId("manage-link")).toBeVisible();
  await capture(page, "20-administrator-menu", "019");
  await page.getByTestId("manage-link").click();
  await expect(page.getByTestId("executor-settings")).toBeVisible();
  await capture(page, "21-executors", "004");
  await page.getByTestId("sidebar-settings-/manage/models").click();
  await expect(page.getByTestId("global-model-settings")).toBeVisible();
  await capture(page, "22-platform-models", "006");
  const username = "design" + randomUUID().slice(0, 8),
    temporary = "Qa9!" + randomUUID(),
    replacement = "Qz8!" + randomUUID();
  const member = await browser.newContext({ baseURL });
  const loginPage = await member.newPage();
  try {
    await page.getByTestId("sidebar-settings-/manage/users").click();
    await expect(page.getByTestId("provision-user")).toBeVisible();
    await expect(page.getByTestId("user-directory-row").first()).toBeVisible();
    await capture(page, "23-user-directory", "062");
    const nextPage = page.getByRole("button", { name: label("ACCOUNT$NEXT") });
    if (await nextPage.isVisible()) {
      const firstRow = await page
        .getByTestId("user-directory-row")
        .first()
        .innerText();
      await nextPage.click();
      await expect(
        page.getByTestId("user-directory-row").first(),
      ).not.toHaveText(firstRow, { useInnerText: true });
      await capture(page, "23b-user-directory-page-two", "062");
      await page.getByRole("button", { name: label("COMMON$BACK") }).click();
      await expect(page.getByTestId("user-directory-row").first()).toHaveText(
        firstRow,
        { useInnerText: true },
      );
    }
    await page.getByTestId("provision-user").click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    await capture(page, "24-provision", "062");
    for (const [key, value] of Object.entries({
      name: "Design QA",
      username,
      email: username + "@example.org",
      password: temporary,
    }))
      await dialog.locator(`input[name="${key}"]`).fill(value);
    const [created] = await Promise.all([
      page.waitForResponse((r) =>
        new URL(r.url()).pathname.endsWith("/users/provision"),
      ),
      dialog.getByRole("button", { name: label("BUTTON$SAVE") }).click(),
    ]);
    expect(created.status()).toBe(201);
    await expect(dialog).toHaveCount(0);
    await loginPage.goto("/login?next=/projects");
    await loginPage.getByTestId("login-username").fill(username);
    await loginPage.getByTestId("login-password").fill(temporary);
    await loginPage.getByTestId("login-submit").click();
    await expect(loginPage.getByTestId("login-replacement")).toBeVisible();
    expect(
      (await (await loginPage.request.get("/api/v1/auth/check-auth")).json())
        .authenticated,
    ).toBe(false);
    await capture(loginPage, "25-first-password-change", "061");
    await loginPage.getByTestId("login-replacement").fill(temporary);
    await loginPage.getByTestId("login-submit").click();
    await expect(loginPage.getByTestId("login-error")).toHaveText(
      label("LOGIN$PASSWORD_REFUSED"),
    );
    expect((await loginPage.request.get("/api/v1/users/me")).status()).toBe(
      401,
    );
    await capture(loginPage, "25a-password-refused", "081");
    await loginPage.getByTestId("login-replacement").fill(replacement);
    await loginPage.getByTestId("login-submit").click();
    await expect(loginPage).toHaveURL((url) => url.pathname === "/projects");
    expect((await loginPage.request.get("/api/v1/users/me")).status()).toBe(
      200,
    );
    const otherDevice = await browser.newContext({ baseURL });
    const finalPassword = "Qx9!" + randomUUID();
    try {
      const authenticated = await otherDevice.request.post(
        "/api/v1/auth/login",
        { form: { username, password: replacement } },
      );
      await expect(authenticated).toBeOK();
      await loginPage.goto("/settings/account");
      const other = loginPage
        .getByText(label("ACCOUNT$OTHER_DEVICE"), { exact: true })
        .locator("..");
      await expect(other).toHaveCount(1);
      await capture(loginPage, "25b-session-devices", "019");
      await other.getByRole("button", { name: label("LOGIN$LOGOUT") }).click();
      await expect(other).toHaveCount(0);
      expect((await otherDevice.request.get("/api/v1/users/me")).status()).toBe(
        401,
      );
      await capture(loginPage, "25c-device-revoked", "019");
      await loginPage.locator('input[name="current"]').fill(replacement);
      await loginPage.locator('input[name="new"]').fill(finalPassword);
      const [changed] = await Promise.all([
        loginPage.waitForResponse((r) =>
          new URL(r.url()).pathname.endsWith("/auth/change-password"),
        ),
        loginPage
          .getByRole("button", { name: label("ACCOUNT$CHANGE_PASSWORD") })
          .click(),
      ]);
      expect(changed.status()).toBe(200);
      await expect(loginPage.locator('input[name="current"]')).toHaveValue("");
      await capture(loginPage, "25d-password-saved", "061");
    } finally {
      await otherDevice.close();
    }
    const row = page.getByText(username, { exact: true }).locator("../..");
    await row.getByRole("button", { name: label("ACCOUNT$ACCESS") }).click();
    await dialog.locator('input[name="enabled"]').uncheck();
    await capture(page, "26-disable-confirm", "063");
    await dialog.getByRole("button", { name: label("BUTTON$SAVE") }).click();
    await expect(row.getByText(label("ACCOUNT$DISABLED"))).toBeVisible();
    await page.reload();
    await expect(row.getByText(label("ACCOUNT$DISABLED"))).toBeVisible();
    expect((await loginPage.request.get("/api/v1/users/me")).status()).toBe(
      401,
    );
    await capture(page, "27-disabled-persisted", "063");
    await row.getByRole("button", { name: label("ACCOUNT$ACCESS") }).click();
    await dialog.locator('input[name="enabled"]').check();
    await dialog.locator('input[name="admin"]').check();
    await dialog.getByRole("button", { name: label("BUTTON$SAVE") }).click();
    await expect(row.getByText(label("ACCOUNT$ADMIN"))).toBeVisible();
    await loginPage.goto("/login?next=/manage/executors");
    await loginPage.getByTestId("login-username").fill(username);
    await loginPage.getByTestId("login-password").fill(finalPassword);
    await loginPage.getByTestId("login-submit").click();
    await expect(loginPage.getByTestId("executor-settings")).toBeVisible();
    await capture(page, "27b-enabled-promoted", "063");
    await row.getByRole("button", { name: label("ACCOUNT$ACCESS") }).click();
    await dialog.locator('input[name="admin"]').uncheck();
    await dialog.getByRole("button", { name: label("BUTTON$SAVE") }).click();
    await expect(row.getByText(label("ACCOUNT$MEMBER"))).toBeVisible();
    expect((await loginPage.request.get("/api/executors")).status()).toBe(401);
    await capture(page, "27c-member-restored", "063");
  } finally {
    await member.close();
    await page.request.delete(`/api/v1/users/${username}`, {
      headers: { "X-CSRF-Token": csrfToken },
    });
  }
});

test("personal model configuration persists, verifies in a sandbox, activates and explicitly returns to the platform default", async ({
  page,
}) => {
  const key = process.env.NEXUS_E2E_MODEL_KEY,
    endpoint = process.env.NEXUS_E2E_MODEL_URL,
    model = process.env.NEXUS_E2E_MODEL;
  if (!key || !endpoint || !model)
    throw Error(
      "Set NEXUS_E2E_MODEL_KEY, NEXUS_E2E_MODEL_URL and NEXUS_E2E_MODEL for the native model test.",
    );
  await login(page, "authuser");
  await page.goto("/settings/llm");
  const name = "Provider " + randomUUID().slice(0, 8);
  const personal = page.getByTestId("personal-model-settings");
  await personal
    .getByRole("button", { name: label("MODEL$ADD_PROVIDER") })
    .click();
  const form = personal.locator("form");
  await form.locator('[name="name"]').fill(name);
  const proto = await form.locator("select[name=protocol]").inputValue();
  const url = new URL(endpoint);
  await form
    .locator('[name="url"]')
    .fill(
      proto === "anthropic-messages"
        ? new URL("/apps/anthropic", url.origin).toString()
        : endpoint,
    );
  await form.locator('[name="api_key"]').fill(key);
  await form.getByRole("button", { name: label("MODEL$SAVE") }).click();
  await expect(
    personal.getByRole("heading", { name, exact: true }),
  ).toBeVisible();
  await page.reload();
  await expect(personal).toBeVisible();
  const providerPicker = personal.getByRole("button", { name, exact: true });
  if (await providerPicker.count()) await providerPicker.click();
  const card = personal.locator("[data-provider-id]").filter({ hasText: name });
  await expect(card).toBeVisible();
  await capture(page, "31-provider-saved", "064");
  await card.getByRole("button", { name: label("MODEL$ADD_MODEL") }).click();
  await card.locator('[name="model"]').fill(model);
  await card.getByRole("button", { name: label("MODEL$SAVE") }).click();
  const row = card.locator("[data-model-route-id]");
  await expect(row.getByText(label("MODEL$UNTESTED"))).toBeVisible();
  await capture(page, "32-model-saved-untested", "065");
  await row.getByRole("button", { name: label("MODEL$TEST") }).click();
  await expect(
    row.getByRole("button", { name: label("MODEL$TESTING") }),
  ).toBeVisible();
  await capture(page, "33-model-testing", "115");
  await expect(row.getByText(label("MODEL$VERIFIED"))).toBeVisible({
    timeout: 190000,
  });
  await capture(page, "34-model-verified", "115");
  await row.getByRole("button", { name: label("MODEL$ACTIVATE") }).click();
  await expect(row.getByText(label("MODEL$ACTIVE"))).toBeVisible();
  await page.reload();
  await expect(
    personal.getByText(label("MODEL$PERSONAL_ACTIVE")),
  ).toBeVisible();
  await capture(page, "35-model-active", "066");
  await row.getByRole("button", { name: label("MODEL$USE_GLOBAL") }).click();
  await expect(
    personal.getByText(label("MODEL$GLOBAL_FALLBACK")),
  ).toBeVisible();
  await capture(page, "36-use-platform-model", "116");
  await card
    .locator("header")
    .getByRole("button", { name: label("MODEL$REMOVE") })
    .click();
  await expect(page.getByTestId("confirmation-modal")).toBeVisible();
  await capture(page, "37-provider-revoke", "114");
  await page.getByTestId("confirm-button").click();
  await expect(card).toHaveCount(0);
});

test("mobile account menu works by keyboard and reduced-motion login shows an accessible busy state", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/login");
  await expect(page.getByTestId("login-form")).toBeVisible();
  await expect(page.locator(".login-art")).toBeHidden();
  await capture(page, "07-mobile-login", "001");
  let release: () => void = () => {};
  const networkGate = new Promise<void>((r) => {
    release = r;
  });
  await page.route("**/api/v1/auth/login", async (route) => {
    await networkGate;
    await route.continue();
  });
  await page.getByTestId("login-username").fill("invalid-visual-login");
  await page.getByTestId("login-password").fill("invalid-visual-password");
  await page.getByTestId("login-submit").click();
  await expect(page.getByTestId("login-submit")).toBeDisabled();
  await expect(page.getByTestId("login-submit").locator("circle")).toHaveCount(
    25,
  );
  expect(
    await page
      .getByTestId("login-submit")
      .locator("circle")
      .first()
      .evaluate((el) => getComputedStyle(el).animationName),
  ).toBe("none");
  await capture(page, "08-login-busy-reduced-motion", "093");
  release();
  await expect(page.getByTestId("login-error")).toBeVisible();
  await page.unroute("**/api/v1/auth/login");
  await login(page, "user");
  await page.getByTestId("sidebar-mobile-menu-toggle").click();
  await page.getByRole("button", { name: label("ACCOUNT$MENU") }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("settings-link")).toBeVisible();
  await capture(page, "28-mobile-avatar", "019");
  await page.getByTestId("settings-link").click();
  await expect(page.getByTestId("settings-mobile-hub")).toBeVisible();
  await capture(page, "29-mobile-settings", "019");
  await page.getByTestId("sidebar-mobile-menu-toggle").click();
  await page.getByRole("button", { name: label("ACCOUNT$MENU") }).click();
  await page.route(
    "**/api/v1/auth/logout",
    (r) => r.fulfill({ status: 503, json: { detail: "QA temporary outage" } }),
    { times: 1 },
  );
  await page.getByTestId("sidebar-sign-out").click();
  await expect(page.getByRole("alert")).toHaveText(
    label("ACCOUNT$LOGOUT_FAILED"),
  );
  expect((await page.request.get("/api/v1/users/me")).status()).toBe(200);
  await capture(page, "29b-logout-retry", "019");
  await page.getByTestId("sidebar-sign-out").click();
  await expect(page.getByTestId("login-form")).toBeVisible();
  expect((await page.request.get("/api/v1/users/me")).status()).toBe(401);
});

test("desktop sign-in, password visibility, invalid credentials, registration and recovery screens", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 950 });
  await page.goto("/login");
  const form = page.getByTestId("login-form");
  await expect(form).toBeVisible();
  await expect(page.locator(".login-art")).toBeVisible();
  const artwork = page.locator(".login-art img");
  await expect(artwork).toHaveCSS("object-fit", "cover");
  await expect(artwork).toHaveCSS("mask-image", "none");
  expect(
    await artwork.evaluate(async (img: HTMLImageElement) => {
      await img.decode();
      return [img.naturalWidth, img.naturalHeight];
    }),
  ).toEqual([1254, 1254]);
  await page.evaluate(() => document.fonts.ready);
  expect(
    await page.evaluate(() => document.fonts.check('16px "Albert Sans"')),
  ).toBe(true);
  await capture(page, "01-login-desktop", "001");
  await page.getByTestId("login-password-reveal").click();
  await expect(page.getByTestId("login-password")).toHaveAttribute(
    "type",
    "text",
  );
  await capture(page, "02-login-reveal", "001");
  await page.getByTestId("login-password-reveal").click();
  await page
    .getByTestId("login-username")
    .fill("invalid" + randomUUID().slice(0, 8));
  await page.getByTestId("login-password").fill(randomUUID());
  await page.getByTestId("login-submit").click();
  await expect(form.getByRole("alert")).toHaveText(label("LOGIN$FAILED"));
  await capture(page, "03-login-error", "081");
  await page.getByTestId("login-toggle").click();
  await expect(page.getByTestId("login-email")).toBeVisible();
  await capture(page, "04-register", "001");
  await page.getByTestId("login-toggle").click();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.locator(".login-art")).toBeHidden();
  await capture(page, "05-login-mobile", "001");
  await page
    .getByRole("link", { name: label("LOGIN$FORGOT_PASSWORD") })
    .click();
  await expect(page).toHaveURL((url) => url.pathname === "/forgot-password");
  await expect(page.locator('input[type="email"]')).toBeVisible();
  await capture(page, "06-forgot", "001");
});
