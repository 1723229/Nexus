import { randomUUID } from "node:crypto";
import { capturePlatformEvidence, test, expect, login } from "./fixtures";

test("owner manages project membership through the searchable two-pane editor", async ({
  page,
  browser,
  baseURL,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const owner = await login(page, "chatuser");
  const guestContext = await browser.newContext({ baseURL });
  const secondContext = await browser.newContext({ baseURL });
  const guest = await guestContext.newPage();
  const secondGuest = await secondContext.newPage();
  let api: string | undefined;
  let removed = false;
  try {
    const guestIdentity = await login(guest, "user");
    const secondIdentity = await login(secondGuest, "voice");
    expect(new Set([owner.id, guestIdentity.id, secondIdentity.id]).size).toBe(
      3,
    );
    const candidates = await Promise.all(
      [guest, secondGuest].map(async (account) => {
        const identity = await account.request.get("/api/v1/auth/check-auth");
        await expect(identity).toBeOK();
        return (await identity.json()).user as { id: number; username: string };
      }),
    );
    const name = `QA membership ${randomUUID().slice(0, 8)}`;
    await page.goto("/projects");
    await page.getByTestId("project-new").click();
    await page.getByTestId("project-name").fill(name);
    await page
      .getByTestId("project-description")
      .fill("Automation acceptance and handover");
    await expect(page.getByTestId("project-visibility")).toHaveCount(0);
    await capturePlatformEvidence(page, "01-project-create", { project: name });
    const [created] = await Promise.all([
      page.waitForResponse(
        (response) =>
          new URL(response.url()).pathname === "/api/v1/projects" &&
          response.request().method() === "POST",
      ),
      page.getByTestId("project-save").click(),
    ]);
    expect(created.status()).toBe(201);
    const project = (await created.json()) as {
      id: number;
      created_by: number;
    };
    expect(project.created_by).toBe(owner.id);
    api = `/api/v1/projects/${project.id}`;
    const pagePath = `/projects/${project.id}`;
    const members = async () => {
      const response = await page.request.get(`${api}/members`);
      await expect(response).toBeOK();
      return (await response.json()) as { user_id: number; role: string }[];
    };
    const picker = page.getByTestId("project-members-editor");
    const openPicker = async () => {
      await page.getByTestId("project-manage-members").click();
      await expect(picker).toBeVisible();
    };
    const save = async () => {
      const [response] = await Promise.all([
        page.waitForResponse(
          (result) =>
            new URL(result.url()).pathname === `${api}/members` &&
            result.request().method() === "PUT",
        ),
        page.getByTestId("project-member-save").click(),
      ]);
      expect(response.status()).toBe(200);
      await expect(picker).toHaveCount(0);
    };
    await expect(page.getByTestId("project-title")).toHaveText(name);
    await expect(page.getByTestId(`member-${owner.id}`)).toBeVisible();
    expect((await members()).map(({ user_id }) => user_id)).toEqual([owner.id]);
    await capturePlatformEvidence(page, "02-project-owner-default", {
      projectId: project.id,
    });
    await guest.goto(pagePath);
    await expect(guest.getByTestId("project-missing")).toBeVisible();
    expect((await guest.request.get(`${api}/candidates`)).status()).toBe(404);

    await openPicker();
    await expect(
      page.getByTestId(`project-selected-${owner.id}`),
    ).toBeVisible();
    await expect(
      page.getByTestId(`project-selected-check-${owner.id}`),
    ).toHaveCount(0);
    await expect(page.getByTestId("project-member-save")).toBeDisabled();
    await expect(
      page.getByTestId(`project-candidate-${guestIdentity.id}`),
    ).toBeVisible();
    await capturePlatformEvidence(page, "03-project-members-initial", {
      projectId: project.id,
    });
    for (const candidate of candidates) {
      await page
        .getByTestId("project-candidate-search")
        .fill(candidate.username);
      await page.getByTestId(`project-candidate-${candidate.id}`).check();
    }
    await page.getByTestId("project-member-add-selected").click();
    for (const candidate of candidates)
      await expect(
        page.getByTestId(`project-selected-${candidate.id}`),
      ).toBeVisible();
    expect((await members()).map(({ user_id }) => user_id)).toEqual([owner.id]);
    await page.getByTestId("project-candidate-search").clear();
    await expect(
      picker.getByTestId(/^project-candidate-\d+$/).first(),
    ).toBeVisible();
    await capturePlatformEvidence(page, "04-project-members-staged", {
      projectId: project.id,
      memberCount: 3,
    });
    await save();
    expect((await members()).map(({ user_id }) => user_id).sort()).toEqual(
      [owner.id, guestIdentity.id, secondIdentity.id].sort(),
    );
    await expect(page.getByTestId(`member-${guestIdentity.id}`)).toBeVisible();
    await capturePlatformEvidence(page, "05-project-members-saved", {
      projectId: project.id,
      memberCount: 3,
    });

    for (const account of [guest, secondGuest]) {
      await account.goto(pagePath);
      await expect(account.getByTestId("project-title")).toHaveText(name);
      await expect(account.getByTestId("project-manage-members")).toHaveCount(
        0,
      );
      expect((await account.request.get(`${api}/candidates`)).status()).toBe(
        403,
      );
    }
    await capturePlatformEvidence(guest, "06-project-member-readonly", {
      projectId: project.id,
    });

    await page.setViewportSize({ width: 390, height: 844 });
    await page.evaluate(() =>
      localStorage.setItem("nexus-color-theme", "nexus-neo"),
    );
    await page.reload();
    await expect(
      page.locator(
        '[data-agent-server-ui][data-color-theme="nexus-neo"] > [data-theme="dark"]',
      ),
    ).toBeVisible();
    await openPicker();
    const rect = await picker.boundingBox();
    expect(rect).not.toBeNull();
    expect(rect!.width).toBeLessThan(390);
    expect(rect!.x).toBeGreaterThanOrEqual(0);
    expect(
      await picker.evaluate(
        (element) => element.scrollWidth - element.clientWidth,
      ),
    ).toBeLessThanOrEqual(1);
    await capturePlatformEvidence(page, "07-project-members-mobile-dark", {
      projectId: project.id,
    });
    await page
      .getByTestId("project-member-search")
      .fill(candidates[0].username);
    await page
      .getByTestId(`project-selected-check-${guestIdentity.id}`)
      .check();
    await page.getByTestId("project-member-remove-selected").click();
    await page.getByTestId("project-member-cancel").click();
    expect(
      (await members()).some(({ user_id }) => user_id === guestIdentity.id),
    ).toBe(true);
    await openPicker();
    await page
      .getByTestId(`project-selected-check-${guestIdentity.id}`)
      .check();
    await page.getByTestId("project-member-remove-selected").click();
    await save();
    expect(
      (await members()).some(({ user_id }) => user_id === guestIdentity.id),
    ).toBe(false);
    await guest.reload();
    await expect(guest.getByTestId("project-missing")).toBeVisible();

    await page.getByTestId("project-delete").click();
    await page.getByTestId("cancel-button").click();
    await page.getByTestId("project-delete").click();
    const [deleted] = await Promise.all([
      page.waitForResponse(
        (result) =>
          new URL(result.url()).pathname === api &&
          result.request().method() === "DELETE",
      ),
      page.getByTestId("confirm-button").click(),
    ]);
    expect(deleted.status()).toBe(204);
    removed = true;
    await expect(page.getByTestId("projects-page")).toBeVisible();
    expect((await secondGuest.request.get(api)).status()).toBe(404);
  } finally {
    await guestContext.close();
    await secondContext.close();
    if (api && !removed)
      await expect(
        await page.request.delete(api, {
          headers: { "X-CSRF-Token": owner.csrfToken },
        }),
      ).toBeOK();
  }
});
