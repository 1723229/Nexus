import { randomUUID } from "node:crypto";
import { expect, login, test } from "./fixtures";

test("reopening an idle conversation says its sandbox is returning, then shows the chat", async ({
  page,
}) => {
  const { csrfToken } = await login(page, "authuser");
  const headers = { "X-CSRF-Token": csrfToken };
  const id = randomUUID();
  const api = `/api/conversations/${id}`;
  let created = false;
  try {
    const made = await page.request.post("/api/conversations", {
      headers,
      data: { conversation_id: id, tags: { acpserver: "claude-code" } },
      timeout: 120_000,
    });
    await expect(made).toBeOK();
    created = true;

    // The sandbox goes away the way an idle reclaim takes it; the history stays.
    await expect(
      await page.request.post(`${api}/runtime/stop`, { headers }),
    ).toBeOK();
    await expect
      .poll(async () =>
        (await page.request.get(`${api}/events/count`)).status(),
      )
      .toBe(503);

    // Slow the restore a little so the waiting state can be seen, then let it through.
    await page.route(`**${api}/runtime/ensure`, async (route) => {
      await new Promise((resolve) => setTimeout(resolve, 2_000));
      await route.continue();
    });

    await page.goto(`/conversations/${id}`);
    const opening = page.getByTestId("conversation-opening");
    await expect(opening).toBeVisible();
    await expect(opening).toHaveAttribute("aria-busy", "true");
    await expect(opening.locator("p")).not.toBeEmpty();

    await expect(page.getByTestId("chat-input")).toBeVisible({
      timeout: 120_000,
    });
    await expect(opening).toBeHidden();
    await expect
      .poll(async () =>
        (await page.request.get(`${api}/events/count`)).status(),
      )
      .toBe(200);
  } finally {
    if (created)
      await expect(await page.request.delete(api, { headers })).toBeOK();
  }
});
