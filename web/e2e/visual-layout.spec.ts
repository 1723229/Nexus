import { randomUUID } from "node:crypto";
import type { Locator, Page } from "@playwright/test";
import {
  capturePlatformEvidence,
  expect,
  label,
  login,
  test,
} from "./fixtures";

const narrow = { width: 390, height: 844 };
const wide = { width: 1440, height: 900 };
const themes = [
  { key: "light-plus", appearance: "light", viewport: wide },
  { key: "nexus-neo", appearance: "dark", viewport: narrow },
] as const;

async function openWithTheme(
  page: Page,
  path: string,
  theme: (typeof themes)[number],
) {
  await page.setViewportSize(theme.viewport);
  await page.evaluate(
    (key) => localStorage.setItem("nexus-color-theme", key),
    theme.key,
  );
  await page.goto(path);
  await expect(
    page.locator(
      `[data-agent-server-ui][data-color-theme="${theme.key}"] > [data-theme="${theme.appearance}"]`,
    ),
  ).toBeVisible();
}

async function expectNoClipping(element: Locator) {
  await expect(element).toBeVisible();
  await expect
    .poll(() => element.evaluate((node) => node.scrollWidth - node.clientWidth))
    .toBeLessThanOrEqual(1);
}

async function expectDialogFits(page: Page, shell: Locator, save: Locator) {
  await expectDialogInViewport(shell);
  await save.scrollIntoViewIfNeeded();
  await expect(save).toBeInViewport();
  await expectNoClipping(shell);
  await page.keyboard.press("Escape");
  await expect(shell).toBeHidden();
}

async function expectDialogInViewport(dialog: Locator) {
  await expect(dialog).toBeVisible();
  expect(
    await dialog.evaluate((node) => {
      const bounds = node.getBoundingClientRect();
      return (
        bounds.left >= 0 &&
        bounds.right <= innerWidth + 1 &&
        bounds.top >= 0 &&
        bounds.bottom <= innerHeight + 1
      );
    }),
  ).toBe(true);
}

test("localized customization navigation and editors fit the viewport", async ({
  page,
}) => {
  await login(page, "user");
  await page.evaluate(() => localStorage.setItem("i18nextLng", "zh-CN"));
  for (const theme of themes) {
    for (const [path, create, editor, save] of [
      ["/customize", "skill-add", "skill-editor", "skill-save"],
      ["/mcp", "mcp-add-custom-server", "mcp-custom-editor", "mcp-save"],
    ]) {
      await openWithTheme(page, path, theme);
      const filters = page.getByRole("group", {
        name: "适用范围",
        exact: true,
      });
      await expect(
        filters.getByRole("button", { name: "全部", exact: true }),
      ).toHaveAttribute("aria-pressed", "true");
      if (theme.viewport.width === wide.width) {
        await expect(page.getByTestId("sidebar-extensions-link")).toBeVisible();
      }
      await page.getByTestId(create).click();
      await expectNoClipping(page.getByTestId(editor));
      if (path === "/customize") {
        await page
          .getByTestId("skill-content")
          .fill("# 项目复盘\n\n- 核实交付结果");
        await expect(page.getByTestId("skill-editor-preview")).toContainText(
          "核实交付结果",
        );
      }
      const search = page.getByTestId(
        path === "/customize" ? "skill-search" : "mcp-search",
      );
      await expect(search).toHaveCount(0);
      if (theme.viewport.width === wide.width)
        await expect(page.getByTestId(save)).toBeInViewport({ ratio: 1 });
      await capturePlatformEvidence(page, `${editor}-${theme.appearance}`, {
        viewport: theme.viewport,
        locale: "zh-CN",
      });
      await page.getByTestId(save).scrollIntoViewIfNeeded();
      await expect(page.getByTestId(save)).toBeInViewport();
      if (theme.viewport.width === narrow.width)
        await capturePlatformEvidence(
          page,
          `${editor}-${theme.appearance}-actions`,
          {
            viewport: theme.viewport,
            locale: "zh-CN",
          },
        );
      if (path === "/mcp" && theme.viewport.width === wide.width) {
        const picker = page.getByTestId("mcp-template-picker");
        const filter = picker.getByTestId("mcp-template-search");
        await filter.fill("no-such-template");
        await expect(picker.getByRole("status")).toHaveText(
          label("COMMON$NO_RESULTS"),
        );
        await filter.fill("Github");
        await picker.getByRole("button", { name: /GitHub/ }).click();
        await expect(page.getByTestId("mcp-name")).toBeFocused();
        await expect(page.getByTestId("mcp-transport")).toHaveValue("http");
        await expect(page.getByTestId("mcp-url")).toHaveValue(
          "https://api.githubcopilot.com/mcp/",
        );
        await expect(page.getByTestId("mcp-command")).toHaveCount(0);
        await capturePlatformEvidence(page, "mcp-editor-http-template", {
          transport: "http",
        });
        await page.getByTestId("mcp-cancel").click();
        await page.getByTestId("confirm-button").click();
      } else {
        await page
          .getByTestId(path === "/customize" ? "skill-cancel" : "mcp-cancel")
          .click();
      }
      await expect(search).toBeVisible();
    }
  }
});

