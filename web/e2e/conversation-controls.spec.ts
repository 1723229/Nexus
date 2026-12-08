import { randomUUID } from "node:crypto";
import { readFile } from "node:fs/promises";
import type { Page } from "@playwright/test";
import {
  capturePlatformEvidence,
  test,
  expect,
  label,
  login,
} from "./fixtures";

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
    data: { conversation_id: id },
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
  await withConversation(page, async (cid) => {
    const id = (name: string) => page.getByTestId(name);
    const menu = id("conversation-layouts-toggle");
    for (const layout of ["recent-activity", "focused", "minimal"]) {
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
    await menu.click();
    await id("delete-all-conversations").click();
    await expect(id("confirm-button")).toBeVisible();
    await capturePlatformEvidence(
      page,
      "conversation-bulk-delete-confirmation",
      { confirmed: false },
    );
    await id("cancel-button").click();
    await expect(id("confirm-button")).toBeHidden();
    await expect(await page.request.get(`/api/conversations/${cid}`)).toBeOK();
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
  expect(paths).toContain("/customize");
  expect(paths).not.toContain("/mcp");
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
        .toBe(pathname === "/settings" ? "/settings/account" : pathname);
    });
  }
  for (const name of [
    "sidebar-conversations-link",
    "sidebar-extensions-link",
    "sidebar-automations-link",
    "sidebar-projects-link",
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
  await page.goto("/skills");
  await expect(page).toHaveURL(/\/customize$/);
  await id("extensions-tab-mcp").click();
  await expect(page).toHaveURL(/\/mcp$/);
  await id("extensions-tab-skills").click();
  await expect(page).toHaveURL(/\/customize$/);
});

test("workspace files can be refreshed, previewed, downloaded and opened in a separate tab", async ({
  page,
}) => {
  await withConversation(page, async (cid, note, headers) => {
    const id = (name: string) => page.getByTestId(name);
    const html = `<!doctype html>
<meta charset="utf-8">
<title>Release checklist</title>
<style>
  body { margin: 0; padding: 24px; background: #f4f7f6; color: #203331; font: 14px system-ui, sans-serif; }
  main { border: 1px solid #d9e3df; border-radius: 14px; padding: 18px; background: white; }
  h1 { margin: 0 0 12px; font-size: 23px; }
  ul { padding-inline-start: 20px; line-height: 1.7; }
  button { border: 0; border-radius: 8px; padding: 8px 14px; background: #216653; color: white; cursor: pointer; }
</style>
<main>
  <h1>Release checklist</h1>
  <ul><li>Review the scope</li><li>Verify the delivery</li><li>Record the sign-off</li></ul>
  <button onclick="this.textContent='Verified'">Ready</button>
</main>`;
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
    await expect(id("files-tab-content")).toContainText(
      label("FILES$NO_FILE_SELECTED"),
    );
    await capturePlatformEvidence(page, "workspace-no-file-selected", {
      hasFiles: true,
    });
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
    await capturePlatformEvidence(page, "real-workspace-html-preview", {
      previewInteracted: true,
    });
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
    await capturePlatformEvidence(page, "real-workspace-markdown-preview", {
      verifiedHtmlDownload: true,
      verifiedIndependentPreview: true,
    });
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
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(`/conversations/${cid}/panel`);
    await expect(id("conversation-mobile-panel-top")).toBeVisible();
    await expect(id("file-content-viewer-markdown")).toContainText(note);
    await expect(id("files-tab-tree-resize-handle")).toBeHidden();
    await expect(
      id("files-tab-content-mode-toggle-option-plain"),
    ).toBeInViewport();
    await id("files-tab-content-mode-toggle-option-plain").click();
    await expect(id("files-tab-content")).toContainText(note);
    await id("files-tab-content-mode-toggle-option-rich").click();
    await capturePlatformEvidence(page, "workspace-preview-mobile", {
      selectedFileRestored: true,
      sourceModeToggled: true,
    });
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
        `Create /workspace/summary.md and /workspace/preview.html using a file tool. Put ${token} in the visible text of both files. Then reply with exactly these three lines:\n${token}\n- [Summary](summary.md)\n- [Preview](preview.html)`,
      );
    await page.getByTestId("submit-button").click();
    const reply = page
      .getByTestId("agent-message")
      .filter({ hasText: token })
      .last();
    await expect(reply.getByTestId("read-aloud")).toBeVisible({
      timeout: 120_000,
    });
    await expect(reply.getByTestId("reply-workspace-file")).toHaveText([
      "summary.md",
      "preview.html",
    ]);
    for (const file of ["summary.md", "preview.html"]) {
      const response = await page.request.get(
        `/api/conversations/${cid}/workspace/${file}`,
      );
      await expect(response).toBeOK();
      expect(await response.text()).toContain(token);
    }
    const group = page
      .locator('[data-testid="event-group"][data-has-tools="true"]')
      .getByTestId("event-group-toggle")
      .last();
    if ((await group.getAttribute("aria-expanded")) !== "true")
      await group.click();
    await expect(group).toHaveAttribute("aria-expanded", "true");
    const details = page.locator(
      `[id="${await group.getAttribute("aria-controls")}"]`,
    );
    await expect(details).toBeVisible();
    await group.click();
    await expect(group).toHaveAttribute("aria-expanded", "false");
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
    await capturePlatformEvidence(page, "real-agent-output-and-copy", {
      files: ["summary.md", "preview.html"],
      clipboardVerified: true,
    });
    await reply
      .getByTestId("reply-workspace-file")
      .filter({ hasText: "summary.md" })
      .click();
    await expect(
      page.getByTestId("file-content-viewer-markdown"),
    ).toContainText(token);
    await capturePlatformEvidence(page, "real-agent-artifact-opened", {
      artifactOpenedFromReply: true,
    });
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
