import type { Page } from "@playwright/test";
import { capturePlatformEvidence, expect, test } from "./fixtures";
import {
  finish,
  openReplyFixture,
  plan,
  prompt,
  say,
  state,
  tinyWav,
  tool,
} from "./reply-browser-fixture";

const reasoning = "核对了工作区和上下文。";
const ready = "检查已经完成。";
const bubble = (page: Page) => page.getByTestId("agent-message");
const actions = (page: Page) => page.getByTestId("reply-actions");
const toggle = (page: Page) => page.getByTestId("event-group-toggle");
const waits = (page: Page) => page.getByTestId("live-thinking");
const command = (
  id: string,
  title: string,
  extra: Record<string, unknown> = {},
) =>
  tool(id, title, {
    tool_kind: "execute",
    raw_input: { command: title },
    ...extra,
  });

async function openTab(page: Page, name: string) {
  const panel = page.getByTestId("right-panel-toggle");
  if ((await panel.getAttribute("aria-pressed")) !== "true")
    await panel.click();
  const tab = page.getByTestId(`conversation-tab-${name}`);
  if ((await tab.getAttribute("aria-selected")) !== "true") await tab.click();
  return page.getByRole("tabpanel");
}

test.setTimeout(35_000);
test.afterEach(async ({ page }, info) => {
  if (info.status !== "passed" || !process.env.NEXUS_E2E_GALLERY) return;
  await capturePlatformEvidence(
    page,
    info.title.replace(/[^\w.-]+/g, "-").replace(/-+$/, ""),
    { title: info.title, evidence: "controlled browser replay" },
    await page.screenshot({ animations: "disabled" }),
  );
});

test("01 plain single reply with one copy and one read", async ({ page }) => {
  await openReplyFixture(page, { records: [prompt(), finish(ready)] });
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await expect(bubble(page)).toHaveText(new RegExp(ready));
  await expect(actions(page).getByTestId("read-aloud")).toHaveCount(1);
  await expect(toggle(page)).toHaveCount(0);
  await actions(page).getByTestId("copy-to-clipboard").click();
  await expect
    .poll(() => page.evaluate(() => navigator.clipboard.readText()))
    .toBe(ready);
});

test("02 one reply across narration and several tools", async ({ page }) => {
  await openReplyFixture(page, {
    records: [
      prompt(),
      say("intro", "先核对目录。"),
      command("shell", "echo OK", { raw_output: "private tool output" }),
      tool("read", "Read note.txt", { tool_kind: "read" }),
      finish(ready, reasoning),
    ],
  });
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await expect(bubble(page)).toHaveCount(2);
  await expect(actions(page)).toHaveCount(1);
  await actions(page).getByTestId("copy-to-clipboard").click();
  await expect
    .poll(() => page.evaluate(() => navigator.clipboard.readText()))
    .toMatch(/^先核对目录。\r?\n\r?\n检查已经完成。$/);
});

test("03 structured reasoning stays independently expandable after finish", async ({
  page,
}) => {
  await openReplyFixture(page, {
    records: [prompt(), finish(ready, reasoning)],
  });
  const control = toggle(page);
  await expect(control).toHaveText("思考");
  await expect(control).toHaveAttribute("aria-expanded", "false");
  await control.focus();
  await control.press("Enter");
  await expect(page.getByText(reasoning, { exact: true })).toBeVisible();
  await control.press("Space");
  await expect(page.getByText(reasoning, { exact: true })).toHaveCount(0);
  await control.press("Space");
});

test("04 inline thinking stays out of the copied answer", async ({ page }) => {
  await openReplyFixture(page, {
    records: [prompt(), finish(`<think>${reasoning}</think>${ready}`)],
  });
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await expect(bubble(page)).not.toContainText(reasoning);
  await toggle(page).click();
  await expect(page.getByTestId("thinking-content")).toHaveText(reasoning);
  await actions(page).getByTestId("copy-to-clipboard").click();
  await expect
    .poll(() => page.evaluate(() => navigator.clipboard.readText()))
    .toBe(ready);
});

