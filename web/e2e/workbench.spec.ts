import { randomUUID } from "node:crypto";
import {
  capturePlatformEvidence,
  expect,
  login,
  selectPlatformExecutor,
  test,
} from "./fixtures";

for (const provider of ["claude-code", "codex"] as const) {
  test(`${provider}: track a task, read real terminal output and compact the conversation`, async ({
    page,
  }) => {
    const { csrfToken } = await login(page, "chatuser");
    await selectPlatformExecutor(page, provider);
    const headers = { "X-CSRF-Token": csrfToken };
    const created = await page.request.post("/api/conversations", {
      headers,
      data: {},
      timeout: 120_000,
    });
    expect(created.status()).toBe(201);
    const { id } = await created.json();
    const api = `/api/conversations/${id}`;
    const suffix = randomUUID().slice(0, 8);
    const task = `Review sample ${suffix}`;
    const marker = `WORKBENCH-${suffix}`;
    const tracker =
      provider === "codex"
        ? "the conversation-local workbench task_tracker MCP"
        : "native TaskCreate and TaskUpdate (discover them with ToolSearch if needed)";
    const send = async (text: string) => {
      await page.getByTestId("chat-input").fill(text);
      await page.getByTestId("submit-button").click();
    };
    try {
      await page.setViewportSize({ width: 1600, height: 960 });
      await page.goto(`/conversations/${id}`);
      await send(
        `Use ${tracker} to save ONE task titled "${task}" and mark it in progress. ` +
          `Leave it in progress until my next message and confirm with START-${suffix}.`,
      );
      await expect(
        page
          .getByTestId("agent-message")
          .filter({ hasText: `START-${suffix}` })
          .last()
          .getByTestId("read-aloud"),
      ).toBeVisible({ timeout: 120_000 });
      const previousReplies = await page.getByTestId("reply-actions").count();
      // The terminal panel renders the visible rows at the end of its scrollback.
      await send(
        `Run only the shell command echo ${marker}, then reply with its output.`,
      );
      const reply = page
        .getByTestId("agent-message")
        .filter({ hasText: marker })
        .last();
      const replyActions = reply.getByTestId("reply-actions");
      await expect(replyActions.getByTestId("read-aloud")).toBeVisible({
        timeout: 120_000,
      });
      await expect(replyActions).toHaveCount(1);
      await expect(page.getByTestId("reply-actions")).toHaveCount(
        previousReplies + 1,
      );
      const copy = replyActions.getByTestId("copy-to-clipboard");
      await expect(copy).toBeVisible();
      await page
        .context()
        .grantPermissions(["clipboard-read", "clipboard-write"]);
      await copy.click();
      await expect
        .poll(() => page.evaluate(() => navigator.clipboard.readText()))
        .toContain(marker);
      let revealedTerminalOutput = false;
      for (const group of await page
        .locator('[data-testid="event-group"][data-has-tools="true"]')
        .all()) {
        const summary = group.getByTestId("event-group-toggle");
        const expanded =
          (await summary.getAttribute("aria-expanded")) === "true";
        if (!expanded) await summary.click();
        const body = group.getByTestId("event-group-content");
        const terminal = body
          .getByTestId("generic-event-message-title")
          .filter({ hasText: marker });
        const disclosure = terminal.getByRole("button", { expanded: false });
        if (await disclosure.count()) await disclosure.click();
        const output = body
          .locator("code")
          .filter({ hasText: new RegExp(`^${marker}$`) })
          .first();
        if (await output.isVisible()) {
          revealedTerminalOutput = true;
          break;
        }
        if (!expanded) await summary.click();
      }
      expect(revealedTerminalOutput).toBe(true);
      await expect(
        page.getByText(/^(Execution plan|执行计划|執行計畫)$/),
      ).toHaveCount(0);
      await capturePlatformEvidence(page, `${provider}-execution-record`, {
        conversationId: id,
        executor: provider,
      });
      const toggle = page.getByTestId("right-panel-toggle");
      if ((await toggle.getAttribute("aria-pressed")) !== "true")
        await toggle.click();
      await page.getByRole("tab", { name: /Terminal|终端|終端/i }).click();
      await expect(page.locator(".xterm-rows")).toContainText(marker, {
        timeout: 30_000,
      });
      await capturePlatformEvidence(page, `${provider}-terminal-output`, {
        conversationId: id,
        marker,
      });
      await page
        .getByRole("tab", { name: /Task List|任务列表|任務列表/i })
        .click();
      const taskRow = page
        .getByRole("tabpanel")
        .locator("[data-active]")
        .filter({ hasText: suffix });
      await expect(taskRow).toHaveAttribute("data-active", "true");
      await expect(
        page.getByRole("tabpanel").getByRole("progressbar"),
      ).toHaveAttribute("value", "0");
      await capturePlatformEvidence(page, `${provider}-task-list-open`, {
        conversationId: id,
        completed: 0,
      });
      await send(
        `Use ${tracker} to mark "${task}" complete and verify its status. Reply with DONE-${suffix}.`,
      );
      await expect(
        page
          .getByTestId("agent-message")
          .filter({ hasText: `DONE-${suffix}` })
          .last()
          .getByTestId("read-aloud"),
      ).toBeVisible({ timeout: 120_000 });
      await expect(taskRow).toHaveAttribute("data-active", "false");
      await expect(taskRow.locator("svg.text-muted")).toHaveCount(1);
      await expect(
        page.getByRole("tabpanel").getByRole("progressbar"),
      ).toHaveAttribute("value", "1");
      await page.reload();
      if ((await toggle.getAttribute("aria-pressed")) !== "true")
        await toggle.click();
      const restored = page.getByRole("tab", {
        name: /Task List|任务列表|任務列表/i,
      });
      if ((await restored.getAttribute("aria-selected")) !== "true")
        await restored.click();
      await expect(taskRow).toHaveAttribute("data-active", "false");
      await expect(
        page.getByRole("tabpanel").getByRole("progressbar"),
      ).toHaveAttribute("value", "1");
      await capturePlatformEvidence(page, `${provider}-task-list-restored`, {
        conversationId: id,
        completed: 1,
      });

      if ((await toggle.getAttribute("aria-pressed")) !== "true")
        await toggle.click();
      await page.getByRole("tab", { name: /Usage|用量|使用量/i }).click();
      const [compacted] = await Promise.all([
        page.waitForResponse(
          (response) =>
            response.url().endsWith(`${api}/condense`) &&
            response.request().method() === "POST",
          { timeout: 120_000 },
        ),
        page.getByTestId("compact-context-button").click(),
      ]);
      expect(compacted.status()).toBe(200);
    } finally {
      await expect(await page.request.delete(api, { headers })).toBeOK();
    }
  });
}