test("conversation layout menu stays inside the rail and returns keyboard focus", async ({
  page,
}) => {
  await login(page, "chatuser");
  await page.evaluate(() => localStorage.setItem("i18nextLng", "zh-CN"));
  for (const viewport of [wide, narrow, { width: 390, height: 560 }]) {
    await page.setViewportSize(viewport);
    await page.goto("/conversations");
    if (viewport.width < 768)
      await page.getByTestId("sidebar-mobile-menu-toggle").click();
    const header = page
      .getByTestId("older-conversations-summary")
      .filter({ visible: true });
    const trigger = header.getByTestId("conversation-layouts-toggle");
    const menu = header.getByTestId("conversation-layouts-menu");
    const tagFilters = menu.getByTestId("tag-filters-section");
    await trigger.press("Enter");
    const options = menu.getByRole("menuitemradio");
    await expect(options.first()).toBeFocused();
    await page.keyboard.press("ArrowDown");
    await expect(options.nth(1)).toBeFocused();
    await tagFilters.click();
    await expect(tagFilters).toHaveAttribute("aria-expanded", "true");
    await expectNoClipping(menu);
    await expect
      .poll(async () => {
        const bounds = await menu.boundingBox();
        const anchor = await header.boundingBox();
        return (
          !!bounds &&
          !!anchor &&
          bounds.x >= Math.max(0, anchor.x) &&
          bounds.x + bounds.width <=
            Math.min(viewport.width, anchor.x + anchor.width) &&
          bounds.y >= 0 &&
          bounds.y + bounds.height <= viewport.height
        );
      })
      .toBe(true);
    await capturePlatformEvidence(
      page,
      `conversation-layout-menu-${viewport.width}x${viewport.height}`,
      { viewport, keyboardNavigation: true },
    );
    await page.keyboard.press("Escape");
    await expect(menu).toBeHidden();
    await expect(trigger).toBeFocused();
    await trigger.click();
    if (viewport.height === 560) {
      const deleteAction = menu.getByTestId("delete-all-conversations");
      await deleteAction.scrollIntoViewIfNeeded();
      await expect(deleteAction).toBeInViewport({ ratio: 1 });
      await capturePlatformEvidence(
        page,
        "conversation-layout-menu-short-scrolled",
        { viewport },
      );
    }
    await menu.getByTestId("advanced-options-row").click();
    await page.getByTestId("advanced-options-close").click();
    await expect(menu).toBeHidden();
  }
});

test("the localized schedule form fits a mobile viewport with its actions reachable", async ({
  page,
}) => {
  await login(page, "user");
  await page.evaluate(() => localStorage.setItem("i18nextLng", "zh-CN"));
  for (const theme of themes) {
    await openWithTheme(page, "/automations", theme);
    await page.getByTestId("schedule-add").click();
    const editor = page.getByTestId("schedule-editor");
    await expectDialogInViewport(editor);
    await expectNoClipping(editor);
    await capturePlatformEvidence(page, `schedule-editor-${theme.appearance}`, {
      viewport: theme.viewport,
    });
    await page.getByTestId("schedule-save").scrollIntoViewIfNeeded();
    await expect(page.getByTestId("schedule-save")).toBeInViewport();
    await page.getByTestId("schedule-cancel").click();
    await expect(editor).toBeHidden();
  }
});