test("05 first-token wait uses generating with no reasoning disclosure", async ({
  page,
}) => {
  await openReplyFixture(page, { status: "running" });
  await expect(waits(page)).toContainText("正在生成");
  await expect(toggle(page)).toHaveCount(0);
  await expect(actions(page)).toHaveCount(0);
});

test("a new send shows one generating indicator through the server echo and first output", async ({
  page,
}) => {
  const replay = await openReplyFixture(page, {
    records: [prompt(), finish(ready)],
  });
  let releaseRequest!: () => void;
  const held = new Promise<void>((resolve) => {
    releaseRequest = resolve;
  });
  await page.route("**/api/conversations/*/events", async (route) => {
    await held;
    await route.fulfill({ status: 204 });
  });

  const text = "请继续核对。";
  const input = page.getByTestId("chat-input");
  await input.fill(text);
  const request = page.waitForRequest(
    (r) =>
      new URL(r.url()).pathname.endsWith("/events") && r.method() === "POST",
  );
  await page.getByTestId("submit-button").click();
  const sent = (await request).postDataJSON();
  await expect(waits(page)).toHaveText("正在生成", { timeout: 500 });

  replay.durable(2, { ...prompt(text), id: sent.client_message_id });
  await expect(
    page.getByTestId("user-message").filter({ hasText: text }),
  ).not.toHaveAttribute("data-pending-status");
  await expect(waits(page)).toHaveText("正在生成");
  await expect(waits(page)).toHaveCount(1);

  releaseRequest();
  replay.status("running");
  await expect(waits(page)).toHaveText("正在生成", { timeout: 500 });
  await capturePlatformEvidence(page, "instant-generating", {
    evidence: "controlled browser replay",
  });

  const item = { item_id: "follow-up", attempt: 1 };
  replay.send({ type: "item_started", anchor_seq: 2, ...item });
  await expect(waits(page)).toHaveText("正在生成");
  replay.send({
    type: "delta",
    kind: "text",
    content: "正在核对。",
    order: 0,
    ...item,
  });
  await expect(bubble(page).last()).toContainText("正在核对。");
  await expect(waits(page)).toHaveCount(0);
  replay.durable(3, finish("核对完成。", undefined, "follow-up"));
  replay.status("finished");
  await expect(bubble(page).last()).toContainText("核对完成。");
  await expect(waits(page)).toHaveCount(0);
});

test("a failed send clears its generating indicator", async ({ page }) => {
  await openReplyFixture(page);
  let releaseRequest!: () => void;
  const held = new Promise<void>((resolve) => {
    releaseRequest = resolve;
  });
  await page.route("**/api/conversations/*/events", async (route) => {
    await held;
    await route.fulfill({
      status: 503,
      json: { detail: "QA send failed" },
    });
  });
  await page.getByTestId("chat-input").fill("测试发送失败");
  await page.getByTestId("submit-button").click();
  await expect(waits(page)).toHaveText("正在生成", { timeout: 500 });
  releaseRequest();
  await expect(
    page.getByTestId("user-message").filter({ hasText: "测试发送失败" }),
  ).toHaveAttribute("data-pending-status", "error");
  await expect(waits(page)).toHaveCount(0);
});

test("06 reasoning delta and two text deltas become one finished answer", async ({
  page,
}) => {
  const replay = await openReplyFixture(page, { status: "running" });
  const item = { item_id: "answer", attempt: 1 };
  replay.send({ type: "item_started", anchor_seq: 0, ...item });
  replay.send({
    type: "delta",
    kind: "reasoning",
    content: reasoning,
    order: 0,
    ...item,
  });
  await expect(toggle(page)).toHaveText("思考");
  await expect(bubble(page)).toHaveCount(0);
  replay.send({
    type: "delta",
    kind: "text",
    content: "第一段。",
    order: 1,
    ...item,
  });
  await expect(bubble(page)).toContainText("第一段。");
  await expect(actions(page)).toHaveCount(0);
  await capturePlatformEvidence(page, "06-stream-in-flight", {
    evidence: "controlled browser replay",
  });
  replay.send({
    type: "delta",
    kind: "text",
    content: "第二段。",
    order: 2,
    ...item,
  });
  await expect(bubble(page)).toContainText("第二段。");
  replay.durable(1, finish("第一段。第二段。", reasoning));
  replay.status("finished");
  await expect(bubble(page)).toHaveCount(1);
  await expect(actions(page)).toHaveCount(1);
  await toggle(page).click();
  await expect(page.getByTestId("thinking-content")).toHaveText(reasoning);
});

