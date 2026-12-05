import { createHash, randomUUID } from "node:crypto";
import { expect, login, test } from "./fixtures";

test("publish, replace Skill files and roll back their version from the detail page", async ({
  page,
}) => {
  const actor = await login(page, "authuser");
  const key = "version-guide-" + randomUUID().slice(0, 8);
  const headers = { "X-CSRF-Token": actor.csrfToken };
  const first =
    "# Review guidelines\nRefer to references/note.md before drafting your review.";
  const second =
    "# Review guidelines\nConsult references/latest.md when reviewing.";
  const content = "Check the policy revision.\n",
    replacement = "Review the complete record.\n";
  const file = (name: string, text: string) => ({
    name,
    mimeType: "text/plain",
    buffer: Buffer.from(text),
  });
  const open = (id: number) => page.locator(`[data-skill-id="${id}"]`).click();
  let sid: number | undefined;
  try {
    await page.goto("/skills");
    await page.getByTestId("skill-add").click();
    await page.getByTestId("skill-name").fill(key);
    await page.getByTestId("skill-content").fill(first);
    await page
      .getByTestId("skill-file-input")
      .setInputFiles([file("discard.txt", "unused"), file("note.md", content)]);
    await expect(page.getByTestId("skill-file-row")).toHaveCount(2);
    await page.getByTestId("skill-file-remove-0").click();
    await page.getByTestId("skill-file-path-0").fill("references/note.md");
    await page.getByTestId("skill-file-executable-0").check();
    await page.getByTestId("skill-publish-now").uncheck();
    const [created] = await Promise.all([
      page.waitForResponse(
        (r) =>
          new URL(r.url()).pathname === "/api/skills-registry" &&
          r.request().method() === "POST",
      ),
      page.getByTestId("skill-save").click(),
    ]);
    expect(created.status()).toBe(201);
    const entry = await created.json();
    sid = entry.id as number;
    expect(entry.published).toBeNull();
    await open(sid);
    await page.getByTestId("skill-edit-draft").click();
    await expect(page.getByTestId("skill-current-files")).toContainText(
      "references/note.md",
    );
    await page.getByTestId("skill-cancel").click();
    if (!(await page.getByTestId("skill-detail").isVisible())) await open(sid);
    await page.getByTestId("skill-publish").click();
    await expect(page.getByTestId("skill-new-draft")).toBeVisible();
    const version = async (number: number) => {
      const answer = await page.request.get(
        `/api/skills-registry/${sid}/versions/${number}`,
      );
      await expect(answer).toBeOK();
      return answer.json();
    };
    const expectedFile = (path: string, mode: number, text: string) => ({
      path,
      mode,
      size: Buffer.byteLength(text),
      sha256: createHash("sha256").update(text).digest("hex"),
    });
    expect((await version(1)).files).toEqual([
      expectedFile("references/note.md", 0o755, content),
    ]);
    await page.getByTestId("skill-new-draft").click();
    await expect(page.getByTestId("skill-current-files")).toContainText(
      "references/note.md",
    );
    await page.getByTestId("skill-replace-files").check();
    await page
      .getByTestId("skill-file-input")
      .setInputFiles(file("latest.md", replacement));
    await page.getByTestId("skill-file-path-0").fill("references/latest.md");
    await page.getByTestId("skill-content").fill(second);
    await page.getByTestId("skill-note").fill("revised references");
    await page.getByTestId("skill-publish-now").check();
    await page.getByTestId("skill-save").click();
    await expect(page.getByTestId("skill-editor")).toHaveCount(0);
    await page.reload();
    await open(sid);
    await page.getByTestId("skill-view-2").click();
    await expect(page.getByTestId("skill-version-content")).toHaveText(second);
    expect((await version(2)).files).toEqual([
      expectedFile("references/latest.md", 0o644, replacement),
    ]);
    await page.getByTestId("skill-rollback-1").click();
    await expect.poll(async () => (await version(1)).status).toBe("published");
    expect((await version(2)).status).toBe("archived");
    await page.reload();
    await open(sid);
    await page.getByTestId("skill-view-1").click();
    await expect(page.getByTestId("skill-version-content")).toHaveText(first);
    expect((await version(1)).files).toEqual([
      expectedFile("references/note.md", 0o755, content),
    ]);
  } finally {
    if (sid)
      await expect(
        await page.request.delete(`/api/skills-registry/${sid}`, { headers }),
      ).toBeOK();
  }
});

test("probe a remote HTTP MCP from its editor and display both success and connection errors", async ({
  page,
}) => {
  const auth = await login(page, "authuser");
  const headers = { "X-CSRF-Token": auth.csrfToken };
  const name = "public-docs-" + randomUUID().slice(0, 8);
  const url =
    process.env.NEXUS_E2E_PUBLIC_MCP_URL || "https://mcp.deepwiki.com/mcp";
  let serverId: number | undefined;
  try {
    await page.goto("/mcp");
    await page.getByTestId("mcp-add-custom-server").click();
    await page.getByTestId("mcp-name").fill(name);
    await page.getByTestId("mcp-transport").click();
    await page.locator('[role="option"][data-key="http"]').click();
    await page.getByTestId("mcp-url").fill(url);
    await page.getByTestId("mcp-timeout").fill("15");
    await page
      .getByTestId("mcp-headers")
      .fill("X-QA-Scenario=public-documentation");
    const [r] = await Promise.all([
      page.waitForResponse(
        (r) =>
          new URL(r.url()).pathname === "/api/mcp/servers" &&
          r.request().method() === "POST",
      ),
      page.getByTestId("mcp-save").click(),
    ]);
    expect(r.status()).toBe(201);
    const server = await r.json();
    serverId = server.id;
    expect(server.timeout).toBe(15);
    expect(server.secrets.headers["X-QA-Scenario"]).toBe("**********");
    const item = page.locator(`[data-server-id="${serverId}"]`);
    const probe = async () => {
      await item.click();
      const [response] = await Promise.all([
        page.waitForResponse(
          (r) =>
            new URL(r.url()).pathname === `/api/mcp/servers/${serverId}/test`,
        ),
        page.getByTestId("mcp-test").click(),
      ]);
      expect(response.status()).toBe(200);
      await expect(page.getByTestId("mcp-test-result")).toBeVisible();
      return response.json();
    };
    const success = await probe();
    expect(success.ok, success.error_kind).toBe(true);
    expect(success.tools.length).toBeGreaterThan(0);
    await expect(page.getByTestId("mcp-test-result")).toContainText(
      String(success.tools.length),
    );
    await page
      .getByTestId("mcp-url")
      .fill(new URL("/nexus-e2e-not-an-mcp-endpoint", url).href);
    await page.getByTestId("mcp-save").click();
    await expect(page.getByTestId("mcp-custom-editor")).toHaveCount(0);
    const unavailable = await probe();
    expect(unavailable.ok).toBe(false);
    await expect(page.getByTestId("mcp-test-result")).toHaveClass(
      /text-feedback-error/,
    );
  } finally {
    if (serverId)
      await expect(
        await page.request.delete(`/api/mcp/servers/${serverId}`, { headers }),
      ).toBeOK();
  }
});
