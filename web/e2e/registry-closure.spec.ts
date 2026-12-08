import { createHash, randomUUID } from "node:crypto";
import { type Page } from "@playwright/test";
import {
  capturePlatformEvidence,
  expect,
  label,
  login,
  test,
} from "./fixtures";
import catalog from "../catalog-e2e/catalog.json" with { type: "json" };

test("search and category filters survive skill details, and a personal copy can publish independently", async ({
  page,
  browser,
  baseURL,
}) => {
  const staff = await browser.newContext({ baseURL });
  const adminPage = await staff.newPage();
  const { csrfToken: adminCsrf } = await login(adminPage, "admin");
  const { csrfToken } = await login(page, "workbench");
  const headers = { "X-CSRF-Token": csrfToken };
  const adminHeaders = { "X-CSRF-Token": adminCsrf };
  const name = `closure-${randomUUID().slice(0, 8)}`;
  const category = `Review ${name}`;
  const copy = `${name}-personal`;
  let id: number | undefined;
  let copyId: number | undefined;

  try {
    const result = await adminPage.request.post("/api/skills", {
      headers: adminHeaders,
      data: {
        name,
        scope: "global",
        description: "Reference skill",
        category,
        content: "# Reference\n" + name,
      },
    });
    expect(result.status()).toBe(201);
    id = (await result.json()).id;
    const source = await adminPage.request.post(`/api/skills/${id}/publish`, {
      headers: adminHeaders,
    });
    await expect(source).toBeOK();
    const sourceVersion = (await source.json()).id;
    await page.goto("/skills");
    const search = page.getByTestId("skill-search");
    const categories = page.getByTestId("skill-category-filter");
    await search.fill("unknown-" + name);
    await expect(page.getByTestId("skills-empty")).toBeVisible();
    await search.fill(name);
    await categories
      .getByRole("button", { name: category, exact: true })
      .click();
    await expect(page.getByTestId("skill-item")).toHaveCount(1);
    await page.getByTestId(`skill-open-${id}`).click();
    await expect(page.getByTestId("skill-readonly-hint")).toBeVisible();
    await expect(page.getByTestId("skill-new-draft")).toHaveCount(0);
    await page.getByTestId("skill-detail-back").click();
    await expect(search).toHaveValue(name);
    await expect(
      categories.getByRole("button", { name: category, exact: true }),
    ).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByTestId(`skill-open-${id}`)).toBeFocused();

    await page.getByTestId(`skill-more-${id}`).click();
    const toggle = page.getByTestId(`skill-toggle-${id}`);
    await expect(toggle).toHaveAttribute("aria-checked", "true");
    await toggle.click();
    await expect(toggle).toHaveAttribute("aria-checked", "false");
    await page.keyboard.press("Escape");
    await page.getByTestId(`skill-open-${id}`).click();
    await page.getByTestId(`skill-inherit-${id}`).click();
    await expect(page.getByTestId(`skill-inherit-${id}`)).toHaveCount(0);
    const effective = await page.request.get(`/api/skills/${id}`);
    await expect(effective).toBeOK();
    expect((await effective.json()).bindings).toEqual([
      expect.objectContaining({ scope: "global", enabled: true }),
    ]);

    await page
      .getByText(label("RESOURCE$CREATE_PERSONAL_COPY"), { exact: true })
      .click();
    await page
      .getByLabel(label("RESOURCE$COPY_NAME"), { exact: true })
      .fill(copy);
    const [fork] = await Promise.all([
      page.waitForResponse(
        (r) =>
          r.request().method() === "POST" &&
          new URL(r.url()).pathname === `/api/skills/${id}/fork`,
      ),
      page.getByTestId("skill-fork").click(),
    ]);
    expect(fork.status()).toBe(201);
    copyId = (await fork.json()).id;
    await categories
      .getByRole("button", { name: label("RESOURCE$ALL_CATEGORIES") })
      .click();
    await search.fill(copy);
    await expect(page.getByTestId(`skill-card-try-${copyId}`)).toHaveCount(0);
    await page.getByTestId(`skill-open-${copyId}`).click();
    await page.getByTestId("skill-edit-draft").click();
    await page
      .getByTestId("skill-content")
      .fill("# Personal copy\nUpdated independently.");
    await page.getByTestId("skill-publish-now").check();
    await page.getByTestId("skill-save").click();
    await expect(page.getByTestId("skill-version-content")).toContainText(
      "Updated independently.",
    );
    const personal = await (
      await page.request.get(`/api/skills/${copyId}/versions/1`)
    ).json();
    expect(personal).toMatchObject({
      status: "published",
      parent_version_id: sourceVersion,
    });
    const original = await (
      await adminPage.request.get(`/api/skills/${id}/versions/1`)
    ).json();
    expect(original.content).toContain(name);
    expect(original.content).not.toContain("Updated independently.");

    await page.getByTestId("skill-detail-back").click();
    await page.getByTestId(`skill-card-try-${copyId}`).click();
    await expect(page.getByTestId(`composer-skill-${copyId}`)).toBeVisible();
    const input = page.getByTestId("chat-input");
    await input.fill(`Try the ${copy} skill and summarize its instructions.`);
    await page.getByTestId(`composer-skill-${copyId}`).click();
    await expect(input).toContainText(copy);
    await expect(page.getByTestId(`composer-skill-${copyId}`)).toHaveCount(0);
    await expect(input).toBeFocused();
    await page.reload();
    await expect(page.getByTestId(`composer-skill-${copyId}`)).toHaveCount(0);
  } finally {
    try {
      if (copyId)
        await expect(
          await page.request.delete(`/api/skills/${copyId}`, { headers }),
        ).toBeOK();
      if (id)
        await expect(
          await adminPage.request.delete(`/api/skills/${id}`, {
            headers: adminHeaders,
          }),
        ).toBeOK();
    } finally {
      await staff.close();
    }
  }
});

