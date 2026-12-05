import { randomUUID } from "node:crypto";
import { readFile } from "node:fs/promises";
import type { Page } from "@playwright/test";
import { test, expect, label, login } from "./fixtures";

async function withConversation(
  page: Page,
  run: (
    cid: string,
    note: string,
    headers: Record<string, string>,
  ) => Promise<void>,
) {
  const { csrfToken } = await login(page, "chatuser");
  const headers = { "X-CSRF-Token": csrfToken };
  const id = randomUUID();
  const api = `/api/conversations/${id}`;
  const created = await page.request.post("/api/conversations", {
    headers,
    data: { conversation_id: id, tags: { acpserver: "claude-code" } },
    timeout: 120_000,
  });
  expect(created.status()).toBe(201);
  try {
    const note = `Workspace note ${id}`;
    await expect(
      await page.request.post(`${api}/events`, {
        headers,
        data: {
          role: "user",
          content: [{ type: "text", text: note }],
          run: false,
        },
      }),
    ).toBeOK();
    await page.goto(`/conversations/${id}`);
    await expect(
      page.getByTestId("user-message").filter({ hasText: note }),
    ).toBeVisible({ timeout: 60_000 });
    await run(id, note, headers);
  } finally {
    await expect(await page.request.delete(api, { headers })).toBeOK();
  }
}

test("sidebar layouts, sort orders, metadata and age filters", async ({
  page,
}) => {
  await withConversation(page, async () => {
    const id = (name: string) => page.getByTestId(name);
    const menu = id("conversation-layouts-toggle");
    for (const layout of [
      "by-workspace",
      "recent-activity",
      "focused",
      "minimal",
    ]) {
      await test.step(`choose ${layout} layout`, async () => {
        await menu.click();
        const option = id(`layout-preset-${layout}`);
        await option.press("Enter");
        if (!(await option.isVisible())) await menu.click();
        await expect(option).toHaveAttribute("aria-checked", "true");
        await page.keyboard.press("Escape");
      });
    }
    await menu.click();
    await id("advanced-options-row").click();
    for (const option of [
      "organize-chronological",
      "organize-grouped",
      "sort-updated",
      "sort-created",
      "scope-relevant",
      "scope-all",
      "automation-filter-only",
      "automation-filter-hide",
      "automation-filter-all",
    ]) {
      await test.step(`select ${option}`, async () => {
        await id(option).press("Enter");
        await expect(id(option)).toHaveAttribute("aria-checked", "true");
      });
    }
    for (const name of [
      "toggle-show-archived",
      "toggle-repo-branch-metadata",
      "toggle-llm-profiles",
      "toggle-tags-metadata",
      "toggle-hover-metadata",
      "toggle-older-conversations",
    ]) {
      await test.step(`toggle and restore ${name}`, async () => {
        const control = id(name);
        const before = await control.getAttribute("aria-checked");
        expect(["true", "false"]).toContain(before);
        await control.press("Enter");
        await expect(control).toHaveAttribute(
          "aria-checked",
          String(before !== "true"),
        );
        await control.press("Enter");
        await expect(control).toHaveAttribute("aria-checked", before!);
      });
    }
    const age = id("older-conversation-cutoff").getByTestId("dropdown-trigger");
    for (const value of ["1h", "1d", "30d", "7d"]) {
      await test.step(`set age to ${value}`, async () => {
        await age.click();
        const option = id(`older-conversation-cutoff-${value}`);
        const expected = await option.innerText();
        await option.click();
        await expect(age).toHaveText(expected);
      });
    }
    await id("advanced-options-close").click();
    await expect(age).not.toBeVisible();
  });
});

test("Git actions and macros fill editable drafts without sending them", async ({
  page,
}) => {
  await withConversation(page, async (cid) => {
    const input = page.getByTestId("chat-input");
    const url = `/api/conversations/${cid}/events/count`;
    const before = await (await page.request.get(url)).json();
    for (const action of [
      "commit",
      "pull",
      "push",
      "create-pr",
      "create-new-branch",
    ]) {
      await test.step(`preview Git ${action}`, async () => {
        await input.fill("");
        await page.getByTestId("conversation-git-actions-toggle").click();
        await page
          .getByTestId(`conversation-git-actions-${action}`)
          .press("Enter");
        await expect(input).toHaveText(/\S.{10,}/);
      });
    }
    for (const name of [
      "increase-test-coverage-button",
      "fix-readme-button",
      "auto-merge-prs-button",
      "clean-dependencies-button",
    ]) {
      await test.step(`preview macro ${name}`, async () => {
        await input.fill("");
        await page.getByTestId("chat-plus-button").click();
        await page.getByTestId("macros-button").click();
        await page.getByTestId(name).click();
        await expect(input).toHaveText(/\S.{10,}/);
      });
    }
    expect(await (await page.request.get(url)).json()).toBe(before);
  });
});

