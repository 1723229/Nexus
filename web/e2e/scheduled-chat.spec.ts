import { randomUUID } from "node:crypto";
import { capturePlatformEvidence, expect, login, selectPlatformExecutor, test } from "./fixtures";

for (const provider of ["codex", "claude-code"] as const) {
  test(`${provider}: chat can find, create and pause tasks shown on Automations`, async ({ page }) => {
    const { csrfToken } = await login(page, "chatuser");
    await selectPlatformExecutor(page, provider);
    const headers = { "X-CSRF-Token": csrfToken };
    const cid = randomUUID();
    const existingTask = `QA-check-${randomUUID().slice(0, 8)}`;
    const newTask = `QA-review-${randomUUID().slice(0, 8)}`;
    const jobs = async (): Promise<{ id: number; name: string; enabled: boolean; cron: string }[]> => {
      const result = await page.request.get("/api/schedules");
      await expect(result).toBeOK();
      return result.json();
    };
    const tasks = await page.context().newPage();
    let conversationCreated = false;
    try {
      await tasks.goto("/automations");
      await tasks.getByTestId("schedule-add").click();
      await tasks.getByTestId("schedule-name").fill(existingTask);
      await tasks.getByTestId("schedule-cron").fill("4 3 1 7 *");
      await tasks.getByTestId("schedule-timezone").fill("UTC");
      await tasks.getByTestId("schedule-prompt").fill("Annual QA review");
      await tasks.getByTestId("schedule-save").click();
      await expect(tasks.getByText(existingTask, { exact: true })).toBeVisible();

      const create = await page.request.post("/api/conversations", {
        headers, timeout: 120_000, data: { conversation_id: cid },
      });
      expect(create.status()).toBe(201);
      conversationCreated = true;
      await page.goto(`/conversations/${cid}`);
      const turn = async (prompt: string, expected: string) => {
        const completedAnswers = page.getByTestId("agent-message").filter({ hasText: expected }).getByTestId("read-aloud");
        const previous = await completedAnswers.count();
        await page.getByTestId("chat-input").fill(prompt);
        await page.getByTestId("submit-button").click();
        await expect(completedAnswers.nth(previous)).toBeVisible({ timeout: 120_000 });
      };
      await turn("Use the Nexus Automations tools to list the names of my existing scheduled tasks. Do not use files or shell.", existingTask);
      await turn(`Create a real personal Automation named ${newTask}, cron '18 9 1 7 *', timezone UTC, prompt 'Annual QA review'. Use the platform tool, enable the task and confirm its name.`, newTask);
      const job = (await jobs()).find(item => item.name === newTask);
      expect(job).toMatchObject({ enabled: true, cron: "18 9 1 7 *" });
      await tasks.reload();
      await expect(tasks.getByText(newTask, { exact: true })).toBeVisible();
      await turn(`Pause the platform Automation ${newTask} with its tool, retain its record and confirm the name.`, newTask);
      expect((await jobs()).find(item => item.id === job!.id)?.enabled).toBe(false);
      await tasks.reload();
      await expect(tasks.getByTestId(`schedule-toggle-${job!.id}`)).toHaveAttribute("aria-checked", "false");
      await capturePlatformEvidence(page, `${provider}-chat-schedule-reply`, { conversationId: cid });
      await capturePlatformEvidence(tasks, `${provider}-chat-schedule-paused`, { conversationId: cid, jobId: job!.id });
    } finally {
      if (conversationCreated) await expect(await page.request.delete(`/api/conversations/${cid}`, { headers })).toBeOK();
      for (const job of await jobs()) {
        if (job.name === existingTask || job.name === newTask) {
          await expect(await page.request.delete(`/api/schedules/${job.id}`, { headers })).toBeOK();
        }
      }
      await tasks.close();
    }
  });
}
