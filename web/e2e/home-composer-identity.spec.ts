import { randomUUID } from "node:crypto";
import { expect, login, test } from "./fixtures";

for (const transition of ["sign out", "expired session"] as const) {
  test(`home draft and exact skill pin survive reload and clear on ${transition}`, async ({
    page,
  }) => {
    const { csrfToken } = await login(page, "workbench");
    const headers = { "X-CSRF-Token": csrfToken };
    const name = `draft-${randomUUID().slice(0, 8)}`;
    const text = `Private brief ${name}`;
    const created = await page.request.post("/api/skills", {
      headers,
      data: { name, scope: "user", content: `# ${name}\nRead the brief.` },
    });
    await expect(created).toBeOK();
    const { id } = await created.json();
    try {
      const published = await page.request.post(`/api/skills/${id}/publish`, {
        headers,
      });
      await expect(published).toBeOK();
      const version = (await published.json()).id;
      await page.goto("/skills");
      await page.getByTestId(`skill-card-try-${id}`).click();
      const input = page.getByTestId("chat-input");
      await input.fill(text);
      await expect(
        await page.request.post(`/api/skills/${id}/versions`, { headers }),
      ).toBeOK();
      await expect(
        await page.request.put(`/api/skills/${id}/draft`, {
          headers,
          data: { content: `# ${name}\nUpdated instructions.` },
        }),
      ).toBeOK();
      await expect(
        await page.request.post(`/api/skills/${id}/publish`, { headers }),
      ).toBeOK();
      await page.reload();
      await expect(input).toHaveText(text);
      await expect(page.getByTestId(`composer-skill-${id}`)).toBeVisible();
      const filename = `${name}.txt`;
      await page
        .getByTestId("upload-image-input")
        .setInputFiles({
          name: filename,
          mimeType: "text/plain",
          buffer: Buffer.from(text),
        });
      await expect(page.getByText(filename, { exact: true })).toBeVisible();
      await page.route("**/api/conversations", (route) =>
        route.request().method() === "POST"
          ? route.fulfill({
              status: 503,
              json: { detail: "Simulated create outage" },
            })
          : route.continue(),
      );
      const [send] = await Promise.all([
        page.waitForRequest(
          (req) =>
            req.method() === "POST" &&
            new URL(req.url()).pathname === "/api/conversations",
        ),
        page.getByTestId("submit-button").click(),
      ]);
      expect(send.postDataJSON().skill_selections).toEqual([
        { resource_id: id, version_id: version },
      ]);
      await page
        .getByTestId("conversation-startup-progress")
        .getByRole("button")
        .click();
      await expect(input).toHaveText(text);
      await expect(page.getByText(filename, { exact: true })).toBeVisible();
      await expect(page.getByTestId(`composer-skill-${id}`)).toBeVisible();
    } finally {
      await expect(
        await page.request.delete(`/api/skills/${id}`, { headers }),
      ).toBeOK();
    }
    if (transition === "sign out") {
      await page.getByTestId("account-menu").click();
      await page.getByTestId("sidebar-sign-out").click();
    } else {
      // Invalidate the session outside the UI and force a fresh protected API request.
      await expect(
        await page.request.post("/api/v1/auth/logout", { headers }),
      ).toBeOK();
      await page.getByTestId("account-menu").click();
      await page.getByTestId("settings-link").click();
    }
    await expect(page.getByTestId("login-form")).toBeVisible({
      timeout: 30_000,
    });
    await login(page, "outsider", { currentForm: true });
    // Stay in the same JS document, so a full reload cannot hide leaked in-memory state.
    await page.getByTestId("sidebar-conversations-link").click();
    await expect(page.getByTestId("chat-input")).toBeEmpty();
    await expect(page.getByTestId(`composer-skill-${id}`)).toHaveCount(0);
    await expect(page.getByText(`${name}.txt`, { exact: true })).toHaveCount(0);
    expect(
      await page.evaluate(() => JSON.stringify(sessionStorage)),
    ).not.toContain(text);
  });
}
