import { createHash, randomUUID } from "node:crypto";
import {
  capturePlatformEvidence,
  expect,
  label,
  login,
  test,
} from "./fixtures";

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
    await expect(page.getByTestId("skill-add")).toBeVisible();
    await expect(page.getByTestId("skill-search")).toBeVisible();
    await test.info().attach("skills-workbench", {
      body: await page.screenshot(),
      contentType: "image/png",
    });
    await page.getByTestId("skill-add").click();
    await page.getByTestId("skill-name").fill(key);
    await page.getByTestId("skill-content").fill(first);
    await expect(
      page
        .getByTestId("skill-editor-preview")
        .getByRole("heading", { name: "Review guidelines", level: 2 }),
    ).toBeVisible();
    await page
      .getByTestId("skill-file-input")
      .setInputFiles([file("discard.txt", "unused"), file("note.md", content)]);
    await expect(page.getByTestId("skill-file-row")).toHaveCount(2);
    await page.getByTestId("skill-file-remove-0").click();
    await page.getByTestId("skill-file-path-0").fill("references/note.md");
    await page.getByTestId("skill-file-executable-0").check();
    await page.getByTestId("skill-publish-now").uncheck();
    await capturePlatformEvidence(page, "skill-draft-with-attachment", {
      name: key,
      attachment: "references/note.md",
    });
    const [created] = await Promise.all([
      page.waitForResponse(
        (r) =>
          new URL(r.url()).pathname === "/api/skills" &&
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
        `/api/skills/${sid}/versions/${number}`,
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
    await expect(
      page
        .getByTestId("skill-version-content")
        .getByRole("heading", { name: "Review guidelines", level: 2 }),
    ).toBeVisible();
    await expect(page.getByTestId("skill-version-content")).toContainText(
      "Consult references/latest.md",
    );
    expect((await version(2)).files).toEqual([
      expectedFile("references/latest.md", 0o644, replacement),
    ]);
    await capturePlatformEvidence(page, "skill-published-v2", { id: sid });
    await page.getByTestId("skill-rollback-1").click();
    await expect.poll(async () => (await version(1)).status).toBe("published");
    expect((await version(2)).status).toBe("archived");
    await page.reload();
    await open(sid);
    await expect(page.getByTestId("skill-version-content")).toContainText(
      "Refer to references/note.md",
    );
    expect((await version(1)).files).toEqual([
      expectedFile("references/note.md", 0o755, content),
    ]);
    await capturePlatformEvidence(page, "skill-rolled-back-to-v1", { id: sid });
  } finally {
    if (sid)
      await expect(
        await page.request.delete(`/api/skills/${sid}`, { headers }),
      ).toBeOK();
  }
});

