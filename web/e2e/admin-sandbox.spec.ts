import { randomUUID } from "node:crypto";
import type { APIRequestContext, Page } from "@playwright/test";
import { capturePlatformEvidence, expect, login, test } from "./fixtures";

/**
 * The administrator's Sandboxes page on the real stack: the platform's limits, one user's own limits, the
 * running sandboxes and the log. The limits are shared by everyone on the deployment, so every test puts back
 * what it changed.
 */

const API = "/api/admin/sandbox";

type Quota = {
  platform: Record<string, number | null>;
  users: {
    user_id: number;
    max_per_user: number | null;
    memory_mib: number | null;
    cpu_millicores: number | null;
    pids_limit: number | null;
  }[];
};

async function quotaOf(request: APIRequestContext): Promise<Quota> {
  const read = await request.get(`${API}/quota`);
  await expect(read).toBeOK();
  return read.json();
}

function platformValues(row: Quota["platform"]) {
  const {
    max_live,
    max_per_user,
    idle_minutes,
    retain_days,
    planning_memory_mib,
    reserve_percent,
    memory_mib,
    cpu_millicores,
    pids_limit,
  } = row;
  return {
    max_live,
    max_per_user,
    idle_minutes,
    retain_days,
    planning_memory_mib,
    reserve_percent,
    memory_mib,
    cpu_millicores,
    pids_limit,
  };
}

/** Run `body`, then put the platform limits and the user's row back as they were. */
async function restoring(
  admin: Page,
  headers: Record<string, string>,
  userId: number,
  body: () => Promise<void>,
) {
  const before = await quotaOf(admin.request);
  const own = before.users.find((row) => row.user_id === userId);
  try {
    await body();
  } finally {
    const after = await quotaOf(admin.request);
    const saved = platformValues(before.platform);
    if (
      JSON.stringify(saved) !== JSON.stringify(platformValues(after.platform))
    ) {
      await expect(
        await admin.request.put(`${API}/quota`, { headers, data: saved }),
      ).toBeOK();
    }
    const current = after.users.find((row) => row.user_id === userId);
    if (own && JSON.stringify(own) !== JSON.stringify(current)) {
      const { max_per_user, memory_mib, cpu_millicores, pids_limit } = own;
      await expect(
        await admin.request.put(`${API}/quota/users/${userId}`, {
          headers,
          data: { max_per_user, memory_mib, cpu_millicores, pids_limit },
        }),
      ).toBeOK();
    } else if (!own && current) {
      await expect(
        await admin.request.delete(`${API}/quota/users/${userId}`, { headers }),
      ).toBeOK();
    }
  }
}

const open = async (page: Page, tab?: "running" | "events") => {
  await page.goto("/manage/sandbox");
  await expect(page.getByTestId("sandbox-page")).toBeVisible();
  if (tab) await page.getByTestId(`sandbox-tab-${tab}`).click();
};

const limit = (page: Page, name: string) =>
  page.getByTestId(`sandbox-limit-${name}`);

test("an administrator reaches the page from the navigation and sees the three tabs", async ({
  page,
}) => {
  await login(page, "admin");
  await page.goto("/manage/models");

  await page
    .getByTestId("settings-navbar-desktop")
    .locator('a[href="/manage/sandbox"]')
    .click();

  await expect(page).toHaveURL(/\/manage\/sandbox$/);
  await expect(page.getByRole("tab")).toHaveCount(3);
  await expect(page.getByTestId("sandbox-tab-limits")).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(page.getByTestId("sandbox-add")).toHaveCount(0);
});

test("the tabs work from the keyboard and show one panel at a time", async ({
  page,
}) => {
  await login(page, "admin");
  await open(page);

  await page.getByTestId("sandbox-tab-limits").focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByTestId("sandbox-tab-running")).toBeFocused();
  await expect(page.getByTestId("sandbox-tab-running")).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(page.getByTestId("sandbox-limits")).toHaveCount(0);
  await page.keyboard.press("End");
  await expect(page.getByTestId("sandbox-events")).toBeVisible();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByTestId("sandbox-tab-limits")).toBeFocused();
  await expect(page.getByTestId("sandbox-limits")).toBeVisible();
  await expect(page.getByRole("tabpanel")).toHaveAttribute(
    "aria-labelledby",
    "sandbox-tab-limits",
  );
});

