import { randomUUID } from "node:crypto";
import type { APIRequestContext } from "@playwright/test";
import {
  capturePlatformEvidence,
  expect,
  login,
  sandboxContainerId,
  sampleChartPng,
  selectPlatformExecutor,
  test,
} from "./fixtures";
import {
  faultInSavedWorkspace,
  removeSandbox as stopSandbox,
  saveMessage as say,
  startSandbox,
} from "./sandbox-fixtures";

async function startedConversation(
  request: APIRequestContext,
  headers: Record<string, string>,
  id: string,
) {
  await expect(await startSandbox(request, headers, id)).toBeOK();
}

test("opening saved history leaves the sandbox stopped until a message is sent", async ({
  page,
}) => {
  const { csrfToken } = await login(page, "authuser");
  await selectPlatformExecutor(page, "claude-code");
  const headers = { "X-CSRF-Token": csrfToken };
  const id = randomUUID();
  const api = `/api/conversations/${id}`;
  const marker = `HIST-${id.slice(0, 8)}`;
  let created = false;
  try {
    await startedConversation(page.request, headers, id);
    created = true;
    await say(page.request, headers, id, `${marker} first`);
    await say(page.request, headers, id, `${marker} second`);
    await stopSandbox(page.request, headers, id);

    const restored: string[] = [];
    page.on("request", (request) => {
      if (new URL(request.url()).pathname === `${api}/runtime/ensure`)
        restored.push(request.url());
    });
    // Hold the actual send at the gateway boundary to check the cold-submit UI.
    let release: () => void = () => {};
    const held = new Promise<void>((resolve) => (release = resolve));
    await page.route(`**${api}/events`, async (route) => {
      if (route.request().method() === "POST") await held;
      await route.continue();
    });

    await page.goto(`/conversations/${id}`);

    // The history is on screen while the sandbox is still away.
    await expect(
      page.getByTestId("user-message").filter({ hasText: `${marker} first` }),
    ).toBeVisible({ timeout: 30_000 });
    await expect(
      page.getByTestId("user-message").filter({ hasText: `${marker} second` }),
    ).toBeVisible();
    await expect(page.getByTestId("chat-input")).toBeEditable();
    expect(restored).toEqual([]);
    expect(sandboxContainerId(id)).toBe("");
    expect((await page.request.get(`${api}/events/count`)).status()).toBe(503);

    await page.getByTestId("chat-input").fill(`Reply with ${marker}.`);
    await capturePlatformEvidence(page, "stopped-chat-history", {
      conversationId: id,
    });
    try {
      await page.getByTestId("submit-button").click();
      await expect(
        page.getByText("正在恢复沙箱", { exact: false }).first(),
      ).toBeVisible();
      expect(sandboxContainerId(id)).toBe("");
    } finally {
      release();
    }
    await expect
      .poll(
        async () => (await page.request.get(`${api}/events/count`)).status(),
        { timeout: 120_000 },
      )
      .toBe(200);
    await expect(
      page.getByTestId("agent-message").filter({ hasText: marker }).last(),
    ).toBeVisible({ timeout: 120_000 });
    await expect(
      page.getByTestId("user-message").filter({ hasText: `${marker} first` }),
    ).toHaveCount(1);
    expect(restored).toEqual([]);
    expect(sandboxContainerId(id)).not.toBe("");
    await capturePlatformEvidence(page, "stopped-chat-resumed-by-send", {
      conversationId: id,
    });
  } finally {
    if (created)
      await expect(await page.request.delete(api, { headers })).toBeOK();
  }
});