test("07 reading older text during streaming does not lose the scroll position", async ({
  page,
}) => {
  const replay = await openReplyFixture(page, { status: "running" });
  const item = { item_id: "answer", attempt: 1 };
  const long = Array.from(
    { length: 65 },
    (_, index) => `正在检查第 ${index + 1} 项。`,
  ).join("\n\n");
  replay.send({ type: "item_started", anchor_seq: 0, ...item });
  replay.send({
    type: "delta",
    kind: "text",
    content: long,
    order: 0,
    ...item,
  });
  await expect(bubble(page)).toContainText("第 65 项");
  const scroller = page.getByTestId("chat-scroll-container");
  await expect(scroller).toHaveCSS("scrollbar-width", "none");
  const gap = () =>
    scroller.evaluate(
      (node) => node.scrollHeight - node.clientHeight - node.scrollTop,
    );
  await expect.poll(gap).toBeLessThan(4);
  await scroller.hover();
  await page.mouse.wheel(0, -800);
  await expect.poll(gap).toBeGreaterThan(500);
  replay.send({
    type: "delta",
    kind: "text",
    content: "\n\n有新输出。",
    order: 1,
    ...item,
  });
  await expect(bubble(page)).toContainText("有新输出。");
  await expect.poll(gap).toBeGreaterThan(500);
  await capturePlatformEvidence(page, "07-stream-reading-history", {
    evidence: "controlled browser replay",
  });
  await page.getByTestId("scroll-to-bottom").click();
  await expect.poll(gap).toBeLessThan(4);
});

test("08 one terminal command opens directly and stays open when settled", async ({
  page,
}) => {
  const replay = await openReplyFixture(page, {
    status: "running",
    records: [prompt(), command("run", "echo QA", { status: "in_progress" })],
  });
  await expect(toggle(page).getByTestId("spinner-icon")).toBeVisible();
  await toggle(page).click();
  replay.durable(
    2,
    command("run-result", "echo QA", {
      tool_call_id: "run",
      raw_output: "TERMINAL-RESULT",
    }),
  );
  await expect(toggle(page)).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByTestId("event-group-content")).toContainText(
    "TERMINAL-RESULT",
  );
  await expect(page.getByTestId("generic-event-message-title")).toHaveCount(0);
  await expect(toggle(page).getByTestId("spinner-icon")).toHaveCount(0);
});

test("09 consecutive tools with an interleaved plan remain together", async ({
  page,
}) => {
  await openReplyFixture(page, {
    records: [
      prompt(),
      command("a", "pwd"),
      plan("in_progress"),
      tool("b", "Read README.md", {
        tool_kind: "read",
        raw_output: "DOC-RESULT",
      }),
      finish(ready),
    ],
  });
  await expect(toggle(page)).toHaveCount(1);
  await expect(toggle(page)).toHaveText("执行记录 · 2 项");
  await toggle(page).click();
  const toolRow = page
    .getByTestId("generic-event-message-title")
    .filter({ hasText: "README.md" });
  const disclosure = toolRow.locator("button[aria-controls]");
  await expect(disclosure).toHaveAttribute("aria-expanded", "false");
  await disclosure.focus();
  await disclosure.press("Enter");
  await expect(disclosure).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByText("DOC-RESULT", { exact: true })).toBeVisible();
});

test("10 installed skill and an ordinary SKILL.md have distinct receipt labels", async ({
  page,
}) => {
  const path =
    "/var/lib/data/state/conversations/2feb7a01fb074526a103b0675ec53baa/acp/skills/csv/SKILL.md";
  await openReplyFixture(page, {
    records: [
      prompt(),
      tool("skill", `Read ${path}`, {
        tool_kind: "read",
        raw_input: { file_path: path },
      }),
      say("intro", "已加载资源。"),
      tool("ordinary", "Read /workspace/SKILL.md", {
        tool_kind: "read",
        raw_input: { file_path: "/workspace/SKILL.md" },
      }),
      finish(ready),
    ],
  });
  await expect(
    toggle(page).filter({ hasText: "已加载技能 · csv" }),
  ).toHaveCount(1);
  await expect(toggle(page).filter({ hasText: "SKILL.md" })).toHaveCount(1);
});

