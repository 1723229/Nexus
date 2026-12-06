import { randomUUID } from "node:crypto";
import { expect, login, test } from "./fixtures";

test("a cron tick starts a real result conversation without clicking Run now", async ({
  page,
}) => {
  const { csrfToken } = await login(page, "chatuser");
  const headers = { "X-CSRF-Token": csrfToken };
  const token = "TICK-" + randomUUID().slice(0, 8);
  const getRuns = async (id: number) => {
    const response = await page.request.get(`/api/schedules/${id}/executions`);
    await expect(response).toBeOK();
    return (await response.json()) as {
      id: number;
      tick: string;
      status: string;
      conversation_id: string | null;
    }[];
  };
  await page.goto("/automations");
  await page.getByTestId("schedule-add").click();
  await page.getByTestId("schedule-name").fill(token);
  await page.getByTestId("schedule-cron").fill("* * * * *");
  await page.getByTestId("schedule-prompt").fill("Reply exactly " + token);
  const [created] = await Promise.all([
    page.waitForResponse(
      (r) =>
        r.request().method() === "POST" &&
        new URL(r.url()).pathname === "/api/schedules",
    ),
    page.getByTestId("schedule-save").click(),
  ]);
  expect(created.status()).toBe(201);
  const job = (await created.json()).id as number;
  const resultIds = new Set<string>();
  try {
    await expect
      .poll(async () => (await getRuns(job)).some((x) => !!x.conversation_id), {
        timeout: 165000,
        intervals: [2500, 4000],
      })
      .toBe(true);
    const run = (await getRuns(job)).find((x) => x.conversation_id)!;
    expect(run.tick).not.toMatch(/^manual/);
    resultIds.add(run.conversation_id!);
    await page.getByTestId(`schedule-toggle-${job}`).click();
    await expect(page.getByTestId(`schedule-toggle-${job}`)).toHaveAttribute(
      "aria-checked",
      "false",
    );
    await page.getByTestId("schedule-item").filter({ hasText: token }).click();
    await page.getByTestId(`schedule-run-open-${run.id}`).click();
    await expect(
      page.getByTestId("agent-message").filter({ hasText: token }).last(),
    ).toBeVisible({ timeout: 90000 });
  } finally {
    for (const r of await getRuns(job))
      if (r.conversation_id) resultIds.add(r.conversation_id);
    await expect(
      await page.request.delete(`/api/schedules/${job}`, { headers }),
    ).toBeOK();
    for (const cid of resultIds)
      await expect(
        await page.request.delete(`/api/conversations/${cid}`, { headers }),
      ).toBeOK();
  }
});

test("schedule validation leaves existing jobs unchanged", async ({ page }) => {
  const { csrfToken } = await login(page, "chatuser");
  const name = `Validation ${randomUUID()}`;
  const headers = { "X-CSRF-Token": csrfToken };
  const create = await page.request.post("/api/schedules", {
    headers,
    data: { name, cron: "0 9 1 7 *", prompt: "Annual validation" },
  });
  expect(create.status()).toBe(201);
  const job = (await create.json()).id;
  try {
    await page.goto("/automations");
    await page.getByTestId("schedule-add").click();
    const save = page.getByTestId("schedule-save");
    await save.click();
    await expect(page.getByTestId("schedule-name")).toHaveAttribute(
      "aria-invalid",
      "true",
    );
    await page.getByTestId("schedule-name").fill(name);
    await page.getByTestId("schedule-cron").fill("bad cron");
    await save.click();
    await expect(page.getByTestId("schedule-cron")).toHaveAttribute(
      "aria-invalid",
      "true",
    );
    await page.getByTestId("schedule-cron").fill("0 9 1 7 *");
    await page.getByTestId("schedule-prompt").fill("Annual validation");
    for (const [zone, status] of [
      ["Invalid/QA", 422],
      ["UTC", 409],
    ] as const) {
      await page.getByTestId("schedule-timezone").fill(zone);
      const [result] = await Promise.all([
        page.waitForResponse(
          (r) =>
            r.request().method() === "POST" &&
            new URL(r.url()).pathname === "/api/schedules",
        ),
        save.click(),
      ]);
      expect(result.status()).toBe(status);
      await expect(page.getByTestId("schedule-editor")).toBeVisible();
    }
    await page.getByTestId("schedule-cancel").click();
    await page.reload();
    await expect(
      page.getByTestId("schedule-item").filter({ hasText: name }),
    ).toHaveCount(1);
  } finally {
    await expect(
      await page.request.delete(`/api/schedules/${job}`, { headers }),
    ).toBeOK();
  }
});