test("a failed send from stopped history can be retried without losing the conversation", async ({
  page,
}) => {
  const { csrfToken } = await login(page, "authuser");
  await selectPlatformExecutor(page, "claude-code");
  const headers = { "X-CSRF-Token": csrfToken };
  const id = randomUUID();
  const api = `/api/conversations/${id}`;
  const marker = `FAIL-${id.slice(0, 8)}`;
  let created = false;
  let unavailable = false;
  try {
    await startedConversation(page.request, headers, id);
    created = true;
    await say(page.request, headers, id, `${marker} kept`);
    await stopSandbox(page.request, headers, id);
    faultInSavedWorkspace(id, true);
    unavailable = true;

    await page.goto(`/conversations/${id}`);
    const history = page
      .getByTestId("user-message")
      .filter({ hasText: `${marker} kept` });
    const input = page.getByTestId("chat-input");
    await expect(history).toBeVisible();
    await input.fill(`Reply with ${marker} again.`);
    const refused = page.waitForResponse(
      (response) =>
        new URL(response.url()).pathname === `${api}/events` &&
        response.request().method() === "POST",
    );
    await page.getByTestId("submit-button").click();
    expect((await refused).status()).toBe(503);
    await expect(page.getByTestId("chat-message-error")).toBeVisible();
    await expect(history).toBeVisible();
    await expect(input).toBeEditable();
    expect(sandboxContainerId(id)).toBe("");
    await capturePlatformEvidence(page, "stopped-chat-send-retry", {
      conversationId: id,
    });

    faultInSavedWorkspace(id, false);
    unavailable = false;
    await page.getByTestId("chat-message-retry").click();
    await expect(
      page.getByTestId("agent-message").filter({ hasText: marker }).last(),
    ).toBeVisible({ timeout: 120_000 });
    await expect(history).toHaveCount(1);
    await expect(page.getByTestId("chat-message-error")).toHaveCount(0);
  } finally {
    if (unavailable) faultInSavedWorkspace(id, false);
    if (created)
      await expect(await page.request.delete(api, { headers })).toBeOK();
  }
});

test("a cold attachment stays local until send, then lands in the restored workspace", async ({
  page,
}) => {
  const { csrfToken } = await login(page, "authuser");
  await selectPlatformExecutor(page, "claude-code");
  const headers = { "X-CSRF-Token": csrfToken };
  const id = randomUUID();
  const api = `/api/conversations/${id}`;
  const marker = `ATTACHMENT_${id.slice(0, 8)}`;
  await startedConversation(page.request, headers, id);
  try {
    await stopSandbox(page.request, headers, id);
    await page.goto(`/conversations/${id}`);
    await expect(page.getByTestId("chat-input")).toBeEditable();
    await page.getByTestId("chat-plus-button").click();
    const [chooser] = await Promise.all([
      page.waitForEvent("filechooser"),
      page.getByTestId("add-files-and-images-button").click(),
    ]);
    await chooser.setFiles([
      {
        name: "resume.txt",
        mimeType: "text/plain",
        buffer: Buffer.from(marker),
      },
      { name: "chart.png", mimeType: "image/png", buffer: sampleChartPng },
    ]);
    await expect(page.getByText("resume.txt", { exact: true })).toBeVisible();
    expect(sandboxContainerId(id)).toBe("");

    await page
      .getByTestId("chat-input")
      .fill(
        "Read resume.txt from the workspace and reply with the identifier in it.",
      );
    const [uploaded] = await Promise.all([
      page.waitForResponse(
        (response) => new URL(response.url()).pathname === `${api}/file/upload`,
        { timeout: 120_000 },
      ),
      page.getByTestId("submit-button").click(),
    ]);
    expect(uploaded.ok()).toBe(true);
    await expect(
      page.getByTestId("agent-message").filter({ hasText: marker }).last(),
    ).toBeVisible({ timeout: 120_000 });
    const saved = await page.request.get(`${api}/workspace/resume.txt`);
    await expect(saved).toBeOK();
    expect(await saved.text()).toBe(marker);
    const events = (await (await page.request.get(`${api}/history`)).json())
      .items;
    const userMessage = events.find(
      (event: { kind: string; source: string }) =>
        event.kind === "MessageEvent" && event.source === "user",
    );
    expect(userMessage.llm_message.content).toEqual(
      expect.arrayContaining([expect.objectContaining({ type: "image" })]),
    );
    await capturePlatformEvidence(page, "stopped-chat-resumed-by-attachment", {
      conversationId: id,
      attachment: "resume.txt",
    });
  } finally {
    await expect(await page.request.delete(api, { headers })).toBeOK();
  }
});

