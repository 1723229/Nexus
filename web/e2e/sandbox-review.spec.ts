import { readFile } from "node:fs/promises";
import { randomUUID } from "node:crypto";
import { expect, login, sandboxContainerId, test } from "./fixtures";
import {
  csrf,
  faultInSavedWorkspace,
  removeSandbox,
  saveMessage,
  savedEventMode,
  startSandbox,
} from "./sandbox-fixtures";

test("owner-only events written after an upgrade remain readable both live and stopped", async ({
  page,
  browser,
}) => {
  const auth = csrf((await login(page, "authuser")).csrfToken);
  const id = randomUUID();
  const api = `/api/conversations/${id}`;
  const marker = `Retained ${id}`;
  const read = () =>
    page.request.get(`${api}/history`, {
      params: { kind: "MessageEvent", source: "user", limit: 1 },
    });
  const context = await browser.newContext({
    baseURL: process.env.WEB_BASE_URL,
  });
  await expect(await startSandbox(page.request, auth, id)).toBeOK();
  try {
    await saveMessage(page.request, auth, id, marker);
    const original = await read();
    await expect(original).toBeOK();
    const [event] = (await original.json()).items;
    expect(savedEventMode(id, event.id, true)).toBe("0o600");

    const running = sandboxContainerId(id);
    const live = await read();
    await expect(live).toBeOK();
    expect((await live.json()).items).toEqual([event]);
    expect(sandboxContainerId(id)).toBe(running);
    expect(savedEventMode(id, event.id)).toBe("0o600");

    await removeSandbox(page.request, auth, id);
    const stranger = await context.newPage();
    await login(stranger, "chatuser");
    expect((await stranger.request.get(`${api}/history`)).status()).toBe(404);
    expect(savedEventMode(id, event.id)).toBe("0o600");

    for (const response of await Promise.all([read(), read(), read()])) {
      await expect(response).toBeOK();
      expect((await response.json()).items).toEqual([event]);
    }
    expect(savedEventMode(id, event.id)).toBe("0o640");
    expect(sandboxContainerId(id)).toBe("");
    await page.goto(`/conversations/${id}`);
    await expect(
      page.getByTestId("user-message").filter({ hasText: marker }),
    ).toHaveCount(1);
    expect(sandboxContainerId(id)).toBe("");
  } finally {
    await context.close();
    await expect(await page.request.delete(api, { headers: auth })).toBeOK();
  }
});

for (const failOnce of [false, true]) {
  test(`files can be restored and downloaded without sending a turn${failOnce ? " after a real failed attempt" : ""}`, async ({
    page,
  }) => {
    const auth = csrf((await login(page, "authuser")).csrfToken);
    const id = randomUUID();
    const api = `/api/conversations/${id}`;
    const text = `Workspace content ${id}`;
    const filename = "retained.txt";
    let fault = false;
    await expect(await startSandbox(page.request, auth, id)).toBeOK();
    try {
      await expect(
        await page.request.post(
          `${api}/file/upload?path=${encodeURIComponent(`/workspace/${filename}`)}`,
          {
            headers: auth,
            multipart: {
              file: {
                name: filename,
                mimeType: "text/plain",
                buffer: Buffer.from(text),
              },
            },
          },
        ),
      ).toBeOK();
      await removeSandbox(page.request, auth, id);
      await page.goto(`/conversations/${id}`);
      const toggle = page.getByTestId("right-panel-toggle");
      if ((await toggle.getAttribute("aria-pressed")) !== "true")
        await toggle.click();
      const tab = page.getByTestId("conversation-tab-files");
      if ((await tab.getAttribute("aria-selected")) !== "true")
        await tab.click();
      const start = page.getByTestId("files-start-runtime");
      await expect(start).toBeEnabled();
      expect(sandboxContainerId(id)).toBe("");
      const restore = async () => {
        const [response] = await Promise.all([
          page.waitForResponse(
            (r) => new URL(r.url()).pathname === `${api}/runtime/ensure`,
            { timeout: 120_000 },
          ),
          start.click(),
        ]);
        return response;
      };
      if (failOnce) {
        faultInSavedWorkspace(id, true);
        fault = true;
        expect((await restore()).status()).toBe(503);
        await expect(
          page.getByTestId("files-tab").getByRole("alert"),
        ).toBeVisible();
        expect(sandboxContainerId(id)).toBe("");
        faultInSavedWorkspace(id, false);
        fault = false;
      }
      expect((await restore()).status()).toBe(204);
      await page
        .getByTestId("files-tab-tree")
        .getByText(filename, { exact: true })
        .click();
      await expect(page.getByTestId("files-tab-content")).toContainText(text);
      const [file] = await Promise.all([
        page.waitForEvent("download"),
        page.getByTestId("files-tab-download").click(),
      ]);
      expect(await readFile((await file.path())!, "utf8")).toBe(text);
      const history = await page.request.get(`${api}/history`, {
        params: { kind: "MessageEvent", source: "user" },
      });
      await expect(history).toBeOK();
      expect((await history.json()).items).toHaveLength(0);
    } finally {
      if (fault) faultInSavedWorkspace(id, false);
      await expect(await page.request.delete(api, { headers: auth })).toBeOK();
    }
  });
}

for (const unsupported of [404, 405, 422, 501]) {
  test(`New Chat preserves the composer if this backend answers ${unsupported} for draft discovery`, async ({
    page,
  }) => {
    await login(page, "chatuser");
    await page.goto("/projects");
    await page.route("**/api/conversations/draft*", (route) =>
      route.fulfill({
        status: unsupported,
        json: { detail: "Draft endpoint unavailable" },
      }),
    );
    await page.getByTestId("sidebar-conversations-link").click();
    await expect(page).toHaveURL(/\/conversations$/);
    await expect(page.getByTestId("chat-input")).toBeEditable();
  });
}
