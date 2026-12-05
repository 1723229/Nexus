import { randomUUID } from "node:crypto";
import { expect, login, test } from "./fixtures";

for (const provider of ["claude-code", "codex"] as const) {
  test(`${provider}: track a task, read real terminal output and compact the conversation`, async ({
    page,
  }) => {
    const { csrfToken } = await login(page, "chatuser");
    const headers = { "X-CSRF-Token": csrfToken };
    const created = await page.request.post("/api/conversations", {
      headers,
      data: { tags: { acpserver: provider } },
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
          `Then use the terminal to run echo ${marker} and report its output. ` +
          "Leave the task in progress until my next message.",
      );
      await expect(
        page
          .getByTestId("agent-message")
          .filter({ hasText: marker })
          .last()
          .getByTestId("read-aloud"),
      ).toBeVisible({ timeout: 120_000 });
      const toggle = page.getByTestId("right-panel-toggle");
      if ((await toggle.getAttribute("aria-pressed")) !== "true")
        await toggle.click();
      await page.getByRole("tab", { name: /Terminal|终端|終端/i }).click();
      await expect(page.locator(".xterm-rows")).toContainText(marker, {
        timeout: 30_000,
      });
      await page
        .getByRole("tab", { name: /Task List|任务列表|任務列表/i })
        .click();
      const taskRow = page
        .getByRole("tabpanel")
        .locator("[data-active]")
        .filter({ hasText: suffix });
      await expect(taskRow).toHaveAttribute("data-active", "true");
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
