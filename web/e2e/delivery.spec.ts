import { randomUUID } from "node:crypto";
import type { WebSocketRoute } from "@playwright/test";
import { expect, login, test } from "./fixtures";

for (const entry of ["homepage", "open chat"] as const) {
  test(`${entry}: retry after a lost acknowledgement executes the turn once`, async ({
    page,
  }) => {
    const { csrfToken } = await login(page, "chatuser");
    const headers = { "X-CSRF-Token": csrfToken };
    const prompt = `Reply only with ${randomUUID()}.`;
    let cid: string | undefined;
    let drop = true;
    await page.routeWebSocket("**/sockets/session/**", (socket) => {
      const upstream = socket.connectToServer();
      upstream.onMessage((frame) => {
        if (!drop) socket.send(frame);
      });
    });
    try {
      if (entry === "open chat") {
        cid = randomUUID();
        await expect(
          await page.request.post("/api/conversations", {
            headers,
            data: { conversation_id: cid },
            timeout: 120_000,
          }),
        ).toBeOK();
      }
      await page.goto(cid ? `/conversations/${cid}` : "/conversations");
      const editor = page.getByTestId("chat-input");
      await editor.fill(prompt);
      await page.route("**/api/conversations/*/events", async (route) => {
        if (route.request().method() !== "POST" || !drop)
          return route.continue();
        cid = new URL(route.request().url()).pathname.split("/")[3];
        const saved = await route.fetch();
        expect(saved.status()).toBe(200);
        await route.abort("connectionreset");
      });
      await page.getByTestId("submit-button").click();
      const retry =
        entry === "homepage"
          ? page
              .getByTestId("conversation-startup-progress")
              .getByRole("button")
          : page.getByTestId("chat-message-retry");
      await expect(retry).toBeVisible({ timeout: 120_000 });
      const events = async () => {
        const response = await page.request.get(
          `/api/conversations/${cid}/events/search?limit=100`,
        );
        await expect(response).toBeOK();
        return (await response.json()).items as {
          kind: string;
          source?: string;
          tool_name?: string;
          llm_message?: unknown;
        }[];
      };
      const counts = async () => {
        const history = await events();
        return {
          messages: history.filter(
            (e) =>
              e.source === "user" &&
              JSON.stringify(e.llm_message)?.includes(prompt),
          ).length,
          finishes: history.filter(
            (e) => e.kind === "ObservationEvent" && e.tool_name === "finish",
          ).length,
        };
      };
      await expect
        .poll(counts, { timeout: 120_000 })
        .toEqual({ messages: 1, finishes: 1 });
      drop = false;
      const accepted = page.waitForResponse(
        (r) =>
          r.request().method() === "POST" &&
          new URL(r.url()).pathname === `/api/conversations/${cid}/events`,
      );
      await retry.click();
      if (entry === "homepage") {
        await expect(editor).toHaveText(prompt);
        await page.getByTestId("submit-button").click();
      }
      expect((await accepted).status()).toBe(200);
      expect(await counts()).toEqual({ messages: 1, finishes: 1 });
      await expect(
        page
          .getByTestId("agent-message")
          .filter({ hasText: prompt.slice(16, -1) })
          .last(),
      ).toBeVisible({ timeout: 30_000 });
      await expect(page.getByTestId("chat-message-sending")).toHaveCount(0);
      await page.reload();
      await expect(
        page
          .getByTestId("agent-message")
          .filter({ hasText: prompt.slice(16, -1) })
          .last(),
      ).toBeVisible({ timeout: 30_000 });
      expect(await counts()).toEqual({ messages: 1, finishes: 1 });
      await editor.fill(prompt);
      await page.getByTestId("submit-button").click();
      await expect
        .poll(counts, { timeout: 120_000 })
        .toEqual({ messages: 2, finishes: 2 });
    } finally {
      if (cid)
        await expect(
          await page.request.delete(`/api/conversations/${cid}`, { headers }),
        ).toBeOK();
    }
  });
}

test("home sends and displays the saved first message when the session socket never syncs", async ({
  page,
}) => {
  const { csrfToken } = await login(page, "chatuser");
  const headers = { "X-CSRF-Token": csrfToken };
  const prompt = `Reply in one word to this delivery test ${randomUUID()}.`;
  let cid: string | undefined;
  let socketOpened = false;
  // No handshake frames reach the page. HTTP traffic is not intercepted.
  await page.routeWebSocket("**/sockets/session/**", () => {
    socketOpened = true;
  });
  try {
    await page.goto("/conversations");
    await page.getByTestId("chat-input").fill(prompt);
    const [accepted] = await Promise.all([
      page.waitForResponse(
        (r) =>
          r.request().method() === "POST" &&
          /^\/api\/conversations\/[^/]+\/events$/.test(
            new URL(r.url()).pathname,
          ),
        { timeout: 120_000 },
      ),
      page.getByTestId("submit-button").click(),
    ]);
    cid = new URL(accepted.url()).pathname.split("/")[3];
    expect(accepted.status()).toBe(200);
    expect(socketOpened).toBe(true);
    await expect(page.getByTestId("conversation-launch-view")).toHaveCount(0);
    await expect(
      page.getByTestId("user-message").filter({ hasText: prompt }),
    ).toBeVisible();
    const history = await page.request.get(
      `/api/conversations/${cid}/history`,
      {
        params: { kind: "MessageEvent", source: "user" },
      },
    );
    await expect(history).toBeOK();
    expect((await history.json()).items).toHaveLength(1);
  } finally {
    if (cid)
      await expect(
        await page.request.delete(`/api/conversations/${cid}`, { headers }),
      ).toBeOK();
  }
});

test("the runtime error card expands, copies, dismisses and opens model credentials", async ({
  page,
  context,
}) => {
  const { csrfToken } = await login(page, "chatuser");
  const headers = { "X-CSRF-Token": csrfToken },
    cid = randomUUID();
  await expect(
    await page.request.post("/api/conversations", {
      headers,
      data: { conversation_id: cid },
      timeout: 120_000,
    }),
  ).toBeOK();
  try {
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    let connected: WebSocketRoute | undefined;
    await page.routeWebSocket(`**/sockets/session/${cid}*`, (socket) => {
      socket.connectToServer();
      connected = socket;
    });
    await page.goto(`/conversations/${cid}`);
    await expect.poll(() => !!connected).toBe(true);
    const detail = "QA credential is no longer accepted. ".repeat(9).trim();
    const inject = () =>
      connected!.send(
        JSON.stringify({ type: "error", code: "ACPAuthRequired", detail }),
      );
    const id = (suffix: string) =>
      page.getByTestId(`error-message-banner-${suffix}`);
    inject();
    await expect(id("content")).toHaveText(detail);
    await expect(id("content")).toHaveClass(/line-clamp-3/);
    await id("toggle").click();
    await expect(id("content")).not.toHaveClass(/line-clamp-3/);
    await id("copy").click();
    await expect
      .poll(() => page.evaluate(() => navigator.clipboard.readText()))
      .toBe(detail);
    await id("toggle").click();
    await expect(id("content")).toHaveClass(/line-clamp-3/);
    await id("dismiss").click();
    await expect(id("content")).toHaveCount(0);
    inject();
    await id("reauth").click();
    await expect(page).toHaveURL(/\/settings\/llm$/);
    await expect(page.getByTestId("personal-model-settings")).toBeVisible();
  } finally {
    await expect(
      await page.request.delete(`/api/conversations/${cid}`, { headers }),
    ).toBeOK();
  }
});