for (const [provider, title] of [
  ["Claude Code", "mcp__documents__read_text_file"],
  ["Codex", "mcp.documents.read_text_file"],
] as const) {
  test(`11 MCP ${provider} has a readable label and preserves diagnostic input`, async ({
    page,
  }) => {
    await openReplyFixture(page, {
      records: [
        prompt(),
        tool("lookup", title, {
          raw_input: { path: "/workspace/report.txt" },
          raw_output: "MCP-RECEIPT",
        }),
        finish(ready),
      ],
    });
    await expect(toggle(page)).toContainText("MCP · documents · 读取文件");
    await expect(toggle(page)).not.toContainText(title);
    await toggle(page).click();
    await expect(page.getByTestId("event-group-content")).toContainText(title);
    await expect(page.getByTestId("event-group-content")).toContainText(
      "MCP-RECEIPT",
    );
  });
}

test("12 tool discovery belongs to the execution record", async ({ page }) => {
  await openReplyFixture(page, {
    records: [
      prompt(),
      tool("discovery", "ToolSearch", {
        raw_input: { query: "filesystem" },
        raw_output: "AVAILABLE-TOOLS",
      }),
      finish(ready),
    ],
  });
  await expect(toggle(page)).toHaveText(/执行记录 · 1 项/);
  await toggle(page).click();
  await expect(page.getByTestId("event-group-content")).toContainText(
    "AVAILABLE-TOOLS",
  );
});

test("13 one failed MCP call does not turn a finished answer into a failed reply", async ({
  page,
}) => {
  await openReplyFixture(page, {
    records: [
      prompt(),
      tool("failure", "mcp__documents__read_text_file", {
        status: "failed",
        is_error: true,
        raw_output: "REMOTE-MCP-FAILURE",
      }),
      finish("文件读取失败，已报告原因。"),
    ],
  });
  await expect(toggle(page)).toContainText("错误");
  await toggle(page).click();
  await expect(page.getByTestId("event-group-content")).toContainText(
    "REMOTE-MCP-FAILURE",
  );
  await expect(page.getByTestId("reply-outcome")).toHaveCount(0);
  await expect(actions(page)).toHaveCount(1);
});

for (const provider of ["Claude Code", "Codex"] as const) {
  test(`14 ${provider} tasks stay in the task list even when the answer ends`, async ({
    page,
  }) => {
    const snapshot =
      provider === "Claude Code"
        ? plan("in_progress")
        : tool("tracker", "mcp.nexus-workbench-tasks.task_tracker", {
            raw_output: {
              result: {
                structuredContent: {
                  command: "plan",
                  task_list: [
                    { title: "检查部署清单", notes: "", status: "in_progress" },
                  ],
                },
              },
            },
          });
    await openReplyFixture(page, {
      records: [prompt(), snapshot, finish(ready)],
    });
    await expect(actions(page)).toHaveCount(1);
    await expect(
      page.getByTestId("conversation-chat-panel").getByText("检查部署清单"),
    ).toHaveCount(0);
    const list = await openTab(page, "tasklist");
    await expect(list.getByText("检查部署清单", { exact: true })).toBeVisible();
    await expect(list.getByRole("progressbar")).toHaveAttribute("value", "0");
  });
}