test("a conversation of someone else is not found, with no history shown", async ({
  page,
  browser,
}) => {
  const owner = await login(page, "authuser");
  const headers = { "X-CSRF-Token": owner.csrfToken };
  const id = randomUUID();
  const api = `/api/conversations/${id}`;
  const marker = `PRIVATE-${id.slice(0, 8)}`;
  let created = false;
  const other = await browser.newContext({ baseURL: process.env.WEB_BASE_URL });
  try {
    await startedConversation(page.request, headers, id);
    created = true;
    await say(page.request, headers, id, `${marker} secret`);
    await stopSandbox(page.request, headers, id);

    const stranger = await other.newPage();
    await login(stranger, "chatuser");
    expect((await stranger.request.get(`${api}/history`)).status()).toBe(404);
    await stranger.goto(`/conversations/${id}`);

    await expect(stranger.getByText(marker)).toHaveCount(0);
    await expect(stranger).not.toHaveURL(new RegExp(`/conversations/${id}$`), {
      timeout: 30_000,
    });
  } finally {
    await other.close();
    if (created)
      await expect(await page.request.delete(api, { headers })).toBeOK();
  }
});

test("a conversation that is still running shows its history from the engine and takes a message at once", async ({
  page,
}) => {
  const { csrfToken } = await login(page, "authuser");
  const headers = { "X-CSRF-Token": csrfToken };
  const id = randomUUID();
  const api = `/api/conversations/${id}`;
  const marker = `LIVE-${id.slice(0, 8)}`;
  let created = false;
  try {
    await startedConversation(page.request, headers, id);
    created = true;
    await say(page.request, headers, id, `${marker} hello`);

    await page.goto(`/conversations/${id}`);

    await expect(
      page.getByTestId("user-message").filter({ hasText: `${marker} hello` }),
    ).toBeVisible({ timeout: 60_000 });
    await expect(page.getByTestId("chat-input")).toBeEnabled({
      timeout: 120_000,
    });
    await expect(page.getByTestId("conversation-opening")).toHaveCount(0);
  } finally {
    if (created)
      await expect(await page.request.delete(api, { headers })).toBeOK();
  }
});

test("a conversation that never ran opens empty without error", async ({
  page,
}) => {
  const { csrfToken } = await login(page, "authuser");
  const headers = { "X-CSRF-Token": csrfToken };
  const id = randomUUID();
  const api = `/api/conversations/${id}`;
  let created = false;
  try {
    await startedConversation(page.request, headers, id);
    created = true;
    await stopSandbox(page.request, headers, id);

    await page.goto(`/conversations/${id}`);

    await expect(page.getByTestId("chat-input")).toBeEnabled({
      timeout: 120_000,
    });
    await expect(page.getByRole("alert")).toHaveCount(0);
    await expect(page.getByTestId("user-message")).toHaveCount(0);
  } finally {
    if (created)
      await expect(await page.request.delete(api, { headers })).toBeOK();
  }
});

test("older history pages in while the sandbox is away", async ({ page }) => {
  const { csrfToken } = await login(page, "authuser");
  const headers = { "X-CSRF-Token": csrfToken };
  const id = randomUUID();
  const api = `/api/conversations/${id}`;
  const marker = `PAGE-${id.slice(0, 8)}`;
  let created = false;
  try {
    await startedConversation(page.request, headers, id);
    created = true;
    for (let index = 0; index < 60; index++)
      await say(page.request, headers, id, `${marker} #${index}`);
    await stopSandbox(page.request, headers, id);
    await page.goto(`/conversations/${id}`);

    await expect(
      page.getByTestId("user-message").filter({ hasText: `${marker} #59` }),
    ).toBeVisible({ timeout: 60_000 });
    const oldest = page
      .getByTestId("user-message")
      .filter({ hasText: `${marker} #0` });
    await expect(oldest).toHaveCount(0);
    const scroller = page.getByTestId("chat-scroll-container");
    await scroller.hover();
    const [olderPage] = await Promise.all([
      page.waitForResponse((response) => {
        const url = new URL(response.url());
        return (
          url.pathname === `${api}/history` && url.searchParams.has("page_id")
        );
      }),
      page.mouse.wheel(0, -10_000),
    ]);
    expect(olderPage.ok()).toBe(true);
    await page.mouse.wheel(0, -10_000);
    await expect(oldest).toBeVisible({ timeout: 30_000 });
    expect(sandboxContainerId(id)).toBe("");
    await expect(page.getByTestId("chat-input")).toBeEditable();
  } finally {
    if (created)
      await expect(await page.request.delete(api, { headers })).toBeOK();
  }
});
