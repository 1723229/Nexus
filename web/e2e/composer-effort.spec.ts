import { randomUUID } from "node:crypto";
import type { Page } from "@playwright/test";
import {
  capturePlatformEvidence,
  expect,
  login,
  runtimeExecutor,
  selectPlatformExecutor,
  test,
} from "./fixtures";

type EffortState = {
  current_effort: string | null;
  available_efforts: { value: string; name: string | null }[];
  execution_status?: string;
};

const readEffort = async (page: Page, path: string): Promise<EffortState> => {
  const response = await page.request.get(path);
  await expect(response).toBeOK();
  return response.json();
};

test("new chat greets the login username", async ({ page }) => {
  await login(page, "chatuser");
  await page.goto("/conversations");
  const identity = await page.request.get("/api/v1/auth/check-auth");
  const { user } = await identity.json();
  await expect(
    page.getByRole("heading", {
      name: `你好啊，有什么可以帮您的，${user.username}`,
      exact: true,
    }),
  ).toBeVisible();
  await expect(page.getByText("企业级 AI 协同工作平台")).toHaveCount(0);
  await capturePlatformEvidence(page, "composer-greeting", {});
});

test("the composer menu has attachments and extensions without macros", async ({
  page,
}) => {
  await login(page, "chatuser");
  await page.goto("/conversations");
  await page.getByTestId("chat-plus-button").click();
  await expect(page.getByTestId("macros-button")).toHaveCount(0);
  await expect(page.getByTestId("choose-chat-resources")).toBeVisible();
  await capturePlatformEvidence(page, "composer-attachment-menu", {});
  const [chooser] = await Promise.all([
    page.waitForEvent("filechooser"),
    page.getByTestId("add-files-and-images-button").click(),
  ]);
  await chooser.setFiles({
    name: "composer-review.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("Composer attachment regression check"),
  });
  await expect(
    page.getByText("composer-review.txt", { exact: true }),
  ).toBeVisible();
});

test("an empty conversation opens an editable composer without shortcut cards", async ({
  page,
}) => {
  const { csrfToken } = await login(page, "chatuser");
  const headers = { "X-CSRF-Token": csrfToken };
  const id = randomUUID();
  const created = await page.request.post("/api/conversations", {
    headers,
    data: { conversation_id: id },
    timeout: 120_000,
  });
  expect(created.status()).toBe(201);
  try {
    await page.goto(`/conversations/${id}`);
    await expect(page.getByTestId("chat-input")).toBeEditable();
    await expect(page.getByTestId("chat-suggestions")).toHaveCount(0);
    await expect(page.getByText("让我们开始构建！")).toHaveCount(0);
    await capturePlatformEvidence(page, "composer-empty-conversation", {});
  } finally {
    await expect(
      await page.request.delete(`/api/conversations/${id}`, { headers }),
    ).toBeOK();
  }
});

test("the home slider uses the exact ACP options and sends the chosen value", async ({
  page,
}) => {
  await login(page, "chatuser");
  await page.route("**/api/model-routes/effective", (route) =>
    route.fulfill({
      json: {
        source: "global",
        model: "browser-fixture",
        effort: {
          current_effort: "none",
          available_efforts: [
            { value: "none", name: "None" },
            { value: "medium", name: "Medium" },
            { value: "xhigh", name: "Extra High" },
            { value: "auto", name: "Auto" },
          ],
        },
      },
    }),
  );
  await page.goto("/conversations");
  const trigger = page.getByRole("button", { name: "思考强度：无" });
  await expect(trigger).toBeVisible();
  await trigger.click();
  const slider = page.getByRole("slider", { name: "思考强度" });
  await expect(slider).toHaveAttribute("max", "2");
  await slider.press("ArrowRight");
  await expect(slider).toHaveAttribute("aria-valuetext", "中");
  const track = (await slider.boundingBox())!;
  await page.mouse.move(track.x + track.width / 2, track.y + track.height / 2);
  await page.mouse.down();
  await page.mouse.move(
    track.x + track.width - 14,
    track.y + track.height / 2,
    { steps: 5 },
  );
  await page.mouse.up();
  await expect(
    page.getByRole("button", { name: "思考强度：极高" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "自动", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "思考强度：自动" }),
  ).toBeVisible();
  await slider.press("End");
  await expect(slider).toHaveAttribute("aria-valuetext", "极高");
  await slider.press("Escape");
  await expect(slider).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "思考强度：极高" }),
  ).toBeFocused();
  await page.route("**/api/conversations", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    expect(route.request().postDataJSON()).toMatchObject({
      acp_effort: "xhigh",
    });
    await route.fulfill({
      status: 503,
      json: { detail: "Test launch failure" },
    });
  });
  await page.getByTestId("chat-input").fill("Check the selected effort");
  const [create] = await Promise.all([
    page.waitForResponse(
      (response) =>
        new URL(response.url()).pathname === "/api/conversations" &&
        response.request().method() === "POST",
    ),
    page.getByTestId("submit-button").click(),
  ]);
  expect(create.status()).toBe(503);
  await page
    .getByTestId("conversation-startup-progress")
    .getByRole("button")
    .click();
  await expect(
    page.getByRole("button", { name: "思考强度：极高" }),
  ).toBeVisible();
});