test("a long project title and description wrap, and its editor and missing state render", async ({
  page,
}) => {
  const { csrfToken } = await login(page, "user");
  const api = "/api/v1/projects";
  const headers = { "X-CSRF-Token": csrfToken };
  const name = `Visual-${randomUUID()}-${"x".repeat(52)}`;
  const description = `https://example.com/${"longsegment".repeat(110)}`;
  const created = await page.request.post(api, {
    headers,
    data: { name, description },
  });
  expect(created.status()).toBe(201);
  const { id } = await created.json();
  const path = `/projects/${id}`;
  try {
    for (const theme of themes) {
      await openWithTheme(page, path, theme);
      const title = page.getByTestId("project-title");
      await expect(title).toHaveText(name);
      await expectNoClipping(title);
      await expectNoClipping(page.getByText(description, { exact: true }));
      await expect(
        page.getByTestId("members-section").getByRole("listitem").first(),
      ).toBeVisible();
      await page.getByTestId("project-edit").click();
      await capturePlatformEvidence(
        page,
        `project-editor-${theme.appearance}`,
        { viewport: theme.viewport },
      );
      await expectDialogFits(
        page,
        page.getByTestId("project-form"),
        page.getByTestId("project-save"),
      );
    }
    await page.goto("/projects/not-a-project");
    await expect(
      page.getByTestId("project-missing").getByRole("link"),
    ).toHaveAttribute("href", "/projects");
  } finally {
    expect(
      (await page.request.delete(`${api}/${id}`, { headers })).status(),
    ).toBe(204);
  }
});

test("model administration dialogs fit the responsive theme", async ({
  page,
}) => {
  await login(page, "admin");
  for (const theme of themes) {
    await openWithTheme(page, "/manage/models", theme);
    const settings = page.getByTestId("global-model-settings");
    await settings
      .getByRole("button", { name: label("MODEL$ADD_PROVIDER") })
      .click();
    const editor = settings.locator("form");
    await expectNoClipping(editor);
    const save = editor.getByRole("button", { name: label("MODEL$SAVE") });
    await save.scrollIntoViewIfNeeded();
    await expect(save).toBeInViewport();
    await editor.getByRole("button", { name: label("MODEL$CANCEL") }).click();
    await expect(editor).toHaveCount(0);
  }
});

test("the Sandboxes page offers limits, running sandboxes and the log, and keeps image profiles hidden", async ({
  page,
}) => {
  await login(page, "admin");
  await openWithTheme(page, "/manage/models", themes[0]);
  const navigation = page.getByTestId("settings-navbar-desktop");
  await expect(navigation.locator('a[href="/manage/models"]')).toBeVisible();
  await expect(navigation.locator('a[href="/manage/sandbox"]')).toBeVisible();

  await page.getByTestId("command-menu-trigger").click();
  const commands = page.getByTestId("command-menu");
  await expect(
    commands.locator("#command-menu-option-admin-models"),
  ).toBeVisible();
  await page.keyboard.press("Escape");

  await navigation.locator('a[href="/manage/sandbox"]').click();
  await expect(page.getByTestId("sandbox-page")).toBeVisible();
  await expect(page.getByRole("tab")).toHaveCount(3);
  await expect(page.getByTestId("sandbox-add")).toHaveCount(0);
  await expect(page.getByTestId("sandbox-item")).toHaveCount(0);
});

test("a regular account sees the admin-only state at narrow width", async ({
  page,
}) => {
  await login(page, "user");
  await openWithTheme(page, "/manage/models", themes[1]);
  await expect(page).toHaveURL(/\/conversations$/);
  await expectNoClipping(page.getByTestId("new-chat"));
  await expect(page.getByTestId("settings-screen")).toHaveCount(0);
});