test("preview local and versioned Skill images and download the selected attachment", async ({
  page,
}) => {
  const actor = await login(page, "authuser");
  const name = `image-guide-${randomUUID().slice(0, 8)}`;
  const png = Buffer.from(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jIi8AAAAASUVORK5CYII=",
    "base64",
  );
  const markdown =
    '![Bundled diagram](./refs/example.png)\n\n[Download example](refs/example.png)\n\n![External diagram](https://image-test.invalid/remote.png)\n\n<img src="https://image-test.invalid/raw.png" />';
  let externalRequests = 0;
  let sid: number | undefined;
  await page.route("https://image-test.invalid/**", (route) => {
    externalRequests++;
    return route.abort();
  });
  const expectImage = async () => {
    const image = page.getByRole("img", { name: "Bundled diagram" });
    await expect(image).toHaveAttribute("src", /^blob:/);
    await expect
      .poll(() =>
        image.evaluate((node) => (node as HTMLImageElement).naturalWidth),
      )
      .toBe(1);
    await expect(
      page.getByRole("img", { name: "External diagram" }),
    ).toHaveCount(0);
    await expect(
      page.getByText("External diagram", { exact: true }),
    ).toBeVisible();
  };
  try {
    await page.goto("/skills");
    await page.getByTestId("skill-add").click();
    await page.getByTestId("skill-name").fill(name);
    await page.getByTestId("skill-content").fill(markdown);
    await page.getByTestId("skill-file-input").setInputFiles({
      name: "example.png",
      mimeType: "image/png",
      buffer: png,
    });
    await page.getByTestId("skill-file-path-0").fill("refs/example.png");
    await expectImage();
    const [created] = await Promise.all([
      page.waitForResponse(
        (r) =>
          r.request().method() === "POST" &&
          new URL(r.url()).pathname === "/api/skills",
      ),
      page.getByTestId("skill-save").click(),
    ]);
    expect(created.status()).toBe(201);
    sid = (await created.json()).id;
    const filePath = `/api/skills/${sid}/versions/1/files/refs/example.png`;
    const [read] = await Promise.all([
      page.waitForResponse((r) => new URL(r.url()).pathname === filePath),
      page.getByTestId(`skill-open-${sid}`).click(),
    ]);
    expect(read.status()).toBe(200);
    await expectImage();
    const link = page.getByRole("link", { name: "Download example" });
    await expect(link).toHaveAttribute("href", new RegExp(`${filePath}$`));
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      link.click(),
    ]);
    expect(download.suggestedFilename()).toBe("example.png");
    const stream = await download.createReadStream();
    const chunks = [];
    for await (const chunk of stream) chunks.push(chunk);
    expect(Buffer.concat(chunks)).toEqual(png);
    expect(externalRequests).toBe(0);
  } finally {
    if (sid)
      await expect(
        await page.request.delete(`/api/skills/${sid}`, {
          headers: { "X-CSRF-Token": actor.csrfToken },
        }),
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
  let conversationId: string | undefined;
  try {
    await page.getByTestId("sidebar-extensions-link").click();
    await page.getByTestId("extensions-tab-mcp").click();
    await page.getByTestId("mcp-add-custom-server").click();
    await test.info().attach("mcp-template-editor", {
      body: await page.screenshot(),
      contentType: "image/png",
    });
    await page.getByTestId("mcp-name").fill(name);
    await page.getByTestId("mcp-transport").selectOption("http");
    await page.getByTestId("mcp-url").fill(url);
    await page.getByTestId("mcp-timeout").fill("15");
    await page
      .getByTestId("mcp-headers")
      .fill("X-QA-Scenario=public-documentation");
    await capturePlatformEvidence(page, "mcp-http-filled", {
      name,
      endpoint: url,
    });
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
    await page.reload();
    await expect(item).toBeVisible();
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
      const result = page.getByTestId("mcp-test-result");
      await expect(result).toBeVisible();
      await result.scrollIntoViewIfNeeded();
      return response.json();
    };
    const success = await probe();
    expect(success.ok, success.error_kind).toBe(true);
    await capturePlatformEvidence(page, "mcp-http-discovered", {
      name,
      endpoint: url,
      tools: success.tools,
    });
    await test.info().attach("mcp-tools-discovered", {
      body: await page.screenshot(),
      contentType: "image/png",
    });
    expect(success.tools.length).toBeGreaterThan(0);
    await expect(page.getByTestId("mcp-test-result")).toContainText(
      String(success.tools.length),
    );
    if (url === "https://mcp.deepwiki.com/mcp") {
      expect(success.tools).toContain("read_wiki_structure");
      await page.getByTestId("sidebar-conversations-link").click();
      await page
        .getByTestId("chat-input")
        .fill(
          `Use the installed ${name} MCP's read_wiki_structure tool to inspect the public repository pallets/flask. Use the tool once and reply with three section names from its result.`,
        );
      const [created] = await Promise.all([
        page.waitForResponse(
          (r) =>
            new URL(r.url()).pathname === "/api/conversations" &&
            r.request().method() === "POST",
          { timeout: 120_000 },
        ),
        page.getByTestId("submit-button").click(),
      ]);
      expect(created.status()).toBe(201);
      conversationId = (await created.json()).id;
      const reply = page.getByTestId("agent-message").last();
      await expect(reply.getByTestId("read-aloud")).toBeVisible({
        timeout: 140_000,
      });
      const events = await page.request.get(
        `/api/conversations/${conversationId}/events/search?limit=100`,
      );
      await expect(events).toBeOK();
      const { items } = await events.json();
      const call = items.find(
        (event: {
          kind: string;
          status?: string;
          is_error?: boolean;
          title?: string;
        }) =>
          event.kind === "ACPToolCallEvent" &&
          event.status === "completed" &&
          !event.is_error &&
          event.title?.includes(name) &&
          /read[_-]wiki[_-]structure/i.test(event.title),
      );
      expect(call).toBeDefined();
      const output = JSON.stringify(call.raw_output ?? call.content ?? "");
      expect(output).toMatch(/flask/i);
      expect(output).toMatch(/routing|application|request/i);
      const tools = page.locator(
        '[data-testid="event-group"][data-has-tools="true"]',
      );
      for (const toggle of await tools
        .getByTestId("event-group-toggle")
        .all()) {
        if ((await toggle.getAttribute("aria-expanded")) === "false")
          await toggle.click();
      }
      const tool = tools.getByText(/read[ _-]wiki[ _-]structure/i).last();
      await expect(tool).toBeVisible();
      await tool.scrollIntoViewIfNeeded();
      await capturePlatformEvidence(page, "mcp-http-called-in-chat", {
        conversationId,
        endpoint: url,
        tool: call.title,
        repository: "pallets/flask",
      });
      await reply.scrollIntoViewIfNeeded();
      await capturePlatformEvidence(page, "mcp-http-reply", { conversationId });
      await page.getByTestId("sidebar-extensions-link").click();
      await page.getByTestId("extensions-tab-mcp").click();
      await item.click();
    }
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
    await capturePlatformEvidence(page, "mcp-http-connection-error", {
      name,
      errorKind: unavailable.error_kind,
    });
  } finally {
    if (conversationId)
      await expect(
        await page.request.delete(`/api/conversations/${conversationId}`, {
          headers,
        }),
      ).toBeOK();
    if (serverId)
      await expect(
        await page.request.delete(`/api/mcp/servers/${serverId}`, { headers }),
      ).toBeOK();
  }
});