test("rename, cancel destructive actions, and export the real conversation", async ({
  page,
}) => {
  await withConversation(page, async (cid, note) => {
    const id = (name: string) => page.getByTestId(name);
    const menu = id("conversation-name").getByTestId("ellipsis-button");
    const action = async (name: string) => {
      await menu.click();
      await id(name).press("Enter");
    };
    await action("rename-button");
    await id("conversation-name-input").fill("Discard this title");
    await id("conversation-name-input").press("Escape");
    await expect(id("conversation-name-title")).not.toHaveText(
      "Discard this title",
    );
    await action("rename-button");
    const title = `Notes ${cid.slice(0, 8)}`;
    await id("conversation-name-input").fill(title);
    await id("conversation-name-input").press("Enter");
    await expect(id("conversation-name-title")).toHaveText(title);
    await page.reload();
    await expect(id("conversation-name-title")).toHaveText(title);
    for (const name of ["stop-button", "delete-button"]) {
      await test.step(`cancel ${name}`, async () => {
        await action(name);
        await id("cancel-button").click();
        await expect(id("chat-input")).toBeEditable();
      });
    }
    for (const name of [
      "cancel-transcript-export",
      "close-transcript-export-modal",
    ]) {
      await action("export-transcript-button");
      await id(name).click();
      await expect(id("transcript-export-modal")).not.toBeVisible();
    }
    for (const format of ["markdown", "html"]) {
      await test.step(`download ${format}`, async () => {
        await action("export-transcript-button");
        const modal = id("transcript-export-modal");
        await modal.locator(`input[value="${format}"]`).check();
        const [download] = await Promise.all([
          page.waitForEvent("download"),
          id("confirm-transcript-export").click(),
        ]);
        expect(await readFile((await download.path())!, "utf8")).toContain(
          note,
        );
      });
    }
    await menu.click();
    const [archive] = await Promise.all([
      page.waitForEvent("download"),
      id("download-trajectory-button").click(),
    ]);
    expect(
      (await readFile((await archive.path())!)).subarray(0, 2).toString(),
    ).toBe("PK");
  });
});

test("command search, destinations, sidebar navigation and narrow-screen return", async ({
  page,
}) => {
  await login(page, "chatuser");
  await page.goto("/conversations");
  const id = (name: string) => page.getByTestId(name);
  const collapse = id("sidebar-collapse-toggle");
  const before = await collapse.getAttribute("aria-label");
  await collapse.click();
  await expect(collapse).not.toHaveAttribute("aria-label", before!);
  await collapse.locator("..").hover();
  await collapse.click();
  await page.keyboard.press("Control+k");
  const palette = page.getByRole("dialog", { name: "Command menu" });
  const search = palette.getByRole("combobox");
  const options = palette.getByRole("option");
  await expect(options.first()).toBeVisible();
  const all = await options.count();
  await search.fill("MCP");
  await expect.poll(() => options.count()).toBeLessThan(all);
  await expect(options.first()).toBeVisible();
  await search.fill("");
  await expect(options).toHaveCount(all);
  await page.keyboard.press("Escape");
  await expect(search).not.toBeVisible();

  await id("command-menu-trigger").click();
  const links = palette.locator('a[role="option"]');
  const paths = await links.evaluateAll((items) =>
    items.map((item) => (item as HTMLAnchorElement).pathname),
  );
  expect(paths).toContain("/projects");
  expect(paths).toContain("/mcp");
  await page.keyboard.press("Escape");
  for (const pathname of new Set(paths)) {
    await test.step(`command palette opens ${pathname}`, async () => {
      await id("command-menu-trigger").click();
      await links
        .and(page.locator(`[href="${pathname}"]`))
        .first()
        .click();
      await expect
        .poll(() => new URL(page.url()).pathname)
        .toBe(pathname === "/settings" ? "/settings/llm" : pathname);
    });
  }
  for (const name of [
    "sidebar-conversations-link",
    "sidebar-skills-link",
    "sidebar-automations-link",
    "sidebar-projects-link",
    "settings-link",
  ]) {
    await test.step(`follow ${name}`, async () => {
      const link = id(name);
      const target = await link.getAttribute("href");
      expect(target).toBeTruthy();
      await link.click();
      await expect.poll(() => new URL(page.url()).pathname).toContain(target!);
    });
  }
  await page.setViewportSize({ width: 390, height: 844 });
  for (const pathname of ["/skills", "/mcp"]) {
    await page.goto(pathname);
    await id("sidebar-mobile-back-button").click();
    await expect(page).toHaveURL(/\/customize$/);
    await page.locator("main").last().locator(`a[href="${pathname}"]`).click();
    await expect.poll(() => new URL(page.url()).pathname).toBe(pathname);
  }
});

