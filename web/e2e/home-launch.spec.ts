import { randomUUID } from "node:crypto";
import { capturePlatformEvidence, expect, login, test } from "./fixtures";

test("first-turn attachment survives launch failure, draft editing and retry", async ({
  page,
}) => {
  const { csrfToken } = await login(page, "authuser");
  const headers = { "X-CSRF-Token": csrfToken };
  const marker = `HOME${randomUUID().slice(0, 8).toUpperCase()}`,
    filename = "review.txt";
  const original = "Read the attached document.",
    edited =
      "Run cat /workspace/review.txt so its only line is visible in the tool output. Reply with that line.";
  let cid: string | undefined;
  try {
    await page.goto("/conversations");
    const editor = page.getByTestId("chat-input");
    await page.getByTestId("chat-plus-button").click();
    const [chooser] = await Promise.all([
      page.waitForEvent("filechooser"),
      page.getByTestId("add-files-and-images-button").click(),
    ]);
    await chooser.setFiles({
      name: filename,
      mimeType: "text/plain",
      buffer: Buffer.from(marker),
    });
    await expect(page.getByText(filename, { exact: true })).toBeVisible();
    await editor.fill(original);
    // Exercise both sides of sandbox creation. The eventual upload, model run and file readback are real.
    const failFirst = async (route: import("@playwright/test").Route) => {
      if (route.request().method() !== "POST") {
        await route.continue();
        return;
      }
      await route.fulfill({
        status: 503,
        json: { detail: "Simulated create outage" },
      });
    };
    await page.route("**/api/conversations", failFirst);
    await page.getByTestId("submit-button").click();
    const progress = page.getByTestId("conversation-startup-progress");
    await expect(progress.getByRole("button")).toBeVisible();
    await capturePlatformEvidence(page, "chat-home-create-failure", {
      failure: "create returns 503",
    });
    await progress.getByRole("button").click();
    await expect(page.getByTestId("new-chat")).toBeVisible();
    await expect(editor).toHaveText(original);
    await expect(page.getByText(filename, { exact: true })).toBeVisible();
    await page.unroute("**/api/conversations", failFirst);
    await editor.fill(edited);
    const uploadPattern = "**/file/upload?**";
    await page.route(uploadPattern, (route) =>
      route.fulfill({
        status: 503,
        json: { detail: "Simulated upload outage" },
      }),
    );
    const [r] = await Promise.all([
      page.waitForResponse(
        (r) =>
          new URL(r.url()).pathname === "/api/conversations" &&
          r.request().method() === "POST",
        { timeout: 120000 },
      ),
      page.getByTestId("submit-button").click(),
    ]);
    expect(r.status()).toBe(201);
    cid = (await r.json()).id;
    await expect(progress.getByRole("button")).toBeVisible();
    await capturePlatformEvidence(page, "chat-home-first-upload-failure", {
      conversationId: cid,
      failure: "upload returns 503",
    });
    await progress.getByRole("button").click();
    await expect(editor).toHaveText(edited);
    await expect(page.getByText(filename, { exact: true })).toBeVisible();
    await page.unroute(uploadPattern);
    const recreated: string[] = [];
    page.on("request", (request) => {
      if (
        new URL(request.url()).pathname === "/api/conversations" &&
        request.method() === "POST"
      )
        recreated.push(request.url());
    });
    await page.getByTestId("submit-button").click();
    await expect
      .poll(
        async () => {
          const r = await page.request.get(
            `/api/conversations/${cid}/events/search?limit=100`,
          );
          if (!r.ok()) return false;
          const { items } = (await r.json()) as {
            items: {
              kind: string;
              title?: string;
              status?: string;
              raw_input?: unknown;
            }[];
          };
          return items.some(
            (event) =>
              event.kind === "ACPToolCallEvent" &&
              event.status === "completed" &&
              `${event.title ?? ""} ${JSON.stringify(event.raw_input ?? "")}`.includes(
                filename,
              ),
          );
        },
        { timeout: 120_000 },
      )
      .toBe(true);
    await expect(
      page
        .getByTestId("agent-message")
        .filter({ hasText: marker })
        .last()
        .getByTestId("read-aloud"),
    ).toBeVisible({ timeout: 30_000 });
    const saved = await page.request.get(
      `/api/conversations/${cid}/workspace/${filename}`,
    );
    await expect(saved).toBeOK();
    expect(await saved.text()).toBe(marker);
    expect(recreated).toHaveLength(0);
    await capturePlatformEvidence(page, "chat-home-first-upload-recovered", {
      conversationId: cid,
      createdAgain: false,
    });
  } finally {
    if (cid)
      await expect(
        await page.request.delete(`/api/conversations/${cid}`, { headers }),
      ).toBeOK();
  }
});

test("home honors a legacy customize pin and falls back for a retired route", async ({
  page,
}) => {
  await login(page, "authuser");
  for (const [pin, expected] of [
    ["/customize", "/customize"],
    ["/retired-e2e-route", "/"],
  ]) {
    await page.evaluate(
      (value) =>
        localStorage.setItem(
          "nexus:pinned-home-route:default-local:-",
          JSON.stringify(value),
        ),
      pin,
    );
    await page.goto("/");
    if (expected === "/")
      await expect(page.getByTestId("new-chat")).toBeVisible();
    await expect.poll(() => new URL(page.url()).pathname).toBe(expected);
  }
  await test.step("missing credentials disable sending and link to the model settings page", async () => {
    const statusUrl = "**/api/model-routes/effective";
    await page.route(statusUrl, (route) =>
      route.fulfill({
        json: { source: "none", model: null },
      }),
    );
    await page.reload();
    await expect(page.getByTestId("new-chat-no-key")).toBeVisible();
    await expect(page.getByTestId("submit-button")).toBeDisabled();
    await page.getByTestId("home-llm-not-configured-action").click();
    await expect(page).toHaveURL(/\/settings\/llm$/);
    await expect(page.getByTestId("personal-model-settings")).toBeVisible();
    await page.unroute(statusUrl);
    await page.goto("/conversations");
    await page
      .getByTestId("chat-input")
      .fill("Draft after configuration is available");
    await expect(page.getByTestId("submit-button")).toBeEnabled();
    await expect(
      page.getByTestId("home-llm-not-configured-banner"),
    ).toHaveCount(0);
  });
});

test("a full house says so in the API's words and keeps the message for another try", async ({
  page,
}) => {
  await login(page, "authuser");
  const detail =
    "You have reached the limit of running conversations. Try again once one has stopped.";
  await page.goto("/conversations");
  await page.route("**/api/conversations", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    await route.fulfill({
      status: 429,
      headers: { "Retry-After": "30" },
      json: { detail },
    });
  });
  const editor = page.getByTestId("chat-input");
  await editor.fill("Start when there is room.");
  await page.getByTestId("submit-button").click();
  const progress = page.getByTestId("conversation-startup-progress");
  await expect(progress.getByRole("alert")).toHaveText(detail);
  await expect(progress).not.toContainText("HTTP 429");
  // Capacity is temporary, so the page says the message is kept, and it is.
  await expect(progress.getByRole("alert").locator("xpath=..")).toContainText(
    /kept|还在|還在/,
  );
  await progress.getByRole("button").click();
  await expect(page.getByTestId("new-chat")).toBeVisible();
  await expect(editor).toHaveText("Start when there is room.");
});
