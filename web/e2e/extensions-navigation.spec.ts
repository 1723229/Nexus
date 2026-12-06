import { createHash, randomUUID } from "node:crypto";
import catalog from "../catalog-e2e/catalog.json" with { type: "json" };
import { capturePlatformEvidence, expect, login, test } from "./fixtures";

const navigation = test.extend<{ publishedSkill: string }>({
  publishedSkill: async ({ page, request }, use) => {
    const { csrfToken } = await login(page, "workbench");
    const headers = { "X-CSRF-Token": csrfToken };
    const source = catalog[0];
    const downloaded = await request.get(source.skill.url);
    await expect(downloaded).toBeOK();
    const archive = await downloaded.body();
    expect(createHash("sha256").update(archive).digest("hex")).toBe(
      source.skill.archiveSha256,
    );
    const payload = { zip_base64: archive.toString("base64") };
    const preview = await page.request.post("/api/skills/import-preview", {
      headers,
      data: payload,
    });
    await expect(preview).toBeOK();
    const name = `${source.slug}-nav-${randomUUID().slice(0, 8)}`;
    const created = await page.request.post("/api/skills/import", {
      headers,
      data: { ...payload, digest: (await preview.json()).digest, name },
    });
    expect(created.status()).toBe(201);
    const path = `/api/skills/${(await created.json()).id}`;
    try {
      await expect(
        await page.request.post(path + "/publish", { headers }),
      ).toBeOK();
      await use(name);
    } finally {
      await expect(await page.request.delete(path, { headers })).toBeOK();
    }
  },
});

navigation(
  "extension tabs, keyboard navigation and the work-focused composer stay connected",
  async ({ page, publishedSkill }) => {
    await page.evaluate(() => localStorage.setItem("i18nextLng", "zh-CN"));
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/conversations");
    await expect(
      page.getByRole("heading", { name: "企业级 AI 协同工作平台" }),
    ).toBeVisible();
    await expect(
      page.getByText(
        "连接团队、项目与知识，让 AI 参与协作、设计与开发，让经验持续沉淀与复用。",
        { exact: true },
      ),
    ).toBeVisible();
    await expect(
      page.getByRole("button", {
        name: /^(原型|动效设计|幻灯片|更多|技能和 MCP)$/,
      }),
    ).toHaveCount(0);
    await expect(page.getByTestId("home-resource-picker")).toHaveCount(0);
    await expect(page.getByTestId("sidebar-skills-link")).toHaveCount(0);
    await expect(page.getByTestId("sidebar-mcp-link")).toHaveCount(0);
    const input = page.getByTestId("chat-input");
    await expect(input).toHaveAttribute("aria-label", "输入消息");
    await input.fill("请整理项目的工作说明，保留我的草稿。");
    const plus = page.getByTestId("chat-plus-button");
    await plus.click();
    await page.getByTestId("choose-chat-resources").click();
    const picker = page.getByTestId("new-chat-resources");
    await expect(picker).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(picker).toHaveCount(0);
    await expect(plus).toBeFocused();
    await plus.click();
    await page.getByTestId("choose-chat-resources").click();
    await picker
      .getByRole("button", { name: `技能 · ${publishedSkill}`, exact: true })
      .click();
    await expect(input).toHaveText("请整理项目的工作说明，保留我的草稿。");
    await expect(input).toBeFocused();
    await expect(page.locator('[data-kind="skill"]')).toHaveCount(1);
    await capturePlatformEvidence(page, "work-focused-home", {
      locale: "zh-CN",
    });

    const extensions = page.getByTestId("sidebar-extensions-link");
    await expect(extensions).toHaveText("扩展工具");
    await extensions.click();
    const tabs = page.getByRole("tablist", { name: "扩展工具" });
    const skills = tabs.getByRole("tab", { name: "技能" });
    const mcp = tabs.getByRole("tab", { name: "MCP", exact: true });
    await expect(skills).toHaveAttribute("aria-selected", "true");
    await expect(page.getByRole("tabpanel", { name: "技能" })).toContainText(
      "技能",
    );
    await expect(extensions).toHaveAttribute("aria-current", "page");
    await skills.focus();
    await page.keyboard.press("ArrowRight");
    await expect(mcp).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(mcp).toHaveAttribute("aria-selected", "true");
    await expect(
      page.getByRole("tabpanel", { name: "MCP", exact: true }),
    ).toContainText("MCP");
    await expect(
      page.getByText("模型上下文协议 (MCP)", { exact: true }),
    ).toHaveCount(0);
    await expect(extensions).toHaveAttribute("aria-current", "page");
    await capturePlatformEvidence(page, "extensions-mcp-desktop", {
      locale: "zh-CN",
    });
    await page.reload();
    await expect(mcp).toHaveAttribute("aria-selected", "true");
    await page.setViewportSize({ width: 390, height: 844 });
    await skills.click();
    await expect(skills).toHaveAttribute("aria-selected", "true");
    await expect(page.getByTestId("skill-search")).toBeVisible();
    await capturePlatformEvidence(page, "extensions-skills-mobile", {
      locale: "zh-CN",
    });
    await page.goBack();
    await expect(mcp).toHaveAttribute("aria-selected", "true");
    await expect(page.getByTestId("mcp-search")).toBeVisible();
  },
);
