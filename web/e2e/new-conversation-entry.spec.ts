import { randomUUID } from "node:crypto";
import { capturePlatformEvidence, expect, login, test } from "./fixtures";

test("new chat returns to the newest unused conversation without creating another", async ({
  page,
}) => {
  const { csrfToken } = await login(page, "chatuser");
  const headers = { "X-CSRF-Token": csrfToken };
  const used = randomUUID();
  const empty = randomUUID();
  const created: string[] = [];
  try {
    for (const id of [used, empty]) {
      const response = await page.request.post("/api/conversations", {
        headers,
        data: { conversation_id: id },
        timeout: 120_000,
      });
      await expect(response).toBeOK();
      created.push(id);
    }
    await expect(
      await page.request.post(`/api/conversations/${used}/events`, {
        headers,
        data: {
          role: "user",
          content: [{ type: "text", text: "This untitled chat has history." }],
          run: false,
        },
      }),
    ).toBeOK();
    await expect(
      await page.request.post(`/api/conversations/${empty}/runtime/stop`, {
        headers,
      }),
    ).toBeOK();

    const starts: string[] = [];
    page.on("request", (request) => {
      const path = new URL(request.url()).pathname;
      if (
        request.method() === "POST" &&
        (path === "/api/conversations" || path.endsWith("/runtime/ensure"))
      )
        starts.push(path);
    });
    await page.goto(`/conversations/${used}`);
    await page.getByTestId("sidebar-conversations-link").click();
    await expect(page).toHaveURL(new RegExp(`/conversations/${empty}$`));
    await expect(page.getByTestId("chat-input")).toBeEditable();
    await page.getByTestId("chat-input").fill("Continue this draft");
    await page.goto(`/conversations/${used}`);
    await page.getByTestId("sidebar-conversations-link").click();
    await expect(page).toHaveURL(new RegExp(`/conversations/${empty}$`));
    await expect(page.getByTestId("chat-input")).toHaveText(
      "Continue this draft",
    );
    expect(starts).toEqual([]);
    await capturePlatformEvidence(page, "reused-empty-chat", {
      conversationId: empty,
    });
  } finally {
    for (const id of created) {
      await expect(
        await page.request.delete(`/api/conversations/${id}`, { headers }),
      ).toBeOK();
    }
  }
});

test("legacy workspace preferences still give a flat conversation list with no folder action", async ({
  page,
}) => {
  const { csrfToken } = await login(page, "chatuser");
  const headers = { "X-CSRF-Token": csrfToken };
  const id = randomUUID();
  const title = `Flat history ${id.slice(0, 8)}`;
  const response = await page.request.post("/api/conversations", {
    headers,
    data: {
      conversation_id: id,
      fallback_title: title,
      tags: { workspace: "/demo/reference" },
    },
    timeout: 120_000,
  });
  await expect(response).toBeOK();
  try {
    await page.evaluate(() => {
      localStorage.setItem(
        "conversation-panel-preferences",
        JSON.stringify({
          state: {
            organizeMode: "grouped",
            groupFolderOrder: ["__none_workspace", "ws:/demo/reference"],
          },
          version: 0,
        }),
      );
    });
    const listed = page.waitForResponse(
      (result) =>
        new URL(result.url()).pathname === "/api/conversations" &&
        result.request().method() === "GET",
    );
    await page.goto("/conversations");
    const listResponse = await listed;
    expect(listResponse.status()).toBe(200);
    expect((await listResponse.json()).items).toEqual(
      expect.arrayContaining([expect.objectContaining({ id })]),
    );
    const sidebar = page.getByTestId("conversation-panel");
    await expect(sidebar.getByText(title, { exact: true })).toBeVisible();
    await expect(
      sidebar.getByTestId("conversation-panel-new-thread-picker"),
    ).toHaveCount(0);
    await expect(
      sidebar.getByTestId("conversations-header-toggle"),
    ).toHaveCount(0);
    await expect(sidebar.getByText("reference", { exact: true })).toHaveCount(
      0,
    );
    await expect(sidebar.getByText("无工作区", { exact: true })).toHaveCount(0);
    await capturePlatformEvidence(page, "flat-conversation-sidebar", {});
  } finally {
    await expect(
      await page.request.delete(`/api/conversations/${id}`, { headers }),
    ).toBeOK();
  }
});