test("edit, pause, re-enable, run and delete an automation, including an unsuccessful run", async ({
  page,
  browser,
  baseURL,
}) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const actor = await login(page, "chatuser");
  const headers = { "X-CSRF-Token": actor.csrfToken };
  const team = await browser.newContext({ baseURL });
  const manager = await team.newPage();
  const jobs = new Set<number>();
  const conversations = new Set<string>();
  let projectId: number | undefined;
  let projectHeaders: Record<string, string> = {};
  const marker = `RUN-${randomUUID().slice(0, 8)}`;
  const name = `Annual review ${marker}`;
  const id = (s: string) => page.getByTestId(s);
  const persisted = async (job: number) =>
    (await page.request.get(`/api/schedules/${job}`)).json();
  const card = (job: number) =>
    page.locator(`[data-testid="schedule-item"][data-schedule-id="${job}"]`);
  const queue = async (job: number) => {
    const [r] = await Promise.all([
      page.waitForResponse(
        (r) =>
          new URL(r.url()).pathname === `/api/schedules/${job}/run` &&
          r.request().method() === "POST",
      ),
      id("schedule-run-now").click(),
    ]);
    expect(r.status()).toBe(202);
    return (await r.json()).id as number;
  };
  try {
    await page.goto("/automations");
    for (const button of ["schedule-editor-close", "schedule-cancel"]) {
      await id("schedule-add").click();
      await id(button).click();
      await expect(id("schedule-editor")).toHaveCount(0);
    }
    await id("schedule-add").click();
    await id("schedule-name").fill(name);
    await id("schedule-cron").fill("0 9 1 7 *");
    await id("schedule-prompt").fill("Annual reminder");
    const [created] = await Promise.all([
      page.waitForResponse(
        (r) =>
          new URL(r.url()).pathname === "/api/schedules" &&
          r.request().method() === "POST",
      ),
      id("schedule-save").click(),
    ]);
    expect(created.status()).toBe(201);
    const job = (await created.json()).id as number;
    jobs.add(job);
    await test.step("edit and persist cadence, timezone, agent, overlap and prompt", async () => {
      await card(job).press("Enter");
      await id("schedule-edit").click();
      await id("schedule-name").fill(name + " revised");
      await id("schedule-cron").fill("12 10 2 7 *");
      await id("schedule-timezone").fill("Asia/Shanghai");
      await id("schedule-prompt").fill(`Reply exactly ${marker}`);
      for (const [field, key] of [
        ["schedule-overlap", "allow"],
      ]) {
        await id(field).click();
        await page.locator(`[role="option"][data-key="${key}"]`).click();
      }
      await id("schedule-save").click();
      await expect
        .poll(() => persisted(job))
        .toMatchObject({
          name: name + " revised",
          cron: "12 10 2 7 *",
          timezone: "Asia/Shanghai",
          overlap_policy: "allow",
          prompt: `Reply exactly ${marker}`,
        });
      await page.reload();
      await expect(card(job)).toContainText(name + " revised");
    });
    await test.step("pause, read the reason, and re-enable", async () => {
      const toggle = id(`schedule-toggle-${job}`);
      await toggle.click();
      await expect
        .poll(() => persisted(job))
        .toMatchObject({
          enabled: false,
          disabled_reason: "disabled_by_owner",
        });
      await card(job).click();
      await expect(id("schedule-disabled-reason")).toBeVisible();
      await id("schedule-detail-close").click();
      await toggle.click();
      await expect
        .poll(() => persisted(job))
        .toMatchObject({ enabled: true, disabled_reason: null });
    });
    await card(job).click();
    const okRun = await queue(job);
    await id("schedule-detail-close").click();

    // Downgrading the owner must cancel the queued work before a sandbox is started.
    projectHeaders = {
      "X-CSRF-Token": (await login(manager, "user")).csrfToken,
    };
    const project = await manager.request.post("/api/v1/projects", {
      headers: projectHeaders,
      data: { name, visibility: "private" },
    });
    expect(project.status()).toBe(201);
    projectId = (await project.json()).id;
    const memberPath = `/api/v1/projects/${projectId}/members`;
    await expect(
      await manager.request.post(memberPath, {
        headers: projectHeaders,
        data: { user_id: actor.id, role: "member" },
      }),
    ).toBeOK();
    const fixture = await page.request.post("/api/schedules", {
      headers,
      data: {
        name: name + " revoked",
        prompt: "Annual review",
        cron: "0 9 1 7 *",
        project_id: projectId,
      },
    });
    expect(fixture.status()).toBe(201);
    const failedJob = (await fixture.json()).id as number;
    jobs.add(failedJob);
    await expect(
      await manager.request.patch(`${memberPath}/${actor.id}`, {
        headers: projectHeaders,
        data: { role: "viewer" },
      }),
    ).toBeOK();
    await page.reload();
    await card(failedJob).click();
    const badRun = await queue(failedJob);
    const run = async (jobId: number, runId: number) => {
      const result = await page.request.get(
        `/api/schedules/${jobId}/executions`,
      );
      await expect(result).toBeOK();
      return (
        (await result.json()) as {
          id: number;
          status: string;
          conversation_id: string | null;
          error: string | null;
        }[]
      ).find((item) => item.id === runId);
    };
    await test.step("revoked project write access cancels the run and explains why", async () => {
      await expect
        .poll(async () => (await run(failedJob, badRun))?.status, {
          timeout: 140000,
          intervals: [1500, 3000],
        })
        .toBe("cancelled");
      const cancelled = await run(failedJob, badRun);
      expect(cancelled?.conversation_id).toBeNull();
      expect(await persisted(failedJob)).toMatchObject({
        enabled: false, disabled_reason: "project_read_only",
      });
      const error = cancelled?.error;
      expect(error).toBeTruthy();
      await expect(id(`schedule-run-${badRun}`)).toContainText(error!, {
        timeout: 25000,
      });
      await expect(id(`schedule-run-open-${badRun}`)).toHaveCount(0);
    });
    await id("schedule-detail-close").click();
    await test.step("open the actual worker-generated conversation", async () => {
      await expect
        .poll(async () => (await run(job, okRun))?.status, {
          timeout: 150000,
          intervals: [1500, 3000],
        })
        .toBe("succeeded");
      const cid = (await run(job, okRun))?.conversation_id;
      expect(cid).toBeTruthy();
      conversations.add(cid!);
      await card(job).getByRole("heading").click();
      await expect(id("schedule-detail")).toBeVisible();
      await id(`schedule-run-open-${okRun}`).click();
      await expect(page).toHaveURL(new RegExp(cid!));
      await expect(
        page.getByTestId("agent-message").filter({ hasText: marker }).last(),
      ).toBeVisible({ timeout: 60000 });
    });
    await page.goto("/automations");
    await card(job).click();
    await id("schedule-delete").click();
    await id("cancel-button").click();
    expect((await persisted(job)).id).toBe(job);
    await id("schedule-delete").click();
    await id("confirm-button").click();
    await expect(card(job)).toHaveCount(0);
    expect((await page.request.get(`/api/schedules/${job}`)).status()).toBe(
      404,
    );
    jobs.delete(job);
  } finally {
    for (const job of jobs) {
      const runs = await page.request.get(`/api/schedules/${job}/executions`);
      if (runs.ok())
        for (const r of await runs.json())
          if (r.conversation_id) conversations.add(r.conversation_id);
      await expect(
        await page.request.delete(`/api/schedules/${job}`, { headers }),
      ).toBeOK();
    }
    for (const cid of conversations)
      await expect(
        await page.request.delete(`/api/conversations/${cid}`, { headers }),
      ).toBeOK();
    if (projectId)
      await expect(
        await manager.request.delete(`/api/v1/projects/${projectId}`, {
          headers: projectHeaders,
        }),
      ).toBeOK();
    await team.close();
  }
});