test("an ordinary account does not get the page, and the API refuses it too", async ({
  page,
}) => {
  const { csrfToken } = await login(page, "authuser");

  await page.goto("/manage/sandbox");
  await expect(page).toHaveURL(/\/conversations$/);
  await expect(page.getByTestId("sandbox-page")).toHaveCount(0);

  expect((await page.request.get(`${API}/quota`)).status()).toBe(403);
  expect(
    (
      await page.request.put(`${API}/quota`, {
        headers: { "X-CSRF-Token": csrfToken },
        data: {
          max_live: 1,
          max_per_user: 1,
          idle_minutes: 1,
          retain_days: 1,
        },
      })
    ).status(),
  ).toBe(403);
  expect((await page.request.get(`${API}/instances`)).status()).toBe(403);
  expect((await page.request.get(`${API}/events`)).status()).toBe(403);
});

test("a signed-out visitor is sent to sign in", async ({ page }) => {
  await page.goto("/manage/sandbox");

  await expect(page.getByTestId("login-form")).toBeVisible();
  expect((await page.request.get(`${API}/quota`)).status()).toBe(401);
});

test("saving the platform limits stores them, and a reload shows them", async ({
  page,
}) => {
  const { id, csrfToken } = await login(page, "admin");
  const headers = { "X-CSRF-Token": csrfToken };
  await restoring(page, headers, id, async () => {
    await open(page);
    await expect(limit(page, "max_live")).not.toHaveValue("");

    await limit(page, "idle_minutes").fill("37");
    await limit(page, "retain_days").fill("11");
    await limit(page, "memory_mib").fill("3072");
    await limit(page, "pids_limit").fill("256");
    await limit(page, "planning_memory_mib").fill("1024");
    await limit(page, "reserve_percent").fill("0");
    await page.getByTestId("sandbox-limits-save").click();
    await expect(page.getByTestId("sandbox-limits-saved")).toBeVisible();

    const stored = (await quotaOf(page.request)).platform;
    expect(stored).toMatchObject({
      idle_minutes: 37,
      retain_days: 11,
      memory_mib: 3072,
      pids_limit: 256,
      planning_memory_mib: 1024,
      reserve_percent: 0,
    });
    await page.reload();
    await expect(limit(page, "idle_minutes")).toHaveValue("37");
    await expect(limit(page, "memory_mib")).toHaveValue("3072");

    await limit(page, "memory_mib").fill("");
    await page.getByTestId("sandbox-limits-save").click();
    await expect(page.getByTestId("sandbox-limits-saved")).toBeVisible();
    expect((await quotaOf(page.request)).platform.memory_mib).toBeNull();
  });
});

test("a limit that is empty or not a whole number cannot be saved", async ({
  page,
}) => {
  await login(page, "admin");
  await open(page);
  const save = page.getByTestId("sandbox-limits-save");
  await expect(save).toBeEnabled();

  for (const name of [
    "max_live",
    "max_per_user",
    "idle_minutes",
    "retain_days",
  ]) {
    const field = limit(page, name);
    const kept = await field.inputValue();
    await field.fill("");
    await expect(save).toBeDisabled();
    await field.fill(kept);
    await expect(save).toBeEnabled();
  }
  for (const bad of ["1.5", "-2"]) {
    await limit(page, "idle_minutes").fill(bad);
    await expect(save).toBeDisabled();
  }
  // The box is a number field, so letters cannot even be typed into it.
  await limit(page, "idle_minutes").fill("30");
  await limit(page, "idle_minutes").press("a");
  await expect(limit(page, "idle_minutes")).toHaveValue("30");
  await limit(page, "memory_mib").fill("1.5");
  await expect(save).toBeDisabled();
});

test("a value the server refuses leaves the stored limits alone and says so", async ({
  page,
}) => {
  const { id, csrfToken } = await login(page, "admin");
  await restoring(page, { "X-CSRF-Token": csrfToken }, id, async () => {
    await open(page);
    const before = (await quotaOf(page.request)).platform;

    await limit(page, "memory_mib").fill("100");
    const response = page.waitForResponse(
      (result) =>
        new URL(result.url()).pathname === `${API}/quota` &&
        result.request().method() === "PUT",
    );
    await page.getByTestId("sandbox-limits-save").click();

    expect((await response).status()).toBe(422);
    await expect(page.getByTestId("sandbox-limits-saved")).toHaveCount(0);
    expect((await quotaOf(page.request)).platform).toEqual(before);
  });
});

