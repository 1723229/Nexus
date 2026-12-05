import { randomUUID } from "node:crypto";
import { expect, login, test } from "./fixtures";

test("moving a chat between two projects keeps its workspace and revokes a previous viewer's cached history", async ({
  page,
  browser,
  baseURL,
}) => {
  const owner = await login(page, "chatuser");
  const headers = { "X-CSRF-Token": owner.csrfToken };
  const viewerContext = await browser.newContext({ baseURL });
  const viewer = await viewerContext.newPage();
  let projectId: number | undefined;
  let destinationId: number | undefined;
  let otherConversation: string | undefined;
  let cid: string | undefined;
  try {
    const member = await login(viewer, "user");
    const name = `Browser QA ${randomUUID()}`;
    const createProject = async (projectName: string): Promise<number> => {
      await page.goto("/projects");
      await page.getByTestId("project-new").click();
      await page.getByTestId("project-name").fill(projectName);
      await page.getByTestId("project-visibility").click();
      await page.locator('[role="option"][data-key="private"]').click();
      const [created] = await Promise.all([
        page.waitForResponse(
          (r) =>
            r.request().method() === "POST" &&
            new URL(r.url()).pathname === "/api/v1/projects",
        ),
        page.getByTestId("project-save").click(),
      ]);
      expect(created.status()).toBe(201);
      return (await created.json()).id;
    };
    projectId = await createProject(name);
    destinationId = await createProject(`${name} destination`);
    const projectPath = `/projects/${projectId}`;
    await expect(
      await page.request.post(`/api/v1${projectPath}/members`, {
        headers,
        data: { user_id: member.id, role: "viewer" },
      }),
    ).toBeOK();
    await page.goto(projectPath);
    const [started] = await Promise.all([
      page.waitForResponse(
        (r) =>
          new URL(r.url()).pathname === "/api/conversations" &&
          r.request().method() === "POST",
        { timeout: 120_000 },
      ),
      page.getByTestId("project-new-chat").click(),
    ]);
    expect(started.status()).toBe(201);
    const row = await started.json();
    cid = row.id;
    expect(row.project_id).toBe(projectId);
    const api = `/api/conversations/${cid}`;
    const chat = `/conversations/${cid}`;
    const marker = `private-note-${randomUUID()}`;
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
      await page.request.patch(api, { headers, data: { title: name } }),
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
    const second = await page.request.post("/api/conversations", {
      headers,
      data: { project_id: destinationId, tags: { acpserver: "codex" } },
      timeout: 120_000,
    });
    expect(second.status()).toBe(201);
    otherConversation = (await second.json()).id;
    const secondNote = `Other history ${randomUUID()}`;
    await expect(
      await page.request.post(
        `/api/conversations/${otherConversation}/events`,
        {
          headers,
          data: {
            role: "user",
            content: [{ type: "text", text: secondNote }],
            run: false,
          },
        },
      ),
    ).toBeOK();
    await page.goto(`/conversations/${otherConversation}`);
    await expect(
      page.getByTestId("user-message").filter({ hasText: secondNote }),
    ).toBeVisible();
    await expect(
      page.getByTestId("user-message").filter({ hasText: marker }),
    ).toHaveCount(0);
    await page.goto(chat);
    await expect(
      page.getByTestId("user-message").filter({ hasText: marker }),
    ).toBeVisible();
    await expect(
      page.getByTestId("user-message").filter({ hasText: secondNote }),
    ).toHaveCount(0);

    await viewer.goto(projectPath);
    await expect(viewer.getByTestId("project-new-chat")).toHaveCount(0);
    await viewer.goto(chat);
    const oldMessage = viewer
      .getByTestId("user-message")
      .filter({ hasText: marker });
    await expect(oldMessage).toBeVisible({ timeout: 60_000 });
    await expect(viewer.getByTestId("chat-input")).toHaveCount(0);
    await viewer.getByTestId("sidebar-projects-link").click();
    await expect(viewer.getByTestId("projects-page")).toBeVisible();

    await page
      .getByTestId("conversation-name")
      .getByTestId("ellipsis-button")
      .click();
    await page.getByTestId("move-conversation").click();
    await page
      .getByTestId("conversation-workspace")
      .selectOption(String(destinationId));
    const [moved] = await Promise.all([
      page.waitForResponse(
        (r) =>
          new URL(r.url()).pathname === `${api}/project` &&
          r.request().method() === "POST",
      ),
      page.getByTestId("confirm-button").click(),
    ]);
    expect(moved.status()).toBe(204);
    const index = await page.request.get(`/api/conversations?ids=${cid}`);
    expect((await index.json())[0].project_id).toBe(destinationId);
    await viewer.evaluate((value) => {
      const body = document.body;
      new MutationObserver(() => {
        if (body.innerText.includes(value))
          body.dataset.qaRevokedHistory = "visible";
      }).observe(body, { subtree: true, childList: true, characterData: true });
    }, marker);
    const inaccessible = viewer.waitForResponse(async (r) => {
      const url = new URL(r.url());
      if (url.pathname === api || url.pathname === `${api}/runtime/ensure`)
        return r.status() === 404;
      return (
        url.pathname === "/api/conversations" &&
        url.searchParams.getAll("ids").includes(row.id) &&
        (await r.json()).every((v: unknown) => v === null)
      );
    });
    await viewer.goBack();
    await inaccessible;
    await expect(oldMessage).toHaveCount(0);
    expect(
      await viewer.locator("body").getAttribute("data-qa-revoked-history"),
    ).toBeNull();
    expect(
      (await viewer.request.get(`${api}/workspace/check.txt`)).status(),
    ).toBe(404);
    await viewer.goto(`/projects/${destinationId}`);
    await expect(viewer.getByTestId("project-missing")).toBeVisible();
    expect((await viewer.request.get(`/api/v1/projects/${destinationId}`)).status()).toBe(404);

    await page.reload();
    await expect(
      page.getByTestId("user-message").filter({ hasText: marker }),
    ).toBeVisible({ timeout: 60_000 });
    const saved = await page.request.get(`${api}/workspace/check.txt`);
    await expect(saved).toBeOK();
    expect(await saved.text()).toBe(marker);
  } finally {
    await viewerContext.close();
    if (cid)
      await expect(
        await page.request.delete(`/api/conversations/${cid}`, { headers }),
      ).toBeOK();
    if (otherConversation)
      await expect(
        await page.request.delete(`/api/conversations/${otherConversation}`, {
          headers,
        }),
      ).toBeOK();
    if (projectId)
      await expect(
        await page.request.delete(`/api/v1/projects/${projectId}`, { headers }),
      ).toBeOK();
    if (destinationId)
      await expect(
        await page.request.delete(`/api/v1/projects/${destinationId}`, {
          headers,
        }),
      ).toBeOK();
  }
});
