import { randomUUID } from "node:crypto";
import { test, expect, login } from "./fixtures";

test("project membership: requests, decisions, role changes, removal and last maintainer", async ({
  page,
  browser,
  baseURL,
}) => {
  const maintainer = await login(page, "chatuser");
  const guestContext = await browser.newContext({ baseURL });
  const guest = await guestContext.newPage();
  let api: string | undefined;
  let removed = false;
  try {
    const member = await login(guest, "user");
    const identity = await guest.request.get("/api/v1/auth/check-auth");
    const { user } = await identity.json();
    const name = `QA membership ${randomUUID()}`;
    await page.goto("/projects");
    await page.getByTestId("project-new").click();
    await page.getByTestId("project-name").fill(name);
    await page.getByTestId("project-visibility").click();
    await page.locator('[role="option"][data-key="listed"]').click();
    const [created] = await Promise.all([
      page.waitForResponse(
        (r) =>
          new URL(r.url()).pathname === "/api/v1/projects" &&
          r.request().method() === "POST",
      ),
      page.getByTestId("project-save").click(),
    ]);
    expect(created.status()).toBe(201);
    const project = (await created.json()).id;
    api = `/api/v1/projects/${project}`;
    const members = async () => {
      const response = await page.request.get(`${api}/members`);
      await expect(response).toBeOK();
      return (await response.json()) as { user_id: number; role: string }[];
    };
    const apply = async (message: string) => {
      await guest.goto("/projects");
      await guest.getByTestId(`project-ask-${project}`).click();
      await guest.getByTestId("ask-message").fill(message);
      const [request] = await Promise.all([
        guest.waitForResponse(
          (r) =>
            new URL(r.url()).pathname === `${api}/join-requests` &&
            r.request().method() === "POST",
        ),
        guest.getByTestId("ask-send").click(),
      ]);
      expect(request.status()).toBe(201);
      return (await request.json()).id as number;
    };
    await test.step("cancel an unsent request, then withdraw a submitted request through the API", async () => {
      await guest.goto("/projects");
      await guest.getByTestId(`project-ask-${project}`).click();
      await guest.getByTestId("ask-cancel").click();
      await expect(guest.getByTestId("ask-to-join")).toHaveCount(0);
      const rid = await apply("Withdraw this request");
      await page.reload();
      await expect(page.getByTestId(`request-${rid}`)).toBeVisible();
      const result = await guest.request.delete(`${api}/join-requests/${rid}`, {
        headers: { "X-CSRF-Token": member.csrfToken },
      });
      expect(result.status()).toBe(204);
      await page.reload();
      await expect(page.getByTestId("requests-section")).toBeVisible();
      await expect(page.getByTestId(`request-${rid}`)).toHaveCount(0);
    });
    for (const decision of ["rejected", "approved"]) {
      await test.step(`maintainer marks a fresh request ${decision}`, async () => {
        const rid = await apply(decision);
        await page.reload();
        const [response] = await Promise.all([
          page.waitForResponse(
            (r) =>
              new URL(r.url()).pathname ===
              `${api}/join-requests/${rid}/decision`,
          ),
          page.getByTestId(`request-${decision}-${rid}`).click(),
        ]);
        expect(response.status()).toBe(200);
        const role = (await members()).find(
          (m) => m.user_id === member.id,
        )?.role;
        expect(role).toBe(decision === "approved" ? "member" : undefined);
      });
    }
    await test.step("change roles and reread the guest's available actions", async () => {
      for (const role of ["viewer", "maintainer", "member"]) {
        await page.getByTestId(`member-role-${member.id}`).selectOption(role);
        await expect
          .poll(
            async () =>
              (await members()).find((m) => m.user_id === member.id)?.role,
          )
          .toBe(role);
        await guest.goto(`/projects/${project}`);
        await expect(guest.getByTestId("project-title")).toHaveText(name);
        await expect(guest.getByTestId("project-new-chat")).toHaveCount(
          role === "viewer" ? 0 : 1,
        );
        await expect(guest.getByTestId("project-edit")).toHaveCount(
          role === "maintainer" ? 1 : 0,
        );
      }
    });
    await test.step("cancel and confirm removal, then add a viewer by username", async () => {
      const remove = page.getByTestId(`member-remove-${member.id}`);
      await remove.click();
      await page.getByTestId("cancel-button").click();
      expect((await members()).some((m) => m.user_id === member.id)).toBe(true);
      await remove.click();
      await page.getByTestId("confirm-button").click();
      await expect
        .poll(async () =>
          (await members()).some((m) => m.user_id === member.id),
        )
        .toBe(false);
      await page.getByTestId("member-username").fill(user.username);
      await page.getByTestId("member-new-role").selectOption("viewer");
      await page.getByTestId("member-add").click();
      await expect(page.getByTestId(`member-role-${member.id}`)).toHaveValue(
        "viewer",
      );
    });
    await test.step("the last maintainer cannot be demoted or removed", async () => {
      const path = `${api}/members/${maintainer.id}`;
      const [demotion] = await Promise.all([
        page.waitForResponse(
          (r) =>
            new URL(r.url()).pathname === path &&
            r.request().method() === "PATCH",
        ),
        page.getByTestId(`member-role-${maintainer.id}`).selectOption("viewer"),
      ]);
      expect(demotion.status()).toBe(409);
      await page.getByTestId(`member-remove-${maintainer.id}`).click();
      const [deletion] = await Promise.all([
        page.waitForResponse(
          (r) =>
            new URL(r.url()).pathname === path &&
            r.request().method() === "DELETE",
        ),
        page.getByTestId("confirm-button").click(),
      ]);
      expect(deletion.status()).toBe(409);
      expect(
        (await members()).find((m) => m.user_id === maintainer.id)?.role,
      ).toBe("maintainer");
    });
    await page.getByTestId("project-delete").click();
    await page.getByTestId("cancel-button").click();
    await page.getByTestId("project-delete").click();
    const [deleted] = await Promise.all([
      page.waitForResponse(
        (r) =>
          new URL(r.url()).pathname === api &&
          r.request().method() === "DELETE",
      ),
      page.getByTestId("confirm-button").click(),
    ]);
    expect(deleted.status()).toBe(204);
    removed = true;
    expect((await guest.request.get(api)).status()).toBe(404);
  } finally {
    await guestContext.close();
    if (api && !removed)
      await expect(
        await page.request.delete(api, {
          headers: { "X-CSRF-Token": maintainer.csrfToken },
        }),
      ).toBeOK();
  }
});