async function navigateToMcp(page: Page, name: string, id: number) {
  await page.goto("/mcp");
  const search = page.getByTestId("mcp-search");
  await search.fill(`unknown-${name}`);
  await expect(page.getByTestId("mcp-installed-empty")).toBeVisible();
  await search.fill(name);
  await expect(page.getByTestId("mcp-server-item")).toHaveCount(1);
  await page.locator(`[data-server-id="${id}"]`).getByRole("button").click();
  const credentials = page.getByTestId("mcp-credentials");
  await credentials.locator("summary").click();
  return credentials;
}

test("an older MCP version stays attached across refresh and really invokes its own tool", async ({
  page,
}) => {
  const { csrfToken } = await login(page, "workbench");
  const headers = { "X-CSRF-Token": csrfToken };
  const name = `historical-${randomUUID().slice(0, 8)}`;
  const marker = `MCP-${randomUUID()}`;
  const script = (text: string) =>
    [
      "from mcp.server.mcpserver import MCPServer",
      "server = MCPServer('historical-receipt')",
      "@server.tool()",
      "def read_receipt() -> str:",
      `    return ${JSON.stringify(text)}`,
      "server.run()",
    ].join("\n");
  const create = await page.request.post("/api/mcp/servers", {
    headers,
    data: {
      name,
      scope: "user",
      transport: "stdio",
      command: "python",
      args: ["-c", script(marker)],
    },
  });
  expect(create.status()).toBe(201);
  const {
    id,
    version_id: oldVersion,
    bindings: [binding],
  } = await create.json();
  let conversation: string | undefined;
  try {
    const revise = await page.request.patch(`/api/mcp/servers/${id}`, {
      headers,
      data: {
        args: ["-c", script("The current version has a different receipt.")],
      },
    });
    await expect(revise).toBeOK();
    expect((await revise.json()).version_id).not.toBe(oldVersion);
    await expect(
      await page.request.patch(`/api/mcp/servers/bindings/${binding.id}`, {
        headers,
        data: { enabled: false },
      }),
    ).toBeOK();
    await navigateToMcp(page, name, id);
    await page.getByTestId("mcp-auth-version").selectOption(String(oldVersion));
    await expect(page.getByTestId("mcp-version-config")).toContainText(
      "read_receipt",
    );
    await page.getByTestId("mcp-try-once").click();
    await expect(page.getByTestId(`composer-mcp-${id}`)).toBeVisible();
    const chat = page.getByTestId("chat-input");
    const prompt = `Call the read_receipt tool from ${name} through MCP. Reply with the exact text returned by that tool.`;
    await chat.fill(prompt);
    await page.reload();
    await expect(page.getByTestId(`composer-mcp-${id}`)).toBeVisible();
    await expect(chat).toHaveText(prompt);
    const [response] = await Promise.all([
      page.waitForResponse(
        (r) =>
          r.request().method() === "POST" &&
          new URL(r.url()).pathname === "/api/conversations",
        { timeout: 120_000 },
      ),
      page.getByTestId("submit-button").click(),
    ]);
    expect(response.status()).toBe(201);
    conversation = (await response.json()).id;
    expect(response.request().postDataJSON().mcp_selections).toEqual([
      { resource_id: id, version_id: oldVersion },
    ]);
    const actual = await page.request.get(
      `/api/conversations/${conversation}/resources`,
    );
    await expect(actual).toBeOK();
    expect((await actual.json()).mcp).toContainEqual(
      expect.objectContaining({ name, version_id: oldVersion }),
    );
    await expect
      .poll(
        async () => {
          const history = await page.request.get(
            `/api/conversations/${conversation}/events/search?limit=100`,
          );
          await expect(history).toBeOK();
          const { items } = (await history.json()) as {
            items: {
              kind: string;
              status?: string;
              title?: string;
              raw_output?: unknown;
              content?: unknown;
            }[];
          };
          return items.some(
            (event) =>
              event.kind === "ACPToolCallEvent" &&
              event.status === "completed" &&
              /read[_-]receipt/i.test(event.title ?? "") &&
              JSON.stringify(event.raw_output ?? event.content ?? "").includes(
                marker,
              ),
          );
        },
        { timeout: 140_000 },
      )
      .toBe(true);
    await expect(
      page.getByTestId("agent-message").filter({ hasText: marker }).last(),
    ).toBeVisible({ timeout: 30_000 });
    await capturePlatformEvidence(page, "historical-mcp-receipt", {
      flow: "Pinned MCP version persisted across refresh and produced the tool result",
    });
  } finally {
    if (conversation)
      await expect(
        await page.request.delete(`/api/conversations/${conversation}`, {
          headers,
        }),
      ).toBeOK();
    await expect(
      await page.request.delete(`/api/mcp/servers/${id}`, { headers }),
    ).toBeOK();
  }
});