test("opening the effort picker without choosing a level preserves the real session default", async ({
  page,
}) => {
  const { csrfToken } = await login(page, "chatuser");
  await selectPlatformExecutor(page, "claude-code");
  const headers = { "X-CSRF-Token": csrfToken };
  const effort = (
    await (await page.request.get("/api/model-routes/effective")).json()
  ).effort as EffortState;
  expect(effort.available_efforts.length).toBeGreaterThan(0);
  expect(effort.current_effort).toBe("default");
  const switches: string[] = [];
  page.on("request", (request) => {
    if (request.url().endsWith("/switch_acp_effort"))
      switches.push(request.url());
  });
  await page.goto("/conversations");
  const trigger = page.getByRole("button", { name: "思考强度：默认" });
  await trigger.click();
  await expect(page.getByRole("slider", { name: "思考强度" })).toBeVisible();
  const help = page.getByRole("button", { name: "思考强度说明" });
  await help.hover();
  await expect(page.getByRole("tooltip")).toContainText("当前执行器和模型");
  await capturePlatformEvidence(page, "composer-effort-help-zh", {});
  await page.mouse.move(0, 0);
  await page.keyboard.press("Escape");
  const token = `DEFAULT_${randomUUID().slice(0, 8)}`;
  await page.getByTestId("chat-input").fill(`Reply with ${token}.`);
  await capturePlatformEvidence(page, "composer-effort-untouched", {
    currentEffort: effort.current_effort,
  });
  const [created] = await Promise.all([
    page.waitForResponse(
      (response) =>
        new URL(response.url()).pathname === "/api/conversations" &&
        response.request().method() === "POST",
      { timeout: 120_000 },
    ),
    page.getByTestId("submit-button").click(),
  ]);
  expect(created.status()).toBe(201);
  const { id } = await created.json();
  const path = `/api/conversations/${id}`;
  try {
    expect(created.request().postDataJSON()).not.toHaveProperty("acp_effort");
    await expect(
      page.getByTestId("agent-message").filter({ hasText: token }).last(),
    ).toBeVisible({ timeout: 120_000 });
    await expect
      .poll(() => readEffort(page, path), { timeout: 30_000 })
      .toMatchObject({ current_effort: effort.current_effort });
    expect(switches).toEqual([]);
  } finally {
    await expect(await page.request.delete(path, { headers })).toBeOK();
  }
});