test("preview a skill directory, preserve attachments and try its published version once", async ({
  page,
}, info) => {
  const account = await login(page, "workbench");
  const headers = { "X-CSRF-Token": account.csrfToken };
  const { mkdtemp, writeFile, mkdir, rm } = await import("node:fs/promises");
  const { tmpdir } = await import("node:os");
  const { join } = await import("node:path");
  const dir = await mkdtemp(join(tmpdir(), "qa-skill-"));
  const name = `guide-${randomUUID().slice(0, 8)}`;
  let sid: number | undefined;
  let conversationId: string | undefined;
  const marker = `REVIEW-${randomUUID()}`;
  try {
    await mkdir(join(dir, "refs"));
    await writeFile(join(dir, "SKILL.md"), "# Review\nRead refs/note.txt.");
    await writeFile(join(dir, "refs", "note.txt"), marker);
    await page.goto("/skills");
    await page.getByTestId("skill-import").click();
    await page.getByTestId("skill-package-files").setInputFiles(dir);
    await page.getByTestId("skill-package-preview").click();
    await expect(page.getByTestId("skill-package-import")).toContainText(
      "refs/note.txt",
    );
    await info.attach("skill-directory-preview", {
      body: await page.screenshot(),
      contentType: "image/png",
    });
    await page.getByTestId("skill-package-name").fill(name);
    const [saved] = await Promise.all([
      page.waitForResponse(
        (r) =>
          new URL(r.url()).pathname === "/api/skills/import" &&
          r.request().method() === "POST",
      ),
      page.getByTestId("skill-package-save").click(),
    ]);
    expect(saved.status()).toBe(201);
    const skill = await saved.json();
    sid = skill.id;
    await page.getByTestId(`skill-open-${sid}`).click();
    const [published] = await Promise.all([
      page.waitForResponse(
        (r) => new URL(r.url()).pathname === `/api/skills/${sid}/publish`,
      ),
      page.getByTestId("skill-publish").click(),
    ]);
    expect(published.ok()).toBe(true);
    const pin = { resource_id: sid, version_id: (await published.json()).id };
    await page.reload();
    await page.getByTestId(`skill-more-${sid}`).click();
    const toggle = page.getByTestId(`skill-toggle-${sid}`);
    await expect(toggle).toBeChecked();
    await toggle.click();
    await expect(toggle).not.toBeChecked();
    await page.keyboard.press("Escape");
    await page.getByTestId(`skill-card-try-${sid}`).click();
    await expect(page.getByTestId("skill-detail")).toHaveCount(0);
    await expect(page.getByTestId("new-chat")).toContainText(name);
    await page.getByTestId("chat-plus-button").click();
    await page.getByTestId("choose-chat-resources").click();
    await expect(page.getByTestId("new-chat-resources")).toContainText(name);
    await info.attach("skill-once-in-composer", {
      body: await page.screenshot(),
      contentType: "image/png",
    });
    await page.keyboard.press("Escape");
    const prompt = `Open the ${name} skill and read its bundled refs/note.txt. Reply with the contents.`;
    const input = page.getByTestId("chat-input");
    await input.fill(prompt);
    const [creation] = await Promise.all([
      page.waitForResponse(
        (r) =>
          r.request().method() === "POST" &&
          new URL(r.url()).pathname === "/api/conversations",
        { timeout: 120000 },
      ),
      page.getByTestId("submit-button").click(),
    ]);
    expect(creation.status()).toBe(201);
    conversationId = (await creation.json()).id;
    expect(creation.request().postDataJSON().skill_selections).toContainEqual(
      pin,
    );
    const snapshot = await page.request.get(
      `/api/conversations/${conversationId}/resources`,
    );
    await expect(snapshot).toBeOK();
    expect((await snapshot.json()).skills).toContainEqual(
      expect.objectContaining({ name, version_id: pin.version_id }),
    );
    const reply = page
      .getByTestId("agent-message")
      .filter({ hasText: marker })
      .last();
    await expect(reply.getByTestId("read-aloud")).toBeVisible({
      timeout: 140000,
    });
    await reply.scrollIntoViewIfNeeded();
    await capturePlatformEvidence(page, "skill-directory-attachment-in-reply", {
      name,
      attachment: "refs/note.txt",
      marker,
    });
    const read = await page.request.get(`/api/skills/${sid}`);
    expect((await read.json()).bindings[0].enabled).toBe(false);
  } finally {
    if (conversationId)
      await expect(
        await page.request.delete(`/api/conversations/${conversationId}`, {
          headers,
        }),
      ).toBeOK();
    if (sid)
      await expect(
        await page.request.delete(`/api/skills/${sid}`, { headers }),
      ).toBeOK();
    await rm(dir, { recursive: true, force: true });
  }
});

