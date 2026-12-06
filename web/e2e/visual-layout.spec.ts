import { randomUUID } from "node:crypto";
import type { Locator, Page } from "@playwright/test";
import { expect, label, login, test } from "./fixtures";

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
      const search = page.getByTestId(
        path === "/customize" ? "skill-search" : "mcp-search",
      );
      await expect(search).toHaveCount(0);
      await page.getByTestId(save).scrollIntoViewIfNeeded();
      await expect(page.getByTestId(save)).toBeInViewport();
      await page
        .getByTestId(path === "/customize" ? "skill-cancel" : "mcp-cancel")
        .click();
      await expect(search).toBeVisible();
    }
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
    data: { name, description, visibility: "private" },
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

test("sandbox profile management is hidden from navigation and its old URL", async ({
  page,
}) => {
  await login(page, "admin");
  await openWithTheme(page, "/manage/models", themes[0]);
  const navigation = page.getByTestId("settings-navbar-desktop");
  await expect(navigation.locator('a[href="/manage/models"]')).toBeVisible();
  await expect(navigation.locator('a[href="/manage/sandbox"]')).toHaveCount(0);

  await page.getByTestId("command-menu-trigger").click();
  const commands = page.getByTestId("command-menu");
  await expect(
    commands.locator("#command-menu-option-admin-models"),
  ).toBeVisible();
  await expect(
    commands.locator("#command-menu-option-admin-sandbox"),
  ).toHaveCount(0);
  await page.keyboard.press("Escape");

  await page.goto("/manage/sandbox");
  await expect(page.getByTestId("not-found-screen")).toBeVisible();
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