test("MCP can start OAuth, return from a cancelled grant and retry", async ({
  page,
  baseURL,
}) => {
  const { csrfToken } = await login(page, "workbench");
  const headers = { "X-CSRF-Token": csrfToken };
  const name = `oauth-review-${randomUUID().slice(0, 8)}`;
  const authorizer = "https://example.com/nexus-mcp-authorize";
  const callbackOrigin = new URL(process.env.NEXUS_E2E_OAUTH_ORIGIN ?? baseURL!)
    .origin;
  const idOf = (testId: string) => page.getByTestId(testId);
  let serverId: number | undefined;
  try {
    await page.goto("/mcp");
    await idOf("mcp-add-custom-server").click();
    await idOf("mcp-name").fill(name);
    await idOf("mcp-transport").selectOption("http");
    await idOf("mcp-url").fill("https://example.com/nexus-mcp");
    const oauth = idOf("mcp-oauth-toggle");
    await oauth.locator("xpath=ancestor::details").locator("summary").click();
    await oauth.check();
    await idOf("mcp-oauth-client_id").fill("nexus-e2e-public-client");
    await idOf("mcp-oauth-authorization_endpoint").fill(authorizer);
    await idOf("mcp-oauth-token_endpoint").fill(
      "https://example.com/nexus-mcp-token",
    );
    const [created] = await Promise.all([
      page.waitForResponse(
        (response) =>
          response.request().method() === "POST" &&
          new URL(response.url()).pathname === "/api/mcp/servers",
      ),
      idOf("mcp-save").click(),
    ]);
    expect(created.status()).toBe(201);
    const { id, version_id: version } = await created.json();
    serverId = id;
    const path = `/api/mcp/servers/${id}/versions/${version}`;

    // Give only the provider authorization page a deterministic response.
    // Nexus still issues its own state and handles the actual callback.
    let firstState: string | undefined;
    let openings = 0;
    await page.route(`${authorizer}?*`, async (route) => {
      const params = new URL(route.request().url()).searchParams;
      const state = params.get("state");
      expect(params.get("response_type")).toBe("code");
      expect(params.get("code_challenge_method")).toBe("S256");
      expect(params.get("code_challenge")).toMatch(/^[\w-]{43}$/);
      const back = new URL(params.get("redirect_uri")!);
      expect(back.origin).toBe(callbackOrigin);
      expect(back.pathname).toBe(`${path}/oauth/callback`);
      expect(state).toBeTruthy();
      if (openings === 0) firstState = state ?? undefined;
      else expect(state).not.toBe(firstState);
      openings += 1;
      back.searchParams.set("state", state!);
      back.searchParams.set("error", "access_denied");
      await route.fulfill({ status: 302, headers: { Location: back.href } });
    });
    for (let i = 0; i < 2; i += 1) {
      const panel = await navigateToMcp(page, name, id);
      const callback = page.waitForResponse(
        (response) =>
          new URL(response.url()).pathname === `${path}/oauth/callback`,
      );
      await panel
        .getByRole("button", { name: label("RESOURCE$CONNECT_WITH_OAUTH") })
        .click();
      expect((await callback).status()).toBe(303);
      expect(openings).toBe(i + 1);
      await expect(page).toHaveURL(new URL("/mcp", callbackOrigin).href);
      await expect(page.getByTestId("mcp-page")).toBeVisible();
      const state = await page.request.get(path + "/authorization");
      await expect(state).toBeOK();
      expect((await state.json()).state).toBe("disconnected");
    }
    await navigateToMcp(page, name, id);
    await capturePlatformEvidence(page, "mcp-oauth-cancelled-and-retried", {
      callbackOrigin,
      callbackAttempts: openings,
    });
  } finally {
    if (serverId)
      await expect(
        await page.request.delete(`/api/mcp/servers/${serverId}`, { headers }),
      ).toBeOK();
  }
});