test("workspace files can be refreshed, previewed, downloaded and opened in a separate tab", async ({
  page,
}) => {
  await withConversation(page, async (cid, note, headers) => {
    const id = (name: string) => page.getByTestId(name);
    const html =
      "<button onclick=\"this.textContent='Verified'\">Ready</button>";
    for (const [name, data, mimeType] of [
      ["preview.html", html, "text/html"],
      ["note.md", note, "text/markdown"],
    ]) {
      await expect(
        await page.request.post(
          `/api/conversations/${cid}/file/upload?path=${encodeURIComponent("/workspace/" + name)}`,
          {
            headers,
            multipart: { file: { name, mimeType, buffer: Buffer.from(data) } },
          },
        ),
      ).toBeOK();
    }
    const panel = id("right-panel-toggle");
    if ((await panel.getAttribute("aria-pressed")) !== "true")
      await panel.click();
    const files = id("conversation-tab-files");
    if ((await files.getAttribute("aria-selected")) !== "true")
      await files.click();
    await expect(panel).toHaveAttribute("aria-pressed", "true");
    const tree = id("files-tab-tree");
    const refresh = id("files-tab-refresh");
    await Promise.all([
      page.waitForResponse(
        (r) =>
          new URL(r.url()).pathname === `/api/conversations/${cid}/file/list` &&
          r.ok(),
      ),
      refresh.click(),
    ]);
    await expect(refresh).toBeEnabled();
    await tree.getByText("preview.html", { exact: true }).click();
    await id("file-content-viewer-iframe").evaluate(async (frame) => {
      const panel = frame.closest('[role="tabpanel"]');
      if (panel)
        await Promise.all(
          panel.getAnimations({ subtree: true }).map((a) => a.finished),
        );
    });
    const button = page
      .frameLocator('[data-testid="file-content-viewer-iframe"]')
      .getByRole("button");
    await button.click();
    await expect(button).toHaveText("Verified");
    const [file] = await Promise.all([
      page.waitForEvent("download"),
      id("files-tab-download").click(),
    ]);
    expect(await readFile((await file.path())!, "utf8")).toBe(html);
    const [popup] = await Promise.all([
      page.waitForEvent("popup"),
      id("files-tab-open-in-new-window").click(),
    ]);
    try {
      const independent = popup.getByRole("button", { name: "Ready" });
      await independent.click();
      await expect(
        popup.getByRole("button", { name: "Verified" }),
      ).toBeVisible();
    } finally {
      await popup.close();
    }
    await tree.getByText("note.md", { exact: true }).click();
    await expect(id("file-content-viewer-markdown")).toContainText(note);
    await id("file-quick-row-tree-toggle").click();
    await expect(tree).not.toBeVisible();
    await id("file-quick-row-tree-toggle").click();
    await expect(tree).toBeVisible();
    await id("file-discovery-settings").click();
    const modal = id("file-discovery-settings-modal");
    const limit = modal.locator('input[type="number"]');
    const original = await limit.inputValue();
    await limit.fill("-1");
    expect(
      await limit.evaluate((node) =>
        (node as HTMLInputElement).checkValidity(),
      ),
    ).toBe(false);
    await modal.getByRole("button", { name: /cancel|取消/i }).click();
    await id("file-discovery-settings").click();
    await expect(limit).toHaveValue(original);
    await modal.getByRole("button", { name: /默认|default|預設/i }).click();
    await modal.locator('button[type="submit"]').click();
    await expect(modal).not.toBeVisible();
  });
});

