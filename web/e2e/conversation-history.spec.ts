import { randomUUID } from "node:crypto";
import {
  capturePlatformEvidence,
  expect,
  login,
  sandboxContainerId,
  selectPlatformExecutor,
  test,
} from "./fixtures";

for (const provider of ["claude-code", "codex"] as const) {
  test(`${provider}: stream, use an uploaded file, stop and reopen the same chat`, async ({
    page,
  }) => {
    const { csrfToken } = await login(page, "chatuser");
    const headers = { "X-CSRF-Token": csrfToken };
    const tag = randomUUID().slice(0, 8);
    await selectPlatformExecutor(page, provider);
    await page.goto("/conversations");
    const synced = new Set<string>();
    const firstSendAfterSync = new Map<string, boolean>();
    const textFrames = new Map<string, number>();
    page.on("websocket", (socket) => {
      const path = new URL(socket.url()).pathname;
      const id = path.match(/^\/sockets\/session\/([^/]+)$/)?.[1];
      if (!id) return;
      socket.on("framereceived", ({ payload }) => {
        if (typeof payload !== "string") return;
        const frame = JSON.parse(payload);
        if (frame.type === "sync") synced.add(id);
        if (frame.type === "delta" && frame.kind === "text" && frame.content)
          textFrames.set(id, (textFrames.get(id) ?? 0) + 1);
      });
    });
    page.on("request", (request) => {
      if (request.method() !== "POST") return;
      const id = new URL(request.url()).pathname.match(
        /^\/api\/conversations\/([^/]+)\/events$/,
      )?.[1];
      if (id && !firstSendAfterSync.has(id))
        firstSendAfterSync.set(id, synced.has(id));
    });

    await page.evaluate((marker) => {
      const sizes = new Set<number>();
      const record = () => {
        const messages = document.querySelectorAll<HTMLElement>(
          'article[data-testid="agent-message"]',
        );
        const text = Array.from(messages).find((el) =>
          el.innerText.includes(marker),
        );
        if (
          !text?.getClientRects().length ||
          text.querySelector('[data-testid="read-aloud"]')
        )
          return;
        sizes.add(text.innerText.length);
        document.body.dataset.qaStreamSizes = String(sizes.size);
        if (sizes.size > 1) observer.disconnect();
      };
      const observer = new MutationObserver(record);
      observer.observe(document.body, {
        childList: true,
        subtree: true,
        characterData: true,
      });
    }, `QA-${tag}`);
    await page
      .getByTestId("chat-input")
      .fill(
        `Write eight sentences about the weather, each starting with QA-${tag}.`,
      );
    const progressImage = process.env.NEXUS_E2E_GALLERY
      ? page
          .getByTestId("conversation-startup-progress")
          .waitFor({ state: "visible", timeout: 90_000 })
          .then(() => page.screenshot())
      : undefined;
    const [created] = await Promise.all([
      page.waitForResponse(
        (r) =>
          new URL(r.url()).pathname === "/api/conversations" &&
          r.request().method() === "POST",
        { timeout: 120_000 },
      ),
      page.getByTestId("submit-button").click(),
    ]);
    expect(created.status()).toBe(201);
    const createdChat = await created.json();
    const { id } = createdChat;
    const api = `/api/conversations/${id}`;
    try {
      if (progressImage)
        await capturePlatformEvidence(
          page,
          `${provider}-startup`,
          { conversationId: id, executor: provider, tag },
          await progressImage,
        );
      expect(createdChat).not.toHaveProperty("agent.acp_server");
      const answer = page
        .getByTestId("agent-message")
        .filter({ hasText: `QA-${tag}` });
      if (process.env.NEXUS_E2E_GALLERY) {
        await expect(answer.last()).toBeVisible({ timeout: 120_000 });
        await capturePlatformEvidence(page, `${provider}-stream`, {
          conversationId: id,
          tag,
          deltaFrames: textFrames.get(id),
          partialText: (await answer.last().innerText()).slice(0, 180),
        });
      }
      await expect(answer.last().getByTestId("read-aloud")).toBeVisible({
        timeout: 120_000,
      });
      expect(
        firstSendAfterSync.get(id),
        "First send follows the real session sync",
      ).toBe(true);
      const deltaFrames = textFrames.get(id) ?? 0;
      expect(deltaFrames).toBeGreaterThan(1);
      expect(
        Number(await page.locator("body").getAttribute("data-qa-stream-sizes")),
      ).toBeGreaterThan(1);

      const secret = `E2E-${randomUUID()}`;
      const attach = async () => {
        await page.getByTestId("chat-plus-button").click();
        const [chooser] = await Promise.all([
          page.waitForEvent("filechooser"),
          page.getByTestId("add-files-and-images-button").click(),
        ]);
        await chooser.setFiles({
          name: "note.txt",
          mimeType: "text/plain",
          buffer: Buffer.from(secret),
        });
        await expect(
          page.getByText("note.txt", { exact: true }).first(),
        ).toBeVisible();
      };
      await attach();
      await page.getByText("note.txt", { exact: true }).first().hover();
      await page.getByRole("button", { name: /note\.txt/i }).click();
      await expect(page.getByText("note.txt", { exact: true })).toHaveCount(0);
      await attach();
      await page
        .getByTestId("chat-input")
        .fill(
          "Use a tool to read /workspace/note.txt. Reply only with its contents.",
        );
      const [uploaded] = await Promise.all([
        page.waitForResponse(
          (r) =>
            new URL(r.url()).pathname === `${api}/file/upload` &&
            r.request().method() === "POST",
        ),
        page.getByTestId("submit-button").click(),
      ]);
      expect(uploaded.status()).toBe(200);
      const fileReply = page
        .getByTestId("agent-message")
        .filter({ hasText: secret });
      await expect(fileReply.last().getByTestId("read-aloud")).toBeVisible({
        timeout: 120_000,
      });
      const events = await page.request.get(`${api}/events/search?limit=100`);
      await expect(events).toBeOK();
      expect(
        (await events.json()).items.some(
          (e: { kind: string; status?: string }) =>
            e.kind === "ACPToolCallEvent" && e.status === "completed",
        ),
      ).toBe(true);
      const input = page.getByTestId("chat-input");
      const draft = `Unsent draft ${tag}`;
      await input.fill(draft);
      await page.reload();
      await expect(input).toHaveText(draft, { timeout: 60_000 });
      await input.fill("");

      const oldContainer = sandboxContainerId(id);
      expect(oldContainer).not.toBe("");
      await page.goto("/projects");
      await expect(
        await page.request.post(`${api}/runtime/stop`, { headers }),
      ).toBeOK();
      await page.goto(`/conversations/${id}`);
      await expect(fileReply).toHaveCount(1, { timeout: 120_000 });
      await expect(answer).toHaveCount(1);
      await expect(page.getByTestId("chat-input")).toBeEditable();
      expect(sandboxContainerId(id)).toBe("");
      await input.fill(
        "What was the prefix of my first message's eight sentences? Repeat that prefix including the code, without tools.",
      );
      await page.getByTestId("submit-button").click();
      await expect(
        page
          .getByTestId("agent-message")
          .filter({ hasText: `QA-${tag}` })
          .nth(1)
          .getByTestId("read-aloud"),
      ).toBeVisible({ timeout: 120_000 });
      const restoredContainer = sandboxContainerId(id);
      expect(restoredContainer).not.toBe("");
      expect(restoredContainer).not.toBe(oldContainer);
      const persistedFile = await page.request.get(`${api}/workspace/note.txt`);
      await expect(persistedFile).toBeOK();
      expect(await persistedFile.text()).toBe(secret);
      await capturePlatformEvidence(page, `${provider}-remounted`, {
        conversationId: id,
        tag,
        deltaFrames,
        oldContainer,
        restoredContainer,
        workspacePath: "/workspace/note.txt",
      });
    } finally {
      await expect(await page.request.delete(api, { headers })).toBeOK();
    }
  });
}