for (const accept of [true, false]) {
  test(`15 confirmation ${accept ? "accept" : "reject"} sends the selected decision once`, async ({
    page,
  }) => {
    const replay = await openReplyFixture(page, {
      status: "waiting_for_confirmation",
      records: [
        prompt(),
        command("terminal", "Terminal", { status: "pending" }),
      ],
    });
    await expect(toggle(page)).toContainText("等待确认 · 终端");
    await expect(toggle(page)).not.toContainText("正在运行");
    await expect(toggle(page).getByTestId("spinner-icon")).toHaveCount(0);
    await expect(page.getByText("需要用户确认", { exact: true })).toHaveCount(
      0,
    );
    await capturePlatformEvidence(
      page,
      `15-awaiting-${accept ? "accept" : "reject"}`,
      { evidence: "controlled browser replay" },
    );
    await page
      .getByRole("button", {
        name: accept ? "确认操作" : "拒绝操作",
        exact: true,
      })
      .click();
    await expect
      .poll(() =>
        replay.posts
          .filter((entry) => entry.path.endsWith("/respond_to_confirmation"))
          .map((entry) => entry.body),
      )
      .toEqual([{ accept }]);
    await expect(
      page.getByRole("button", { name: "确认操作", exact: true }),
    ).toHaveCount(0);
  });
}

test("15 confirmation remains actionable when the request returns an error", async ({
  page,
}) => {
  await openReplyFixture(page, {
    status: "waiting_for_confirmation",
    records: [prompt(), command("terminal", "Terminal", { status: "pending" })],
  });
  const decisions: unknown[] = [];
  await page.route("**/respond_to_confirmation", async (route) => {
    decisions.push(route.request().postDataJSON());
    await route.fulfill(
      decisions.length === 1
        ? { status: 503, json: { detail: "确认请求暂未被接收。" } }
        : { json: { success: true } },
    );
  });
  const approve = page.getByTestId("action-confirm-button");
  await approve.click();
  await expect.poll(() => decisions.length).toBe(1);
  await expect(approve).toBeEnabled();
  await capturePlatformEvidence(page, "15-confirmation-retry", {
    evidence: "controlled browser replay",
  });
  await approve.click();
  await expect
    .poll(() => decisions)
    .toEqual([{ accept: true }, { accept: true }]);
  await expect(approve).toHaveCount(0);
});

test("15 a read-only conversation shows the pending activity without exposing approval controls", async ({
  page,
}) => {
  const replay = await openReplyFixture(page, {
    status: "waiting_for_confirmation",
    canWrite: false,
    records: [prompt(), command("terminal", "Terminal", { status: "pending" })],
  });
  await expect(toggle(page)).toContainText("等待确认 · 终端");
  await expect(page.getByTestId("action-confirm-button")).toHaveCount(0);
  await expect(page.getByTestId("action-reject-button")).toHaveCount(0);
  await expect(page.getByTestId("chat-input")).toHaveCount(0);
  await page.keyboard.press("Control+Enter");
  expect(replay.posts).toEqual([]);
});

test("16 durable partial text on failure can be copied but cannot be read as a full answer", async ({
  page,
}) => {
  const replay = await openReplyFixture(page, { status: "running" });
  const text = "已经收到这部分结果。";
  replay.durable(1, say("partial", text));
  await expect(bubble(page)).toContainText(text);
  await expect(actions(page)).toHaveCount(0);
  replay.status("error");
  replay.send({
    type: "error",
    code: "RequestFailed",
    detail: "后台尚未返回完整回复。",
  });
  await expect(page.getByTestId("reply-outcome")).toHaveText("回复未完成");
  await expect(page.getByTestId("error-message-banner")).toContainText(
    "后台尚未返回完整回复",
  );
  await expect(actions(page).getByTestId("read-aloud")).toHaveCount(0);
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await actions(page).getByRole("button", { name: "复制已输出内容" }).click();
  await expect
    .poll(() => page.evaluate(() => navigator.clipboard.readText()))
    .toBe(text);
});

test("16 structured credential errors can open model settings without retrying the reply", async ({
  page,
}) => {
  const replay = await openReplyFixture(page, { status: "running" });
  replay.durable(1, {
    id: "auth-failed",
    source: "environment",
    kind: "ConversationErrorEvent",
    code: "ExecutionError",
    detail: "The conversation could not complete this request.",
    classification: { kind: "auth", retryable: false, user_action: "settings" },
  });
  replay.status("error");
  await expect(page.getByTestId("reply-outcome")).toHaveText("回复未完成");
  const settings = page.getByTestId("error-message-banner-reauth");
  await expect(settings).toBeVisible();
  await expect(page.getByTestId("error-message-banner-retry")).toHaveCount(0);
  await capturePlatformEvidence(page, "16-model-settings-action", {
    evidence: "controlled browser replay",
  });
  await settings.click();
  await expect(page).toHaveURL(/\/settings\/llm$/);
});

