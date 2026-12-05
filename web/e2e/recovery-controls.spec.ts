import { randomUUID } from "node:crypto";
import { expect, login, test } from "./fixtures";

test("retry a rejected send exactly once and discard a second rejected send", async ({
  page,
}) => {
  const { csrfToken } = await login(page, "chatuser");
  const headers = { "X-CSRF-Token": csrfToken };
  const cid = randomUUID(),
    api = "/api/conversations/" + cid;
  await expect(
    await page.request.post("/api/conversations", {
      headers,
      data: { conversation_id: cid, tags: { acpserver: "codex" } },
      timeout: 120000,
    }),
  ).toBeOK();
  try {
    await page.goto("/conversations/" + cid);
    let reject = true;
    await page.route("**" + api + "/events", (route) =>
      reject && route.request().method() === "POST"
        ? route.fulfill({
            status: 422,
            json: { detail: "QA rejected the message before persistence." },
          })
        : route.continue(),
    );
    const log = async (text: string) => {
      const result = await page.request.get(api + "/events/search?limit=100");
      await expect(result).toBeOK();
      return (await result.json()).items.filter(
        (x: { source?: string; llm_message?: unknown }) =>
          x.source === "user" &&
          JSON.stringify(x.llm_message ?? {}).includes(text),
      ).length;
    };
    const input = page.getByTestId("chat-input"),
      submit = page.getByTestId("submit-button");
    const message = "Reply exactly with RETRIED-" + cid.slice(0, 8);
    await input.fill(message);
    await submit.click();
    await expect(page.getByTestId("chat-message-error")).toBeVisible();
    expect(await log(message)).toBe(0);
    reject = false;
    await page.getByTestId("chat-message-retry").click();
    await expect(
      page
        .getByTestId("agent-message")
        .filter({ hasText: "RETRIED-" + cid.slice(0, 8) })
        .last()
        .getByTestId("read-aloud"),
    ).toBeVisible({ timeout: 120000 });
    expect(await log(message)).toBe(1);
    const discard = "Discard " + cid;
    reject = true;
    await input.fill(discard);
    await submit.click();
    await page.getByTestId("chat-message-dismiss").click();
    await expect(page.getByTestId("chat-message-error")).toHaveCount(0);
    await page.reload();
    await expect(input).toBeEditable();
    expect(await log(discard)).toBe(0);
  } finally {
    await expect(await page.request.delete(api, { headers })).toBeOK();
  }
});

test("expand a long user message, switch Markdown to source, then close its file tab", async ({
  page,
}) => {
  const { csrfToken } = await login(page, "chatuser");
  const headers = { "X-CSRF-Token": csrfToken };
  const cid = randomUUID(),
    api = "/api/conversations/" + cid,
    name = "example.md";
  await expect(
    await page.request.post("/api/conversations", {
      headers,
      data: { conversation_id: cid, tags: { acpserver: "codex" } },
      timeout: 120000,
    }),
  ).toBeOK();
  try {
    const text = Array.from(
        { length: 40 },
        (_, n) => "Workspace note line " + n,
      ).join("\n"),
      title = "Source check " + cid.slice(0, 8);
    await expect(
      await page.request.post(api + "/events", {
        headers,
        data: { role: "user", content: [{ type: "text", text }], run: false },
      }),
    ).toBeOK();
    await expect(
      await page.request.post(api + "/file/upload", {
        headers,
        params: { path: "/workspace/" + name },
        multipart: {
          file: {
            name,
            mimeType: "text/markdown",
            buffer: Buffer.from("# " + title + "\n"),
          },
        },
      }),
    ).toBeOK();
    await page.goto("/conversations/" + cid);
    const expand = page.getByTestId("chat-message-expand");
    await expect(expand).toBeVisible();
    await expand.click();
    await expect(expand).toHaveCount(0);
    await expect(
      page.getByTestId("chat-message-truncation-gradient"),
    ).toHaveCount(0);
    await expect(page.getByTestId("user-message")).toContainText(
      "Workspace note line 39",
    );
    const panel = page.getByTestId("right-panel-toggle");
    if ((await panel.getAttribute("aria-pressed")) !== "true")
      await panel.click();
    const tab = page.getByTestId("conversation-tab-files");
    if ((await tab.getAttribute("aria-selected")) !== "true") await tab.click();
    await page
      .getByTestId("files-tab-tree")
      .getByText(name, { exact: true })
      .click();
    await expect(
      page.getByRole("tabpanel").getByRole("heading", { name: title }),
    ).toBeVisible();
    await page
      .getByTestId("files-tab-content-mode-toggle-option-plain")
      .click();
    await expect(page.getByTestId("files-tab-content")).toContainText(
      "# " + title,
    );
    await page.getByTestId("files-tab-content-mode-toggle-option-rich").click();
    await expect(
      page.getByRole("tabpanel").getByRole("heading", { name: title }),
    ).toBeVisible();
    const chip = page
      .locator('[data-testid^="file-quick-row-item-"]')
      .filter({ hasText: name });
    await chip.hover();
    const close = page.locator(
      '[data-testid^="file-quick-row-close-"][data-testid$="example.md"]',
    );
    await close.click();
    await expect(chip).toHaveCount(0);
    await expect(
      page.getByTestId("files-tab-tree").getByText(name, { exact: true }),
    ).toBeVisible();
  } finally {
    await expect(await page.request.delete(api, { headers })).toBeOK();
  }
});

test("retry the failed project memory listing and selected file read", async ({
  page,
}) => {
  const { csrfToken } = await login(page, "chatuser"),
    headers = { "X-CSRF-Token": csrfToken };
  const created = await page.request.post("/api/v1/projects", {
    headers,
    data: {
      name: "Memory retry " + randomUUID().slice(0, 8),
      visibility: "private",
    },
  });
  expect(created.status()).toBe(201);
  const id = (await created.json()).id,
    path = "/api/v1/projects/" + id + "/memory",
    name = "retry.md",
    content = "Recovered content " + randomUUID();
  try {
    let failList = true,
      failFile = true;
    await page.route("**" + path, (route) =>
      route.fulfill(
        failList
          ? { status: 503, json: { detail: "QA list outage" } }
          : {
              status: 200,
              json: [
                {
                  name,
                  size: 16,
                  revision: "fixture",
                  updated_at: new Date().toISOString(),
                },
              ],
            },
      ),
    );
    await page.route("**" + path + "/" + name, (route) =>
      route.fulfill(
        failFile
          ? { status: 503, json: { detail: "QA read outage" } }
          : { status: 200, json: { name, revision: "fixture", content } },
      ),
    );
    await page.goto("/projects/" + id);
    const memory = page.getByTestId("memory-section");
    await expect(memory.getByRole("alert")).toBeVisible({ timeout: 30000 });
    failList = false;
    await memory.getByRole("button").click();
    await memory.getByTestId("memory-file-" + name).click();
    await expect(memory.getByRole("alert")).toBeVisible({ timeout: 30000 });
    failFile = false;
    await memory.getByRole("button").filter({ hasNotText: name }).click();
    await expect(memory.getByTestId("memory-content")).toHaveText(content);
  } finally {
    await expect(
      await page.request.delete("/api/v1/projects/" + id, { headers }),
    ).toBeOK();
  }
});