test("sidebar tags persist, reject a duplicate and can be removed", async ({
  page,
}) => {
  await withConversation(page, async (cid) => {
    const id = (name: string) => page.getByTestId(name);
    const row = page.locator(`a[href^="/conversations/${cid}"]`).first();
    const tags = async () => {
      await row.hover();
      await row.getByTestId("ellipsis-button").click();
      await id("edit-tags-button").click();
    };
    await tags();
    await id("new-tag-key-input").fill("qa");
    await id("new-tag-value-input").fill("browser");
    await id("add-tag-button").click();
    await expect(id("edit-tag-row-qa")).toBeVisible();
    await id("new-tag-key-input").fill("qa");
    await id("new-tag-value-input").fill("duplicate");
    await id("add-tag-button").click();
    await expect(id("edit-tags-error")).toBeVisible();
    await id("new-tag-key-input").fill("");
    await id("new-tag-value-input").fill("");
    await id("confirm-button").click();
    await page.reload();
    await tags();
    await expect(id("edit-tag-row-qa")).toContainText("browser");
    await id("remove-tag-qa").click();
    await id("confirm-button").click();
    await page.reload();
    await tags();
    await expect(id("edit-tag-row-qa")).toHaveCount(0);
    await id("cancel-button").click();
  });
});

test("the assistant creates two workspace artifacts and its visible reply can be copied", async ({
  page,
  baseURL,
}) => {
  await withConversation(page, async (cid) => {
    const token = `ART-${randomUUID().slice(0, 8)}`;
    await page
      .getByTestId("chat-input")
      .fill(
        `Create /workspace/summary.md and /workspace/preview.html using a file tool. Put ${token} in the visible text of both files. Reply with only the token.`,
      );
    await page.getByTestId("submit-button").click();
    const reply = page
      .getByTestId("agent-message")
      .filter({ hasText: token })
      .last();
    await expect(reply.getByTestId("read-aloud")).toBeVisible({
      timeout: 120_000,
    });
    for (const file of ["summary.md", "preview.html"]) {
      const response = await page.request.get(
        `/api/conversations/${cid}/workspace/${file}`,
      );
      await expect(response).toBeOK();
      expect(await response.text()).toContain(token);
    }
    const group = page.getByTestId("event-group-toggle").first();
    const initial = await group.getAttribute("aria-label");
    await group.click();
    await expect(group).not.toHaveAttribute("aria-label", initial!);
    const details = page.getByRole("button", {
      name: /^(展开|展開|expand)$/i,
    });
    await expect(details.first()).toBeVisible();
    const detailCount = await details.count();
    for (let i = 0; i < detailCount; i++) await details.first().click();
    await expect(
      page.getByRole("button", { name: /^(收起|摺疊|collapse)$/i }).first(),
    ).toBeVisible();
    await group.click();
    await page
      .context()
      .grantPermissions(["clipboard-read", "clipboard-write"], {
        origin: new URL(baseURL!).origin,
      });
    await reply.hover();
    await reply.getByTestId("copy-to-clipboard").click();
    await expect
      .poll(() => page.evaluate(() => navigator.clipboard.readText()))
      .toContain(token);
    for (const format of ["markdown", "html"]) {
      for (const [toolDetails, timestamps] of [
        [false, false],
        [false, true],
        [true, false],
        [true, true],
      ]) {
        await test.step(`${format}: tool details ${toolDetails}, timestamps ${timestamps}`, async () => {
          await page
            .getByTestId("conversation-name")
            .getByTestId("ellipsis-button")
            .click();
          await page.getByTestId("export-transcript-button").click();
          const modal = page.getByTestId("transcript-export-modal");
          await modal.locator(`input[value="${format}"]`).check();
          await modal
            .getByRole("checkbox", {
              name: label("TRANSCRIPT_EXPORT$INCLUDE_TOOL_DETAILS"),
            })
            .setChecked(toolDetails);
          await modal
            .getByRole("checkbox", {
              name: label("TRANSCRIPT_EXPORT$INCLUDE_TIMESTAMPS"),
            })
            .setChecked(timestamps);
          const [download] = await Promise.all([
            page.waitForEvent("download"),
            modal.getByTestId("confirm-transcript-export").click(),
          ]);
          const body = await readFile((await download.path())!, "utf8");
          expect(body).toContain(token);
          expect(body.includes("<details>")).toBe(toolDetails);
          const dated =
            format === "markdown"
              ? /<sub>\d{4}-\d{2}/
              : /<time datetime="\d{4}-\d{2}/;
          expect(dated.test(body)).toBe(timestamps);
        });
      }
    }
  });
});