test("a failed effort switch keeps the confirmed level and allows retry", async ({
  page,
}) => {
  const { csrfToken } = await login(page, "chatuser");
  await selectPlatformExecutor(page, "claude-code");
  const headers = { "X-CSRF-Token": csrfToken };
  const id = randomUUID();
  const path = `/api/conversations/${id}`;
  const created = await page.request.post("/api/conversations", {
    headers,
    data: { conversation_id: id, acp_effort: "low" },
    timeout: 120_000,
  });
  expect(created.status()).toBe(201);
  try {
    await page.goto(`/conversations/${id}`);
    const trigger = page.getByRole("button", { name: /^思考强度：/ });
    const slider = page.getByRole("slider", { name: "思考强度" });
    const switchUrl = `**${path}/switch_acp_effort`;
    let answer: () => void;
    const release = new Promise<void>((resolve) => {
      answer = resolve;
    });
    await page.route(switchUrl, async (route) => {
      await release;
      await route.fulfill({
        status: 409,
        json: { detail: "Test concurrent turn" },
      });
    });
    await page
      .getByTestId("chat-input")
      .fill("Preserve this draft while changing effort.");
    await expect(trigger).toBeEnabled();
    await trigger.click();
    await expect(slider).toBeEnabled();
    await slider.fill("1");
    try {
      await expect(trigger).toHaveAttribute("data-pending", "true");
      await expect(slider).toBeDisabled();
    } finally {
      answer!();
    }
    await expect(
      page.getByRole("alert").filter({ hasText: "思考强度设置失败" }),
    ).toBeVisible();
    await expect(trigger).toHaveText("低");
    await expect(slider).toHaveAttribute("aria-valuetext", "低");
    await capturePlatformEvidence(page, "composer-switch-error", {
      rejected: true,
    });
    await page.unroute(switchUrl);
    await expect(slider).toBeEnabled();
    await slider.fill("1");
    await expect(trigger).toHaveText("中");
    await expect(page.getByText("思考强度设置失败，请重试。")).toHaveCount(0);
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("chat-input")).toHaveText(
      "Preserve this draft while changing effort.",
    );
  } finally {
    await expect(await page.request.delete(path, { headers })).toBeOK();
  }
});

