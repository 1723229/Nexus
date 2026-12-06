import { randomUUID } from "node:crypto";
import { capturePlatformEvidence, expect, login, test } from "../e2e/fixtures";

test("the platform persists the startup title, accepts the engine title and keeps a manual rename", async ({
  page,
}) => {
  const { csrfToken } = await login(page, "workbench");
  const headers = { "X-CSRF-Token": csrfToken };
  const id = randomUUID();
  const api = `/api/conversations/${id}`;
  const initial = "准备核对交付计划";
  const message = "仓储组需要在周四交付盘点清单，请回复收到。";
  const created = await page.request.post("/api/conversations", {
    headers,
    data: { conversation_id: id, fallback_title: initial },
    timeout: 120_000,
  });
  expect(created.status()).toBe(201);
  try {
    expect(await created.json()).toMatchObject({
      title: initial,
      fallback_title: initial,
    });
    await expect(
      await page.request.post(`${api}/events`, {
        headers,
        data: {
          role: "user",
          content: [{ type: "text", text: message }],
          run: true,
        },
      }),
    ).toBeOK();
    const engineTitle = async () => {
      const response = await page.request.get(api);
      return response.ok() ? (await response.json()).title : null;
    };
    await expect
      .poll(engineTitle, { timeout: 60_000 })
      .toMatch(/仓储组|盘点清单/);
    const generated = await engineTitle();
    const batchTitle = async () => {
      const response = await page.request.post("/api/conversations/batch", {
        headers,
        data: { ids: [id] },
      });
      await expect(response).toBeOK();
      const [conversation] = await response.json();
      return [conversation.title, conversation.fallback_title];
    };
    // The deployment scheduler runs the status copy once a minute.
    await expect
      .poll(batchTitle, { timeout: 100_000 })
      .toEqual([generated, null]);
    await page.goto(`/conversations/${id}`);
    await expect(page.getByTestId("conversation-name-title")).toHaveText(
      generated,
    );
    await expect(page.getByTestId("user-message")).toContainText(message);
    await capturePlatformEvidence(page, "chat-engine-title-synced", {
      conversationId: id,
    });
    const manual = "仓储组交付核对";
    await expect(
      await page.request.patch(api, { headers, data: { title: manual } }),
    ).toBeOK();
    await expect(
      await page.request.patch(api, {
        headers,
        data: { fallback_title: "旧提问" },
      }),
    ).toBeOK();
    expect(await batchTitle()).toEqual([manual, null]);
    await page.reload();
    await expect(page.getByTestId("conversation-name-title")).toHaveText(
      manual,
    );
    await expect(page.getByTestId("user-message")).toContainText(message);
    await capturePlatformEvidence(page, "chat-manual-title-wins", {
      conversationId: id,
    });
  } finally {
    await expect(await page.request.delete(api, { headers })).toBeOK();
  }
});