test("preview MCP JSON, complete sandbox tool discovery, stage and revoke personal credentials", async ({
  page,
}, info) => {
  const account = await login(page, "authuser");
  const headers = { "X-CSRF-Token": account.csrfToken };
  const name = `tools-${randomUUID().slice(0, 8)}`;
  const { readFile } = await import("node:fs/promises");
  const script = await readFile(
    new URL("./fixtures/invoice-mcp.py", import.meta.url),
    "utf8",
  );
  let sid: number | undefined;
  try {
    await page.goto("/mcp");
    await page.getByTestId("mcp-add-custom-server").click();
    await page
      .getByTestId("mcp-template-picker")
      .locator("summary")
      .filter({ hasText: /^JSON$/ })
      .click();
    await page.getByTestId("mcp-json").fill(
      JSON.stringify({
        mcpServers: {
          [name]: {
            command: "python",
            args: ["-c", `exec(${JSON.stringify(script)})`],
          },
        },
      }),
    );
    await page.getByTestId("mcp-json-preview").click();
    await expect(page.getByTestId("mcp-name")).toHaveValue(name);
    await capturePlatformEvidence(page, "mcp-stdio-json-preview", { name });
    const [saved] = await Promise.all([
      page.waitForResponse(
        (r) =>
          new URL(r.url()).pathname === "/api/mcp/servers" &&
          r.request().method() === "POST",
      ),
      page.getByTestId("mcp-save").click(),
    ]);
    expect(saved.status()).toBe(201);
    const server = await saved.json();
    sid = server.id;
    await page.reload();
    await page.locator(`[data-server-id="${sid}"]`).click();
    await page.getByTestId("mcp-test").click();
    await expect(page.getByTestId("mcp-test-result")).toContainText(
      "invoice_total",
      { timeout: 45_000 },
    );
    const panel = page.getByTestId("mcp-credentials");
    await panel.locator("summary").click();
    await expect(page.getByTestId("mcp-discovery-evidence")).toContainText(
      "ms",
    );
    await capturePlatformEvidence(page, "mcp-stdio-discovery", {
      name,
      tool: "invoice_total",
    });
    await info.attach("mcp-stdio-discovery", {
      body: await page.screenshot(),
      contentType: "image/png",
    });
    const secret = `test-${randomUUID()}`;
    await panel.locator("input").first().fill("INVOICE_TOKEN");
    await panel.locator('input[type="password"]').fill(secret);
    await panel.getByTestId("mcp-stage").click();
    await panel.getByTestId("mcp-activate-credential").click();
    const path = `/api/mcp/servers/${sid}/versions/${server.version_id}/authorization`;
    await expect
      .poll(async () => (await (await page.request.get(path)).json()).state)
      .toBe("configured");
    const [disconnected] = await Promise.all([
      page.waitForResponse(
        (r) =>
          new URL(r.url()).pathname === path &&
          r.request().method() === "DELETE",
      ),
      panel
        .getByRole("button", {
          name: label("RESOURCE$DISCONNECT_FOR_MY_ACCOUNT"),
        })
        .click(),
    ]);
    expect(disconnected.status()).toBe(204);
    const final = await page.request.get(path);
    expect((await final.json()).state).toBe("revoked");
    expect(await final.text()).not.toContain(secret);
    await expect(
      panel.getByRole("button", {
        name: label("RESOURCE$DISCONNECT_FOR_MY_ACCOUNT"),
      }),
    ).toHaveCount(0);
    await capturePlatformEvidence(page, "mcp-stdio-credential-revoked", {
      name,
    });
  } finally {
    if (sid)
      await expect(
        await page.request.delete(`/api/mcp/servers/${sid}`, { headers }),
      ).toBeOK();
  }
});