for (const executor of ["claude-code", "codex"] as const) {
  test(`${executor}: apply advertised effort or keep unsupported controls hidden`, async ({
    page,
    browser,
  }) => {
    const { csrfToken } = await login(page, "chatuser");
    await selectPlatformExecutor(page, executor);
    const headers = { "X-CSRF-Token": csrfToken };
    const effort = (
      await (await page.request.get("/api/model-routes/effective")).json()
    ).effort as EffortState;
    const supported = effort.available_efforts.map(({ value }) => value);
    if (!supported.length) {
      expect(executor).toBe("codex");
      await page.goto("/conversations");
      await expect(
        page.getByRole("button", { name: /^思考强度：/ }),
      ).toHaveCount(0);
      const id = randomUUID();
      const rejected = await page.request.post("/api/conversations", {
        headers,
        data: { conversation_id: id, acp_effort: "high" },
      });
      expect(rejected.status()).toBe(422);
      expect((await rejected.json()).code).toBe("reasoning_effort_unavailable");
      const created = await page.request.post("/api/conversations", {
        headers,
        data: { conversation_id: id },
        timeout: 120_000,
      });
      expect(created.status()).toBe(201);
      const path = `/api/conversations/${id}`;
      try {
        expect(runtimeExecutor(id)).toBe("codex");
        expect((await readEffort(page, path)).available_efforts).toEqual([]);
        await page.goto(`/conversations/${id}`);
        await expect(page.getByTestId("chat-input")).toBeEditable();
        await expect(
          page.getByRole("button", { name: /^思考强度：/ }),
        ).toHaveCount(0);
        await capturePlatformEvidence(page, "composer-unsupported-model", {
          modelSupportsEffort: false,
        });
      } finally {
        await expect(await page.request.delete(path, { headers })).toBeOK();
      }
      return;
    }
    expect(supported).toEqual(expect.arrayContaining(["high", "low"]));
    const levels = effort.available_efforts.filter(
      ({ value }) => value !== "default" && value !== "auto",
    );
    const high = levels.findIndex(({ value }) => value === "high");
    const low = levels.findIndex(({ value }) => value === "low");
    const trigger = page.getByRole("button", { name: /^思考强度：/ });
    const slider = page.getByRole("slider", { name: "思考强度" });
    const editor = page.getByTestId("chat-input");
    const send = page.getByTestId("submit-button");
    const token = randomUUID().slice(0, 8).toUpperCase();
    let path: string | undefined;
    try {
      await page.goto("/conversations");
      await trigger.click();
      await slider.fill(String(high));
      await expect(trigger).toHaveText("高");
      await capturePlatformEvidence(page, `composer-home-${executor}`, {
        selected: "high",
      });
      await page.keyboard.press("Escape");
      await editor.fill(`Reply with this identifier, EFFORT_${token}.`);
      const [created] = await Promise.all([
        page.waitForResponse(
          (response) =>
            new URL(response.url()).pathname === "/api/conversations" &&
            response.request().method() === "POST",
          { timeout: 120_000 },
        ),
        send.click(),
      ]);
      expect(created.request().postDataJSON()).toMatchObject({
        acp_effort: "high",
      });
      expect(created.status()).toBe(201);
      const { id } = await created.json();
      path = `/api/conversations/${id}`;
      await page.waitForURL(`**/conversations/${id}`);
      const settled = async (value: string) =>
        expect
          .poll(() => readEffort(page, path!), { timeout: 100_000 })
          .toMatchObject({
            current_effort: value,
            execution_status: "finished",
          });
      await settled("high");
      await expect(trigger).toHaveText("高");
      await expect(
        page
          .getByTestId("chat-scroll-container")
          .getByText(`EFFORT_${token}`, { exact: true })
          .first(),
      ).toBeVisible();

      const switchUrl = `${path}/switch_acp_effort`;
      await trigger.click();
      const [changed] = await Promise.all([
        page.waitForResponse(
          (response) => new URL(response.url()).pathname === switchUrl,
        ),
        slider.fill(String(low)),
      ]);
      expect(changed.request().postDataJSON()).toEqual({ effort: "low" });
      expect(changed.ok()).toBe(true);
      await expect(trigger).toHaveText("低");
      await capturePlatformEvidence(page, `composer-conversation-${executor}`, {
        selected: "low",
      });
      await page.keyboard.press("Escape");

      const outsiderContext = await browser.newContext();
      try {
        const outsider = await outsiderContext.newPage();
        const session = await login(outsider, "outsider");
        const refused = await outsider.request.post(switchUrl, {
          headers: { "X-CSRF-Token": session.csrfToken },
          data: { effort: "high" },
        });
        expect(refused.status()).toBe(404);
        expect((await outsider.request.get(`${path}/effort`)).status()).toBe(
          404,
        );
      } finally {
        await outsiderContext.close();
      }
      const invalid = await page.request.post(switchUrl, {
        headers,
        data: { effort: "not-a-supported-level" },
      });
      expect([400, 422]).toContain(invalid.status());
      await settled("low");

      await page.reload();
      await expect(trigger).toHaveText("低", { timeout: 60_000 });
      await page.goto("/conversations");
      await expect(
        await page.request.post(`${path}/runtime/stop`, { headers }),
      ).toBeOK();
      await page.goto(`/conversations/${id}`);
      await expect(editor).toBeEditable();
      await expect(trigger).toHaveText("低");
      await expect(await page.request.get(`${path}/effort`)).toBeOK();
      const settingsWrites: string[] = [];
      page.on("request", (request) => {
        const path = new URL(request.url()).pathname;
        if (
          request.method() === "POST" &&
          (path === switchUrl || path.endsWith("/runtime/ensure"))
        )
          settingsWrites.push(path);
      });
      await trigger.click();
      await slider.fill(String(high));
      await expect(trigger).toHaveText("高");
      expect(settingsWrites).toEqual([]);
      await capturePlatformEvidence(page, `composer-cold-${executor}`, {
        previous: "low",
        selected: "high",
      });
      await page.keyboard.press("Escape");
      await editor.fill(
        "Reply with only the exact identifier from my first message.",
      );
      await send.click();
      await expect(
        page
          .getByTestId("chat-scroll-container")
          .getByText(`EFFORT_${token}`, { exact: true }),
      ).toHaveCount(2, { timeout: 100_000 });
      await settled("high");
      expect(settingsWrites).toEqual([`${path}/runtime/ensure`, switchUrl]);
      await expect(trigger).toHaveText("高", { timeout: 60_000 });
      await expect(trigger).toBeEnabled();
      await capturePlatformEvidence(page, `composer-restored-${executor}`, {
        restored: "high",
      });
    } finally {
      if (path)
        await expect(await page.request.delete(path, { headers })).toBeOK();
    }
  });
}

