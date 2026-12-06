import { randomUUID } from "node:crypto";
import { expect, login, test } from "./fixtures";

test("the global missing-page link returns to the default homepage", async ({
  page,
}) => {
  await login(page, "user");
  await page.goto("/settings/unknown-" + randomUUID());
  await expect(page.getByTestId("not-found-screen")).toBeVisible();
  await page.getByTestId("not-found-home-link").click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByTestId("new-chat")).toBeVisible();
  await expect(page.getByTestId("not-found-screen")).toHaveCount(0);
});

test("on mobile the workspace has its own route and returns to the same conversation", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const { csrfToken } = await login(page, "chatuser");
  const headers = { "X-CSRF-Token": csrfToken };
  const id = randomUUID(),
    api = "/api/conversations/" + id;
  await expect(
    await page.request.post("/api/conversations", {
      headers,
      data: { conversation_id: id },
      timeout: 120000,
    }),
  ).toBeOK();
  try {
    const body = "Mobile history " + id;
    await expect(
      await page.request.post(api + "/events", {
        headers,
        data: {
          role: "user",
          run: false,
          content: [{ type: "text", text: body }],
        },
      }),
    ).toBeOK();
    await page.goto("/conversations/" + id);
    await expect(
      page.getByTestId("user-message").filter({ hasText: body }),
    ).toBeVisible({ timeout: 45_000 });
    await page.getByTestId("right-panel-toggle").click();
    await expect(page).toHaveURL(new RegExp(id + "/panel$"));
    await expect(
      page.getByTestId("conversation-mobile-panel-top"),
    ).toBeVisible();
    await page.getByTestId("conversation-tab-terminal").click();
    await expect(page.getByTestId("conversation-tab-terminal")).toHaveAttribute(
      "aria-selected",
      "true",
    );
    await expect(page.getByRole("tabpanel")).toBeVisible();
    await page.getByTestId("conversation-mobile-panel-back").click();
    await expect(page).toHaveURL(new RegExp("/conversations/" + id + "$"));
    await expect(
      page.getByTestId("user-message").filter({ hasText: body }),
    ).toBeVisible({ timeout: 45_000 });
    await expect(page.getByTestId("chat-input")).toBeEditable();
  } finally {
    await expect(await page.request.delete(api, { headers })).toBeOK();
  }
});

test("a maintainer's edits persist and changing project visibility takes effect for a nonmember", async ({
  page,
  browser,
  baseURL,
}) => {
  const { csrfToken } = await login(page, "chatuser");
  const strangerContext = await browser.newContext({ baseURL });
  const stranger = await strangerContext.newPage();
  const headers = { "X-CSRF-Token": csrfToken },
    name = "Visibility " + randomUUID().slice(0, 8),
    renamed = name + " listed";
  let id: number | undefined;
  try {
    await login(stranger, "user");
    const created = await page.request.post("/api/v1/projects", {
      headers,
      data: { name, visibility: "private" },
    });
    expect(created.status()).toBe(201);
    id = (await created.json()).id;
    const view = "/projects/" + id,
      api = "/api/v1" + view;
    await stranger.goto(view);
    await expect(stranger.getByTestId("project-missing")).toBeVisible();
    await page.goto(view);
    await page.getByTestId("project-edit").click();
    await page.getByTestId("project-name").fill("Discard this edit");
    await page.getByTestId("project-cancel").click();
    await expect(page.getByTestId("project-title")).toHaveText(name);
    for (const scope of ["listed", "private"]) {
      await test.step(
        "save " + scope + " visibility and check both sessions",
        async () => {
          await page.getByTestId("project-edit").click();
          await page.getByTestId("project-name").fill(renamed);
          await page
            .getByTestId("project-description")
            .fill("Description " + scope);
          await page.getByTestId("project-visibility").click();
          await page.locator(`[role="option"][data-key="${scope}"]`).click();
          const [saved] = await Promise.all([
            page.waitForResponse(
              (r) =>
                new URL(r.url()).pathname === api &&
                r.request().method() === "PATCH",
            ),
            page.getByTestId("project-save").click(),
          ]);
          expect(saved.status()).toBe(200);
          await page.reload();
          await expect(page.getByTestId("project-title")).toHaveText(renamed);
          await expect(
            page.getByText("Description " + scope, { exact: true }),
          ).toBeVisible();
          await stranger.reload();
          if (scope === "listed") {
            await expect(stranger.getByTestId("project-title")).toHaveText(
              renamed,
            );
            await expect(stranger.getByTestId("project-edit")).toHaveCount(0);
          } else {
            await expect(stranger.getByTestId("project-missing")).toBeVisible();
            expect((await stranger.request.get(api)).status()).toBe(404);
          }
        },
      );
    }
  } finally {
    await strangerContext.close();
    if (id)
      await expect(
        await page.request.delete("/api/v1/projects/" + id, { headers }),
      ).toBeOK();
  }
});