test("17 stopping during a tool preserves the interruption and enables resume", async ({
  page,
}) => {
  const replay = await openReplyFixture(page, {
    status: "paused",
    records: [prompt(), command("terminal", "echo QA"), state("paused")],
  });
  await expect(page.getByTestId("reply-outcome")).toHaveText("回复已中断");
  await page.getByTestId("play-button").click();
  await expect
    .poll(() => replay.posts.some((entry) => entry.path.endsWith("/run")))
    .toBe(true);
  replay.durable(3, state("running"));
  replay.durable(4, finish(ready));
  replay.status("finished");
  await expect(page.getByTestId("reply-outcome")).toHaveCount(0);
  await expect(actions(page)).toHaveCount(1);
});

test("18 short reconnect keeps existing history and accepts the next durable reply", async ({
  page,
}) => {
  const replay = await openReplyFixture(page, { status: "running" });
  replay.disconnect();
  await expect.poll(replay.connections, { timeout: 12_000 }).toBeGreaterThan(1);
  replay.durable(1, finish(ready));
  replay.status("finished");
  await expect(bubble(page)).toHaveCount(1);
  await expect(bubble(page)).toContainText(ready);
  await expect(page.getByTestId("user-message")).toHaveCount(1);
  await expect(page.getByTestId("reply-outcome")).toHaveCount(0);
});

test("19 loading the start of a clipped turn restores its full-reply actions", async ({
  page,
}) => {
  await page.setViewportSize({ width: 440, height: 700 });
  const long = Array.from(
    { length: 48 },
    (_, index) => `可见片段第 ${index + 1} 行。`,
  ).join("\n\n");
  const replay = await openReplyFixture(page, {
    records: [
      prompt("本轮原始提问"),
      say("beginning", "先检查目录。"),
      finish(long),
    ],
    olderCount: 2,
  });
  await expect(actions(page)).toHaveCount(0);
  const load = page.getByRole("button", { name: "加载本轮前文" });
  await expect(load).toBeVisible();
  await capturePlatformEvidence(page, "19-before-history-load", {
    evidence: "controlled browser replay",
  });
  await load.click();
  await expect.poll(replay.olderRequests).toBeGreaterThan(0);
  await expect(page.getByTestId("user-message")).toContainText("本轮原始提问");
  await expect(actions(page)).toHaveCount(1);
  await expect(load).toHaveCount(0);
});

test("20 verified Markdown and HTML deliverables are presented once with previews", async ({
  page,
}) => {
  await openReplyFixture(page, {
    files: ["preview.html", "summary.md"],
    records: [
      prompt(),
      finish(
        "已交付 [预览](preview.html)、[同一预览](./preview.html) 和 [摘要](summary.md)。[外链](https://example.test/summary.md)",
      ),
    ],
  });
  const files = page.getByTestId("reply-workspace-file");
  await expect(files).toHaveText(["preview.html", "summary.md"]);
  await files.filter({ hasText: "summary.md" }).click();
  await expect(page.getByTestId("file-content-viewer-markdown")).toContainText(
    "工作区文档",
  );
  await files.filter({ hasText: "preview.html" }).click();
  await expect(
    page
      .frameLocator('[data-testid="file-content-viewer-iframe"]')
      .getByRole("heading", { name: "工作区 HTML 产物" }),
  ).toBeVisible();
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByTestId("files-tab-download").click(),
  ]);
  expect(download.suggestedFilename()).toBe("preview.html");
});

test("21 historical attachment opens its actual workspace path", async ({
  page,
}) => {
  await openReplyFixture(page, {
    files: ["note.txt"],
    records: [
      prompt("请读取附件。\n\n已添加新文件: note.txt"),
      finish("我读到了附件。"),
    ],
  });
  await expect(page.getByTestId("user-message")).not.toContainText(
    "已添加新文件",
  );
  await page.getByTestId("chat-uploaded-workspace-file").click();
  await expect(page.getByTestId("files-tab-content")).toContainText(
    "文件内容。",
  );
});

