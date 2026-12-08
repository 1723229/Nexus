import { randomUUID } from "node:crypto";
import { type Page } from "@playwright/test";
import { capturePlatformEvidence, expect, login, test } from "./fixtures";

test("choose, remove, restore and invoke skills from the composer", async ({
  page,
}) => {
  test.setTimeout(240_000);
  const { csrfToken } = await login(page, "user");
  const headers = { "X-CSRF-Token": csrfToken };
  const suffix = randomUUID().slice(0, 6);
  const marker = `HANDOFF-${randomUUID()}`;
  const skills: number[] = [];
  let cid: string | undefined;
  const input = page.getByTestId("chat-input");
  const menu = page.getByTestId("slash-command-menu");
  const tags = input.getByTestId("inline-skill-tag");
  const name = (key: string) => `${key}-${suffix}`;

  async function addSkill(key: string, description: string, content: string) {
    await page.getByTestId("sidebar-extensions-link").click();
    await page.getByTestId("skill-add").click();
    await page.getByTestId("skill-name").fill(name(key));
    await page.getByTestId("skill-description").fill(description);
    await page.getByTestId("skill-content").fill(content);
    await page.getByTestId("skill-publish-now").check();
    const [response] = await Promise.all([
      page.waitForResponse(
        (r) =>
          new URL(r.url()).pathname === "/api/skills" &&
          r.request().method() === "POST",
      ),
      page.getByTestId("skill-save").click(),
    ]);
    expect(response.status()).toBe(201);
    const skill = await response.json();
    skills.push(skill.id);
    await expect(page.getByTestId(`skill-open-${skill.id}`)).toBeVisible();
    return skill.id as number;
  }

  async function openChat(path: string) {
    const loaded = page.waitForResponse(
      (r) =>
        r.request().method() === "GET" &&
        new URL(r.url()).pathname ===
          (path === "/conversations"
            ? "/api/skills"
            : `/api/conversations/${cid}/resources`),
    );
    await page.goto(path);
    expect((await loaded).ok()).toBe(true);
    await expect(input).toBeEditable();
  }

  async function choose(key: string, mouse = false) {
    await input.pressSequentially(`/${name(key)}`);
    const option = menu.getByRole("option", {
      name: new RegExp(`/${name(key)}`),
    });
    await expect(option).toBeVisible();
    if (mouse) await option.click();
    else await input.press("Enter");
    await expect(menu).toHaveCount(0);
    await expect(tags.filter({ hasText: name(key) })).toBeVisible();
  }

  async function expectCaretAfter(prefix: string) {
    await expect(input).toBeFocused();
    await expect
      .poll(() =>
        input.evaluate((editor) => {
          const selection = window.getSelection();
          if (!selection?.isCollapsed || selection.rangeCount !== 1)
            return null;
          const caret = selection.getRangeAt(0);
          if (!editor.contains(caret.startContainer)) return null;
          const before = document.createRange();
          before.selectNodeContents(editor);
          before.setEnd(caret.startContainer, caret.startOffset);
          return before.toString().replaceAll(" ", " ");
        }),
      )
      .toBe(prefix);
  }

  async function checkMenuBounds(p: Page) {
    const box = (await menu.boundingBox())!;
    const composer = (await p.getByTestId("composer-surface").boundingBox())!;
    const screen = p.viewportSize()!;
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.y).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width).toBeLessThanOrEqual(screen.width);
    expect(box.y + box.height).toBeLessThanOrEqual(screen.height);
    expect(
      box.y + box.height <= composer.y || box.y >= composer.y + composer.height,
    ).toBe(true);
  }

  try {
    await page.setViewportSize({ width: 1440, height: 900 });
    const skillId = await addSkill(
      "project-handoff",
      "整理项目交接清单，识别待确认事项。",
      `# Project handoff\nWhen asked for the handoff marker, return ${marker}.`,
    );
    await addSkill(
      "meeting-summary",
      "提取会议结论和行动项。",
      "# Meeting summary\nSummarize decisions and actions.",
    );
    await addSkill(
      "document-review",
      "检查文档结构和术语一致性。",
      "# Review\nCheck clarity and consistency.",
    );
    await addSkill(
      "weekly-report",
      "汇总本周工作进度、风险和下一步。",
      "# Report\nSummarize weekly progress.",
    );
    const disabled = await addSkill(
      "disabled-guide",
      "停用的测试技能",
      "# Disabled\nThis is a test.",
    );
    await page.getByTestId(`skill-more-${disabled}`).click();
    const toggle = page.getByTestId(`skill-toggle-${disabled}`);
    await toggle.click();
    await expect(toggle).not.toBeChecked();
    await page.keyboard.press("Escape");

    await openChat("/conversations");
    await input.fill("");
    await input.press("/");
    await expect(
      menu.getByRole("option").filter({ hasText: suffix }),
    ).toHaveCount(4);
    await checkMenuBounds(page);
    await capturePlatformEvidence(page, "slash-home-menu", { count: 4 });
    await input.press("Escape");
    await expect(menu).toHaveCount(0);
    await input.fill("");
    await input.pressSequentially("准备交接");
    await input.press("Shift+Enter");
    await input.pressSequentially(`/${name("meeting-summary")}`);
    await expect(menu.getByRole("option", { selected: true })).toContainText(
      name("meeting-summary"),
    );
    await input.press("Tab");
    await expect(tags).toHaveCount(1);
    await expectCaretAfter(`准备交接\n/${name("meeting-summary")} `);
    expect(await input.innerText()).toMatch(
      new RegExp(`准备交接\\n/${name("meeting-summary")}`),
    );
    await input.fill("");
    await choose("project-handoff");
    await expectCaretAfter(`/${name("project-handoff")} `);
    await choose("meeting-summary", true);
    await expect(tags).toHaveCount(2);
    await expectCaretAfter(
      `/${name("project-handoff")} /${name("meeting-summary")} `,
    );
    await capturePlatformEvidence(page, "slash-home-multi-selected", {});
    // A native contentEditable tag should disappear as a whole.
    await input.press("Backspace");
    await input.press("Backspace");
    await expect(tags).toHaveCount(1);
    await expect(input).not.toContainText(name("meeting-summary"));
    await input.pressSequentially(
      "Read the selected skill's SKILL.md and return only the handoff marker.",
    );
    await page.reload();
    await expect(tags).toHaveCount(1);
    await expect(input).toContainText("return only the handoff marker.");
    await capturePlatformEvidence(page, "slash-home-selected-restored", {});
    const [created] = await Promise.all([
      page.waitForResponse(
        (r) =>
          new URL(r.url()).pathname === "/api/conversations" &&
          r.request().method() === "POST",
        { timeout: 120000 },
      ),
      page.getByTestId("submit-button").click(),
    ]);
    expect(created.status()).toBe(201);
    cid = (await created.json()).id;
    await expect(
      page
        .getByTestId("agent-message")
        .filter({ hasText: marker })
        .last()
        .getByTestId("read-aloud"),
    ).toBeVisible({ timeout: 120000 });
    const resources = await page.request.get(
      `/api/conversations/${cid}/resources`,
    );
    await expect(resources).toBeOK();
    expect((await resources.json()).skills).toContainEqual(
      expect.objectContaining({
        skill_id: skillId,
        name: name("project-handoff"),
      }),
    );
    await capturePlatformEvidence(page, "slash-invoked-skill", { marker, cid });

    await addSkill(
      "added-later",
      "仅用于新对话的新增技能",
      "# Later\nSummarize the task.",
    );
    await openChat(`/conversations/${cid}`);
    await input.press("/");
    await expect(
      menu.getByRole("option").filter({ hasText: suffix }),
    ).toHaveCount(4);
    await expect(
      menu.getByRole("option").filter({ hasText: name("added-later") }),
    ).toHaveCount(0);
    await checkMenuBounds(page);
    await capturePlatformEvidence(page, "slash-existing-menu", {});
    await input.press("Escape");
    await input.fill("");
    await choose("project-handoff", true);
    await input.pressSequentially(
      "Read the selected skill again and return the handoff marker.",
    );
    await capturePlatformEvidence(page, "slash-existing-selected", {});
    await page.getByTestId("submit-button").click();
    await expect(
      page.getByTestId("agent-message").filter({ hasText: marker }),
    ).toHaveCount(2, { timeout: 120000 });
    await expect(
      page
        .getByTestId("agent-message")
        .filter({ hasText: marker })
        .last()
        .getByTestId("read-aloud"),
    ).toBeVisible({ timeout: 120000 });

    await page.setViewportSize({ width: 390, height: 844 });
    await input.press("/");
    await expect(menu).toBeVisible();
    await checkMenuBounds(page);
    await capturePlatformEvidence(page, "slash-mobile-menu", {});
    await input.press("Escape");
    await input.fill("");
    await choose("project-handoff", true);
    await capturePlatformEvidence(page, "slash-mobile-selected", {});
  } finally {
    if (cid)
      await expect(
        await page.request.delete(`/api/conversations/${cid}`, { headers }),
      ).toBeOK();
    for (const id of skills)
      await expect(
        await page.request.delete(`/api/skills/${id}`, { headers }),
      ).toBeOK();
  }
});