test("an event appended while the first history page is in flight appears exactly once", async ({
  page,
}) => {
  const { csrfToken } = await login(page, "chatuser");
  const headers = { "X-CSRF-Token": csrfToken };
  const id = randomUUID();
  const api = `/api/conversations/${id}`;
  const created = await page.request.post("/api/conversations", {
    headers,
    data: { conversation_id: id },
    timeout: 120_000,
  });
  expect(created.status()).toBe(201);
  const initial = `Before snapshot ${id}`;
  const later = `After snapshot ${id}`;
  const append = (text: string) =>
    page.request.post(`${api}/events`, {
      headers,
      data: { role: "user", content: [{ type: "text", text }], run: false },
    });
  try {
    await expect(await append(initial)).toBeOK();
    let interleaved = false;
    let tailSeq: number | undefined;
    const countRequests: string[] = [];
    const socketCursors: string[] = [];
    page.on("request", (request) => {
      if (new URL(request.url()).pathname === `${api}/events/count`)
        countRequests.push(request.url());
    });
    page.on("websocket", (socket) => {
      const url = new URL(socket.url());
      if (url.pathname === `/sockets/session/${id}`)
        socketCursors.push(url.searchParams.get("after_seq") ?? "");
    });
    // Delay delivery of the real HTTP page until a second real writer has appended an event.
    const legacy = process.env.NEXUS_E2E_HISTORY_PROTOCOL === "legacy";
    await page.route(
      `**${api}/${legacy ? "events/search" : "history"}?**`,
      async (route) => {
        const response = await route.fetch();
        if (!interleaved) {
          interleaved = true;
          tailSeq = (await response.json()).tail_seq;
          await expect(await append(later)).toBeOK();
        }
        await route.fulfill({ response });
      },
    );
    await page.goto(`/conversations/${id}`);
    await expect(page.getByText(initial, { exact: true }).first()).toBeVisible({
      timeout: 90_000,
    });
    await expect(page.getByText(later, { exact: true }).first()).toBeVisible({
      timeout: 90_000,
    });
    expect(interleaved).toBe(true);
    if (legacy) {
      // Explicit compatibility run on a sandbox image predating tail_seq.
      expect(tailSeq).toBeUndefined();
      expect(socketCursors.some((cursor) => /^(-1|\d+)$/.test(cursor))).toBe(
        true,
      );
    } else {
      expect(Number.isSafeInteger(tailSeq)).toBe(true);
      expect(socketCursors).toContain(String(tailSeq));
      expect(countRequests).toHaveLength(0);
    }
    const messages = page.getByTestId("user-message");
    await expect(messages.filter({ hasText: later })).toHaveCount(1);
  } finally {
    await expect(await page.request.delete(api, { headers })).toBeOK();
  }
});