test("22 disabled TTS leaves copy reachable", async ({ page }) => {
  await openReplyFixture(page, {
    records: [prompt(), finish(ready)],
    tts: false,
  });
  await expect(actions(page).getByTestId("read-aloud")).toHaveCount(0);
  await expect(actions(page).getByTestId("copy-to-clipboard")).toBeVisible();
});

test("23 TTS caps split a single spoken reply across natural boundaries", async ({
  page,
}) => {
  const replay = await openReplyFixture(page, {
    records: [prompt(), finish("第一句话。第二句话。")],
  });
  await page.route("**/api/voice/capabilities", (route) =>
    route.fulfill({
      json: { asr: true, tts: true, tts_max_chars: 8, tts_max_text_bytes: 100 },
    }),
  );
  await page.reload();
  await page.getByTestId("read-aloud").click();
  await expect
    .poll(() =>
      replay.posts
        .filter((entry) => entry.path === "/api/voice/speech")
        .map((entry) => entry.body),
    )
    .toEqual(
      [{ text: "第一句话。" }, { text: "第二句话。" }].map(({ text }) =>
        expect.objectContaining({ text }),
      ),
    );
  await expect(actions(page).getByTestId("read-aloud")).toHaveCount(1);
});

test("24 synthesis failure offers retry on the same control", async ({
  page,
}) => {
  await openReplyFixture(page, { records: [prompt(), finish(ready)] });
  let requests = 0;
  await page.route("**/api/voice/speech", (route) =>
    ++requests === 1
      ? route.fulfill({ status: 503, json: { detail: "语音服务暂不可用" } })
      : route.fulfill({ contentType: "audio/wav", body: tinyWav() }),
  );
  const read = page.getByTestId("read-aloud");
  await read.click();
  await expect.poll(() => requests).toBe(1);
  await expect(read).toBeEnabled();
  await capturePlatformEvidence(page, "24-tts-error", {
    evidence: "controlled browser replay",
  });
  await read.click();
  await expect(read).toHaveAttribute("aria-label", /暂停/);
  await expect.poll(() => requests).toBe(2);
});

test("25 diagnostics with no source marker remain literal answer text", async ({
  page,
}) => {
  const text = "Warning: preserve this literal user-facing text.";
  await openReplyFixture(page, {
    records: [
      prompt(),
      {
        id: "log",
        source: "environment",
        kind: "ConversationStateUpdateEvent",
        key: "agent_state",
        value: { diagnostic: "RUNTIME-ONLY-MARKER" },
      },
      finish(text),
    ],
  });
  await expect(bubble(page)).toContainText(text);
  await expect(page.getByText("RUNTIME-ONLY-MARKER")).toHaveCount(0);
});

test("28 queued prompts keep their terminal answers and copied text separate", async ({
  page,
}) => {
  const queued = { ...prompt("排队的下一条消息"), id: "queued-question" };
  await openReplyFixture(page, {
    records: [
      prompt(),
      state("running"),
      say("intro", "先说明第一轮。"),
      queued,
      finish("第一轮结束。", undefined, "first-answer"),
      finish("第二轮结束。", undefined, "second-answer"),
    ],
  });
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await expect(actions(page)).toHaveCount(2);
  await bubble(page)
    .filter({ hasText: "第一轮结束。" })
    .getByTestId("copy-to-clipboard")
    .click();
  await expect
    .poll(() => page.evaluate(() => navigator.clipboard.readText()))
    .toMatch(/^先说明第一轮。\r?\n\r?\n第一轮结束。$/);
  await bubble(page)
    .filter({ hasText: "第二轮结束。" })
    .getByTestId("copy-to-clipboard")
    .click();
  await expect
    .poll(() => page.evaluate(() => navigator.clipboard.readText()))
    .toBe("第二轮结束。");
});