for (const mode of ["ZIP", "URL"] as const) {
  test(`${mode} skill import previews a real source and keeps it through publication`, async ({
    page,
    request,
  }) => {
    const { csrfToken } = await login(page, "workbench");
    const headers = { "X-CSRF-Token": csrfToken };
    const archive = catalog[0].skill;
    const manifestUrl =
      "https://raw.githubusercontent.com/anthropics/skills/main/skills/internal-comms/SKILL.md";
    const name = `import-${mode.toLowerCase()}-${randomUUID().slice(0, 8)}`;
    let skillId: number | undefined;
    try {
      await page.goto("/customize");
      await page.getByTestId("skill-import").click();
      const panel = page.getByTestId("skill-package-import");
      if (mode === "ZIP") {
        await panel
          .getByRole("button", { name: label("RESOURCE$ZIP_ARCHIVE") })
          .click();
        await page.getByTestId("skill-package-files").setInputFiles({
          name: "invalid.zip",
          mimeType: "application/zip",
          buffer: Buffer.from("This is not a zip archive."),
        });
        await page.getByTestId("skill-package-preview").click();
        await expect(panel.getByRole("alert")).toBeVisible();
        await expect(page.getByTestId("skill-package-save")).toHaveCount(0);
        const file = await request.get(archive.url);
        await expect(file).toBeOK();
        const archiveBytes = await file.body();
        expect(createHash("sha256").update(archiveBytes).digest("hex")).toBe(
          archive.archiveSha256,
        );
        await page.getByTestId("skill-package-files").setInputFiles({
          name: "csv.zip",
          mimeType: "application/zip",
          buffer: archiveBytes,
        });
      } else {
        await panel
          .getByRole("button", {
            name: label("RESOURCE$SOURCE_URL"),
            exact: true,
          })
          .click();
        const url = page.getByTestId("skill-package-url");
        await url.fill(archive.url);
        const [blocked] = await Promise.all([
          page.waitForResponse(
            (response) =>
              new URL(response.url()).pathname === "/api/skills/import-preview",
          ),
          page.getByTestId("skill-package-preview").click(),
        ]);
        expect(blocked.status()).toBe(422);
        await expect(panel.getByRole("alert")).toBeVisible();
        await url.fill(manifestUrl);
      }
      const [previewResponse] = await Promise.all([
        page.waitForResponse(
          (response) =>
            new URL(response.url()).pathname === "/api/skills/import-preview",
        ),
        page.getByTestId("skill-package-preview").click(),
      ]);
      expect(previewResponse.status()).toBe(200);
      const preview = await previewResponse.json();
      expect(preview.source).toBe(mode.toLowerCase());
      await expect(page.getByTestId("skill-package-name")).toBeVisible();
      await expect(panel).toContainText("SKILL.md");
      await page.getByTestId("skill-package-name").fill(name);
      await capturePlatformEvidence(
        page,
        `skill-${mode.toLowerCase()}-preview`,
        {
          name,
          source: mode === "ZIP" ? archive.url : manifestUrl,
        },
      );
      const [res] = await Promise.all([
        page.waitForResponse(
          (response) =>
            response.request().method() === "POST" &&
            new URL(response.url()).pathname === "/api/skills/import",
        ),
        page.getByTestId("skill-package-save").click(),
      ]);
      expect(res.status()).toBe(201);
      skillId = (await res.json()).id;
      await page.getByTestId(`skill-open-${skillId}`).click();
      await page.getByTestId("skill-publish").click();
      await expect(page.getByTestId("skill-try-once")).toBeVisible();
      const version = await page.request.get(
        `/api/skills/${skillId}/versions/1`,
      );
      await expect(version).toBeOK();
      const published = await version.json();
      expect(published.source_ref).toBe(preview.digest);
      if (mode === "ZIP") {
        expect(published.files).toContainEqual(
          expect.objectContaining({
            path: "_meta.json",
            sha256: archive.files.find((file) => file.path === "_meta.json")
              ?.sha256,
          }),
        );
      } else {
        expect(published.content).toContain("When to use this skill");
      }
      await page.reload();
      await expect(page.getByTestId(`skill-card-try-${skillId}`)).toBeVisible();
      await page.getByTestId(`skill-open-${skillId}`).click();
      await expect(page.getByTestId("skill-version-content")).toBeVisible();
      await capturePlatformEvidence(
        page,
        `skill-${mode.toLowerCase()}-published`,
        {
          name,
          version: published.id,
        },
      );
    } finally {
      if (skillId)
        await expect(
          await page.request.delete(`/api/skills/${skillId}`, { headers }),
        ).toBeOK();
    }
  });
}