test("a touch-width composer keeps the slider inside the viewport", async ({
  page,
}) => {
  await login(page, "chatuser");
  await selectPlatformExecutor(page, "claude-code");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/conversations");
  const trigger = page.getByRole("button", { name: /^思考强度：/ });
  await trigger.click();
  const popup = page.getByRole("dialog", { name: "思考强度" });
  await expect(popup).toBeVisible();
  const box = await popup.boundingBox();
  expect(box!.x).toBeGreaterThanOrEqual(0);
  expect(box!.x + box!.width).toBeLessThanOrEqual(390);
  await capturePlatformEvidence(page, "composer-mobile", {});
});

test("context window reports localized counts and fits the narrow composer", async ({
  page,
  browser,
}) => {
  const { csrfToken } = await login(page, "chatuser");
  await selectPlatformExecutor(page, "codex");
  const headers = { "X-CSRF-Token": csrfToken };
  const id = randomUUID();
  const path = `/api/conversations/${id}`;
  const made = await page.request.post("/api/conversations", {
    headers,
    data: { conversation_id: id },
    timeout: 120_000,
  });
  await expect(made).toBeOK();
  const localized = await browser.newContext({
    viewport: { width: 390, height: 844 },
  });
  try {
    await page.goto(`/conversations/${id}`);
    await page
      .getByTestId("chat-input")
      .fill("Reply with the single word READY.");
    await page.getByTestId("submit-button").click();
    const meter = page.getByTestId("context-window-meter");
    await expect(meter).toBeVisible({ timeout: 120_000 });
    await meter.click();
    const popup = page.getByTestId("context-window-meter-popover");
    await expect(popup).toBeVisible();
    await expect(popup).toContainText("上下文窗口");
    await expect(popup).toContainText("累计输入");
    await expect(popup).toContainText("累计输出");
    const compact = popup.getByRole("button", { name: "压缩上下文" });
    await expect(compact).toBeEnabled({ timeout: 60_000 });
    await capturePlatformEvidence(page, "composer-context-window-zh", {});
    await page.keyboard.press("Escape");
    await expect(meter).toBeFocused();
    await meter.click();
    const [compacted] = await Promise.all([
      page.waitForResponse(
        (response) =>
          new URL(response.url()).pathname === `${path}/condense` &&
          response.request().method() === "POST",
        { timeout: 120_000 },
      ),
      compact.click(),
    ]);
    expect(compacted.ok()).toBe(true);
    await page.reload();

    const mobile = await localized.newPage();
    const mobileLogin = await login(mobile, "chatuser");
    const mobileHeaders = { "X-CSRF-Token": mobileLogin.csrfToken };
    const settings = await (await mobile.request.get("/api/settings")).json();
    const previousLanguage =
      settings.misc_settings.app_preferences.language ?? "zh-CN";
    const setLanguage = (language: string) =>
      mobile.request.patch("/api/settings", {
        headers: mobileHeaders,
        data: { misc_settings_diff: { app_preferences: { language } } },
      });
    await expect(await setLanguage("en")).toBeOK();
    try {
      await mobile.goto(`/conversations/${id}`);
      await expect(mobile.locator("html")).toHaveAttribute("lang", "en");
      const mobileMeter = mobile.getByTestId("context-window-meter");
      await expect(mobileMeter).toHaveAccessibleName(/^Context window/i);
      await mobileMeter.click();
      const mobilePopup = mobile.getByTestId("context-window-meter-popover");
      await expect(mobilePopup).toHaveAccessibleName(/^Context window$/i);
      await expect(mobilePopup).toContainText("Total input");
      await expect(mobilePopup).toContainText("Total output");
      const bounds = await mobilePopup.boundingBox();
      expect(bounds!.x).toBeGreaterThanOrEqual(0);
      expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(390);
      await capturePlatformEvidence(
        mobile,
        "composer-context-window-en-mobile",
        {},
      );
    } finally {
      await expect(await setLanguage(previousLanguage)).toBeOK();
    }
  } finally {
    await localized.close();
    await expect(await page.request.delete(path, { headers })).toBeOK();
  }
});
