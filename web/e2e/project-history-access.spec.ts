import { randomUUID } from "node:crypto";
import type { Page } from "@playwright/test";
import {
  capturePlatformEvidence,
  expect,
  login,
  sandboxContainerId,
  test,
} from "./fixtures";

test("project filtering and reassignment keep chats private, including after the owner leaves", async ({
  page,
  browser,
  baseURL,
}) => {
  const profileRequests: string[] = [];
  page.on("request", (request) => {
    if (new URL(request.url()).pathname.startsWith("/api/agent-profiles"))
      profileRequests.push(request.url());
  });
  const owner = await login(page, "chatuser");
  const headers = { "X-CSRF-Token": owner.csrfToken };
  const colleagueContext = await browser.newContext({ baseURL });
  const colleague = await colleagueContext.newPage();
  const member = await login(colleague, "user");
  const memberHeaders = { "X-CSRF-Token": member.csrfToken };
  const adminContext = await browser.newContext({ baseURL });
  const admin = await adminContext.newPage();
  const adminIdentity = await login(admin, "admin");
  const title = `Private chat ${randomUUID()}`;
  const marker = `private-note-${randomUUID()}`;
  let cid: string | undefined;
  let viewerCid: string | undefined;
  let projectId: number | undefined;
  let cleanupPage = page;
  let cleanupHeaders = headers;
  try {
    const project = await page.request.post("/api/v1/projects", {
      headers,
      data: { name: title, visibility: "private" },
    });
    expect(project.status()).toBe(201);
    projectId = (await project.json()).id;
    const projectPath = `/api/v1/projects/${projectId}`;
    await expect(
      await page.request.post(`${projectPath}/members`, {
        headers,
        data: { user_id: member.id, role: "maintainer" },
      }),
    ).toBeOK();
    await page.goto("/projects");
    await expect(page.getByTestId("projects-page")).toBeVisible();
    expect(profileRequests).toEqual([]);
    await page.goto("/");
    const filter = page.getByTestId("conversation-project-filter");
    await filter.selectOption(String(projectId));
    const [started] = await Promise.all([
      page.waitForResponse(
        (r) =>
          new URL(r.url()).pathname === "/api/conversations" &&
          r.request().method() === "POST",
        { timeout: 120_000 },
      ),
      page.getByTestId("conversation-panel-new-thread-picker").click(),
    ]);
    expect(started.status()).toBe(201);
    const row = await started.json();
    expect(row.project_id).toBe(projectId);
    cid = row.id;
    const api = `/api/conversations/${cid}`;
    const chat = `/conversations/${cid}`;
    await expect(page).toHaveURL(new RegExp(`${chat}$`));
    await expect(
      await page.request.patch(api, { headers, data: { title } }),
    ).toBeOK();
    await expect(
      await page.request.post(`${api}/events`, {
        headers,
        data: {
          role: "user",
          content: [{ type: "text", text: marker }],
          run: false,
        },
      }),
    ).toBeOK();
    await expect(
      await page.request.post(
        `${api}/file/upload?path=%2Fworkspace%2Fcheck.txt`,
        {
          headers,
          multipart: {
            file: {
              name: "check.txt",
              mimeType: "text/plain",
              buffer: Buffer.from(marker),
            },
          },
        },
      ),
    ).toBeOK();
    const draft = page.getByTestId("chat-input");
    await draft.fill("unsent draft");
    await filter.selectOption("");
    await expect(page).toHaveURL(new RegExp(`${chat}$`));
    await expect(draft).toHaveText("unsent draft");
    await filter.selectOption(String(projectId));
    await expect(draft).toHaveText("unsent draft");
    await capturePlatformEvidence(page, "owner-project-draft", {
      conversationId: cid,
      projectId,
      userId: owner.id,
      draft: "unsent draft",
    });
    const checkForeign = async (
      other: Page,
      token: string,
      role: string,
      userId: number,
    ) => {
      const otherHeaders = { "X-CSRF-Token": token };
      for (const query of ["", `?project_id=${projectId}`]) {
        const list = await other.request.get(`/api/conversations${query}`);
        await expect(list).toBeOK();
        expect(
          (await list.json()).items.map((item: { id: string }) => item.id),
        ).not.toContain(cid);
      }
      const batch = await other.request.post("/api/conversations/batch", {
        headers: otherHeaders,
        data: { ids: [cid] },
      });
      expect(await batch.json()).toEqual([null]);
      for (const suffix of [
        "",
        "/events/search",
        "/workspace/check.txt",
        `/file/download-trajectory/${cid}`,
      ]) {
        expect((await other.request.get(`${api}${suffix}`)).status()).toBe(404);
      }
      expect(
        (
          await other.request.post(`${api}/runtime/ensure`, {
            headers: otherHeaders,
          })
        ).status(),
      ).toBe(404);
      expect(
        (
          await other.request.patch(api, {
            headers: otherHeaders,
            data: { project_id: null },
          })
        ).status(),
      ).toBe(404);
      const socketOpened = await other.evaluate(
        (id) =>
          new Promise<boolean>((resolve) => {
            const scheme = location.protocol === "https:" ? "wss:" : "ws:";
            const socket = new WebSocket(
              `${scheme}//${location.host}/sockets/session/${id}`,
            );
            socket.onopen = () => {
              socket.close();
              resolve(true);
            };
            socket.onerror = () => resolve(false);
          }),
        cid,
      );
      expect(socketOpened).toBe(false);
      const [lookup] = await Promise.all([
        other.waitForResponse(
          (r) =>
            new URL(r.url()).pathname === "/api/conversations/batch" &&
            r.request().postDataJSON()?.ids?.includes(cid),
        ),
        other.goto(chat),
      ]);
      expect(await lookup.json()).toEqual([null]);
      await expect(
        other.getByTestId("user-message").filter({ hasText: marker }),
      ).toHaveCount(0);
      await expect(other).toHaveURL(/\/conversations$/);
      await expect(other.getByTestId("new-chat")).toBeVisible();
      await capturePlatformEvidence(other, `private-chat-${role}`, {
        conversationId: cid,
        projectId,
        role,
        userId,
        batch: [null],
        history: 404,
        workspace: 404,
        socketOpened,
      });
    };
    await checkForeign(colleague, member.csrfToken, "maintainer", member.id);
    await checkForeign(
      admin,
      adminIdentity.csrfToken,
      "admin",
      adminIdentity.id,
    );
    await expect(
      await colleague.request.patch(`${projectPath}/members/${owner.id}`, {
        headers: memberHeaders,
        data: { role: "viewer" },
      }),
    ).toBeOK();
    cleanupPage = colleague;
    cleanupHeaders = memberHeaders;
    await page.goto(`/projects/${projectId}`);
    await expect(page.getByTestId("project-edit")).toHaveCount(0);
    await expect(page.getByTestId("project-new-chat")).toBeVisible();
    await filter.selectOption(String(projectId));
    await expect(
      page.locator(`a[href^="/conversations/${cid}"]`).first(),
    ).toBeVisible();
    const [viewerStart] = await Promise.all([
      page.waitForResponse(
        (r) =>
          new URL(r.url()).pathname === "/api/conversations" &&
          r.request().method() === "POST",
        { timeout: 120_000 },
      ),
      page.getByTestId("conversation-panel-new-thread-picker").click(),
    ]);
    expect(viewerStart.status()).toBe(201);
    const viewerChat = await viewerStart.json();
    viewerCid = viewerChat.id;
    expect(viewerChat.project_id).toBe(projectId);
    const hidden = await colleague.request.post("/api/conversations/batch", {
      headers: memberHeaders,
      data: { ids: [cid, viewerCid] },
    });
    expect(await hidden.json()).toEqual([null, null]);
    await expect(page).toHaveURL(new RegExp(`/conversations/${viewerCid}$`));
    const viewerInput = page.getByTestId("chat-input");
    await expect(viewerInput).toBeEditable();
    const prompt =
      "帮我把这条私人项目笔记整理成一句话：周四核对清单，周五完成验收。";
    await viewerInput.fill(prompt);
    await page.getByTestId("submit-button").click();
    await expect(
      page.getByTestId("user-message").filter({ hasText: prompt }),
    ).toBeVisible();
    const reply = page
      .getByTestId("agent-message")
      .filter({ hasText: "周五" })
      .last();
    await expect(reply.getByTestId("read-aloud")).toBeVisible({
      timeout: 120_000,
    });
    await expect(reply).toContainText("周四");
    await expect(page.getByTestId("chat-messages-skeleton")).toHaveCount(0);
    const historyPath = `/api/conversations/${viewerCid}/events/search?limit=100`;
    const ownerHistory = await page.request.get(historyPath);
    await expect(ownerHistory).toBeOK();
    const { items } = (await ownerHistory.json()) as {
      items: { id: string; source?: string; tool_name?: string }[];
    };
    expect((await colleague.request.get(historyPath)).status()).toBe(404);
    await capturePlatformEvidence(page, "viewer-private-chat", {
      userId: owner.id,
      role: "viewer",
      projectId,
      priorChat: cid,
      newChat: viewerCid,
      prompt,
      reply: await reply.innerText(),
      userEventIds: items
        .filter((item) => item.source === "user")
        .map((item) => item.id),
      finishEventIds: items
        .filter((item) => item.tool_name === "finish")
        .map((item) => item.id),
      maintainerBatch: [null, null],
      maintainerHistoryStatus: 404,
    });
    await page.goto(chat);
    const container = sandboxContainerId(cid!);
    expect(container).not.toBe("");
    await expect(
      await colleague.request.delete(`${projectPath}/members/${owner.id}`, {
        headers: memberHeaders,
      }),
    ).toBeOK();
    cleanupPage = colleague;
    cleanupHeaders = memberHeaders;
    const afterLeaving = await page.request.get(
      `/api/conversations?project_id=${projectId}`,
    );
    expect(
      (await afterLeaving.json()).items.map((item: { id: string }) => item.id),
    ).toContain(cid);
    const detached = await page.request.patch(api, {
      headers,
      data: { project_id: null },
    });
    await expect(detached).toBeOK();
    expect((await detached.json()).project_id).toBeNull();
    expect(sandboxContainerId(cid!)).toBe(container);
    const workspaceFile = await page.request.get(`${api}/workspace/check.txt`);
    expect(await workspaceFile.text()).toBe(marker);
    await page.reload();
    await expect(
      page.getByTestId("user-message").filter({ hasText: marker }),
    ).toBeVisible();
    await capturePlatformEvidence(page, "owner-after-leaving-project", {
      conversationId: cid,
      previousProjectId: projectId,
      projectId: null,
      userId: owner.id,
      containerId: container,
      workspaceMarker: marker,
    });
    expect(profileRequests).toEqual([]);
  } finally {
    if (viewerCid)
      await expect(
        await page.request.delete(`/api/conversations/${viewerCid}`, {
          headers,
        }),
      ).toBeOK();
    if (cid)
      await expect(
        await page.request.delete(`/api/conversations/${cid}`, { headers }),
      ).toBeOK();
    if (projectId)
      await expect(
        await cleanupPage.request.delete(`/api/v1/projects/${projectId}`, {
          headers: cleanupHeaders,
        }),
      ).toBeOK();
    await colleagueContext.close();
    await adminContext.close();
  }
});