test("a user's own limit of zero stops that user starting a sandbox until it is removed", async ({
  page,
  browser,
}) => {
  const admin = await login(page, "admin");
  const headers = { "X-CSRF-Token": admin.csrfToken };
  const other = await browser.newContext({ baseURL: process.env.WEB_BASE_URL });
  const user = await other.newPage();
  const { id: userId, csrfToken } = await login(user, "chatuser");
  const created: string[] = [];
  try {
    await restoring(page, headers, userId, async () => {
      await open(page);
      await page.getByTestId("sandbox-user-id").fill(String(userId));
      await page.getByTestId("sandbox-user-max_per_user").fill("0");
      await page.getByTestId("sandbox-user-save").click();
      const row = page.locator(
        `[data-testid="sandbox-user-limit"][data-user-id="${userId}"]`,
      );
      await expect(row).toContainText("max_per_user=0");

      const refused = await user.request.post("/api/conversations", {
        headers: { "X-CSRF-Token": csrfToken },
        data: { conversation_id: randomUUID() },
        timeout: 60_000,
      });
      expect(refused.status()).toBe(429);

      await row.getByTestId("sandbox-user-remove").click();
      await expect(row).toHaveCount(0);

      const id = randomUUID();
      const allowed = await user.request.post("/api/conversations", {
        headers: { "X-CSRF-Token": csrfToken },
        data: { conversation_id: id },
        timeout: 120_000,
      });
      await expect(allowed).toBeOK();
      created.push(id);
    });
  } finally {
    for (const id of created)
      await user.request.delete(`/api/conversations/${id}`, {
        headers: { "X-CSRF-Token": csrfToken },
      });
    await other.close();
  }
});

test("one user's limits are listed, loaded into the form to change, and removed", async ({
  page,
}) => {
  const admin = await login(page, "admin");
  const headers = { "X-CSRF-Token": admin.csrfToken };
  const other = await page.context().browser()!.newContext({
    baseURL: process.env.WEB_BASE_URL,
  });
  const user = await other.newPage();
  const { id: userId } = await login(user, "outsider");
  await restoring(page, headers, userId, async () => {
    await open(page);
    await page.getByTestId("sandbox-user-id").fill(String(userId));
    await page.getByTestId("sandbox-user-memory_mib").fill("2048");
    await page.getByTestId("sandbox-user-save").click();
    const row = page.locator(
      `[data-testid="sandbox-user-limit"][data-user-id="${userId}"]`,
    );
    await expect(row).toContainText("memory_mib=2048");

    await row.getByTestId("sandbox-user-edit").click();
    await expect(page.getByTestId("sandbox-user-id")).toHaveValue(
      String(userId),
    );
    await expect(page.getByTestId("sandbox-user-memory_mib")).toHaveValue(
      "2048",
    );
    await page.getByTestId("sandbox-user-memory_mib").fill("1536");
    await page.getByTestId("sandbox-user-save").click();
    await expect(row).toContainText("memory_mib=1536");

    await row.getByTestId("sandbox-user-remove").click();
    await expect(row).toHaveCount(0);
  });
  await other.close();
});

test("a user id that is not a positive whole number cannot be saved, and an unknown user is refused", async ({
  page,
}) => {
  await login(page, "admin");
  await open(page);
  const save = page.getByTestId("sandbox-user-save");

  for (const bad of ["", "0", "-4", "1.5"]) {
    await page.getByTestId("sandbox-user-id").fill(bad);
    await expect(save).toBeDisabled();
  }
  await page.getByTestId("sandbox-user-id").fill("2000000000");
  await expect(save).toBeEnabled();
  const response = page.waitForResponse(
    (result) =>
      new URL(result.url()).pathname === `${API}/quota/users/2000000000` &&
      result.request().method() === "PUT",
  );
  await save.click();
  expect((await response).status()).toBe(404);
  await expect(
    page.locator(
      '[data-testid="sandbox-user-limit"][data-user-id="2000000000"]',
    ),
  ).toHaveCount(0);
  const stored = await quotaOf(page.request);
  expect(stored.users.map((row) => row.user_id)).not.toContain(2000000000);
});