test("29 an aborted provisional chunk is not treated as stored answer text", async ({
  page,
}) => {
  const replay = await openReplyFixture(page, {
    status: "running",
    records: [prompt(), say("stored", "已经保存的内容。")],
  });
  replay.send({
    type: "item_started",
    item_id: "unfinished",
    anchor_seq: 1,
    attempt: 1,
  });
  replay.send({
    type: "delta",
    kind: "text",
    item_id: "unfinished",
    order: 0,
    attempt: 1,
    content: "这个片段尚未保存。",
  });
  await expect(
    bubble(page).filter({ hasText: "这个片段尚未保存。" }),
  ).toBeVisible();
  replay.send({
    type: "item_aborted",
    item_id: "unfinished",
    attempt: 1,
    reason: "cancelled",
  });
  replay.status("paused");
  await expect(bubble(page)).toHaveCount(1);
  await expect(bubble(page)).toContainText("已经保存的内容。");
  await expect(page.getByTestId("reply-outcome")).toHaveText("回复已中断");
  await expect(actions(page).getByTestId("read-aloud")).toHaveCount(0);
});

test("30 a cleared task snapshot removes the previous pending task", async ({
  page,
}) => {
  const empty = { ...plan("completed"), value: [] };
  await openReplyFixture(page, {
    records: [prompt(), plan("in_progress"), empty, finish(ready)],
  });
  await expect(actions(page)).toHaveCount(1);
  await openTab(page, "files");
  await expect(page.getByTestId("conversation-tab-tasklist")).toHaveCount(0);
  await expect(page.getByText("检查部署清单", { exact: true })).toHaveCount(0);
});

test("31 image-only reply opens a preview without creating empty voice or copy actions", async ({
  page,
  baseURL,
}) => {
  await openReplyFixture(page, {
    records: [
      prompt(),
      {
        ...say("image", ""),
        llm_message: {
          role: "assistant",
          content: [
            {
              type: "image",
              image_urls: [new URL("/favicon.svg", baseURL).href],
            },
          ],
        },
      },
    ],
  });
  await expect(bubble(page).getByTestId("image-carousel")).toBeVisible();
  await expect(actions(page)).toHaveCount(0);
  await bubble(page).getByTestId("expand-image-button").click();
  await expect(page.getByRole("dialog")).toBeVisible();
});

test.describe("narrow touch replies", () => {
  test.use({
    viewport: { width: 320, height: 760 },
    isMobile: true,
    hasTouch: true,
    reducedMotion: "reduce",
  });

  test("26 the stop glyph and location are stable while drafting and stopping", async ({
    page,
  }) => {
    const replay = await openReplyFixture(page, { status: "running" });
    const stop = page.getByTestId("stop-button");
    await expect(stop.getByTestId("stop-glyph")).toBeVisible();
    const before = await stop.boundingBox();
    expect(before?.height).toBeGreaterThanOrEqual(44);
    await page.getByTestId("chat-input").fill("下一条草稿");
    await expect(page.getByTestId("submit-button")).toBeEnabled();
    expect((await stop.boundingBox())?.x).toBe(before?.x);
    await expect(waits(page)).toContainText("正在生成");
    await capturePlatformEvidence(page, "26-touch-stop-with-draft", {
      evidence: "controlled browser replay",
    });
    await stop.tap();
    await expect
      .poll(() =>
        replay.posts.some((entry) => entry.path.endsWith("/interrupt")),
      )
      .toBe(true);
    replay.status("paused");
    await expect(page.getByTestId("play-button")).toBeVisible();
    await expect(page.getByTestId("chat-input")).toHaveText("下一条草稿");
  });

  test("27 long Markdown, table and code stay within a 320 px dark viewport", async ({
    page,
  }) => {
    const long = "segment_".repeat(32);
    const markdown = `## 检查结果\n\n| 项目 | 说明 |\n| --- | --- |\n| 表格 | ${long} |\n\n\`\`\`python\nprint("${long}")\n\`\`\``;
    await openReplyFixture(page, {
      theme: "nexus-deepsea",
      records: [prompt(), finish(markdown)],
    });
    await expect(
      bubble(page).getByRole("heading", { name: "检查结果" }),
    ).toBeVisible();
    await expect(bubble(page).getByRole("table")).toBeVisible();
    await expect(bubble(page).locator("pre")).toBeVisible();
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBe(320);
  });
});