test("a running sandbox is listed with its owner, and stopping it asks first and then really stops it", async ({
  page,
  browser,
}) => {
  const admin = await login(page, "admin");
  const other = await browser.newContext({ baseURL: process.env.WEB_BASE_URL });
  const user = await other.newPage();
  const { csrfToken } = await login(user, "chatuser");
  const id = randomUUID();
  const userHeaders = { "X-CSRF-Token": csrfToken };
  try {
    await expect(
      await user.request.post("/api/conversations", {
        headers: userHeaders,
        data: { conversation_id: id },
        timeout: 120_000,
      }),
    ).toBeOK();
    await open(page, "running");
    const row = page.locator(
      `[data-testid="sandbox-instance"][data-conversation-id="${id}"]`,
    );
    await expect(row).toBeVisible();
    await expect(row).toContainText("chatuser");
    await expect(row).toHaveAttribute("data-state", "running");
    await expect(page.getByTestId("sandbox-capacity")).toBeVisible();
    await expect(row.getByTestId("sandbox-instance-resources")).not.toHaveText(
      "—",
    );
    await expect(row.getByTestId("sandbox-instance-stop")).toBeInViewport();
    await capturePlatformEvidence(page, "sandbox-capacity", {
      conversationId: id,
    });

    await row.getByTestId("sandbox-instance-stop").click();
    await page.getByTestId("cancel-button").click();
    await expect(row).toBeVisible();
    expect(
      (
        await user.request.get(`/api/conversations/${id}/events/count`)
      ).status(),
    ).toBe(200);

    await row.getByTestId("sandbox-instance-stop").click();
    await page.getByTestId("confirm-button").click();
    await expect(row).toHaveCount(0, { timeout: 30_000 });
    await expect
      .poll(async () =>
        (
          await user.request.get(`/api/conversations/${id}/events/count`)
        ).status(),
      )
      .toBe(503);

    await page.getByTestId("sandbox-tab-events").click();
    const stopped = page.locator(
      `[data-testid="sandbox-event"][data-kind="stopped_by_admin"]`,
      { hasText: id },
    );
    await expect(stopped.first()).toBeVisible();
    await expect(stopped.first()).toContainText(`#${admin.id}`);
    // The conversation is still its owner's and opens again.
    expect(
      (await user.request.get(`/api/conversations/${id}/history`)).status(),
    ).toBe(200);
  } finally {
    await user.request.delete(`/api/conversations/${id}`, {
      headers: userHeaders,
    });
    await other.close();
  }
});

test("the log shows who changed the limits, filters by kind, and pages back through older entries", async ({
  page,
}) => {
  const { id, csrfToken } = await login(page, "admin");
  const headers = { "X-CSRF-Token": csrfToken };
  await restoring(page, headers, id, async () => {
    const base = (await quotaOf(page.request)).platform;
    for (let step = 0; step < 53; step++)
      await expect(
        await page.request.put(`${API}/quota`, {
          headers,
          data: { ...platformValues(base), idle_minutes: 100 + step },
        }),
      ).toBeOK();

    await open(page, "events");
    const entries = page.getByTestId("sandbox-event");
    await expect(entries).toHaveCount(50);
    await expect(entries.first()).toContainText(`#${id}`);
    await expect(entries.first()).toContainText("152");

    await page.getByTestId("sandbox-events-more").click();
    await expect(entries.nth(50)).toBeVisible();
    expect(await entries.count()).toBeGreaterThan(50);

    const filtered = page.waitForResponse((response) => {
      const url = new URL(response.url());
      return (
        url.pathname === `${API}/events` &&
        url.searchParams.get("kind") === "quota_changed"
      );
    });
    await page.getByTestId("sandbox-events-kind").selectOption("quota_changed");
    expect((await filtered).ok()).toBe(true);
    await expect(entries).toHaveCount(50);
    expect(
      await entries.evaluateAll((nodes) =>
        nodes.map((node) => node.getAttribute("data-kind")),
      ),
    ).toEqual(Array(50).fill("quota_changed"));
  });
});

test("saving the limits adds an entry to the log with the before and after", async ({
  page,
}) => {
  const { id, csrfToken } = await login(page, "admin");
  await restoring(page, { "X-CSRF-Token": csrfToken }, id, async () => {
    await open(page);
    const before = await limit(page, "idle_minutes").inputValue();
    await limit(page, "idle_minutes").fill("77");
    await page.getByTestId("sandbox-limits-save").click();
    await expect(page.getByTestId("sandbox-limits-saved")).toBeVisible();

    await page.getByTestId("sandbox-tab-events").click();
    const newest = page.getByTestId("sandbox-event").first();
    await expect(newest).toHaveAttribute("data-kind", "quota_changed");
    await expect(newest).toContainText(`"idle_minutes":${before}`);
    await expect(newest).toContainText(`"idle_minutes":77`);
  });
});

test("the page fits a phone: no sideways scrolling of the page and every tab can be used", async ({
  page,
}) => {
  await login(page, "admin");
  await page.setViewportSize({ width: 390, height: 800 });
  await open(page);

  for (const tab of ["running", "events", "limits"] as const) {
    await page.getByTestId(`sandbox-tab-${tab}`).click();
    await expect(page.getByTestId(`sandbox-tab-${tab}`)).toHaveAttribute(
      "aria-selected",
      "true",
    );
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow).toBeLessThanOrEqual(0);
  }
  const save = page.getByTestId("sandbox-limits-save");
  await save.scrollIntoViewIfNeeded();
  await expect(save).toBeInViewport();
});
