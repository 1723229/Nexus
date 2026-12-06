import { readFile } from "node:fs/promises";
import {
  capturePlatformEvidence,
  expect,
  label,
  sampleChartPng,
  test,
} from "./fixtures";
import {
  finish,
  openReplyFixture,
  prompt,
  tinyWav,
  tool,
} from "./reply-browser-fixture";

const samplePng = sampleChartPng.toString("base64");

test("ACP tool output displays image, audio, and a labeled resource link", async ({
  page,
}) => {
  await openReplyFixture(page, {
    records: [
      prompt(),
      tool("preview-tool", "mcp__media__preview", {
        raw_output: null,
        content: [
          {
            type: "content",
            content: { type: "image", mime_type: "image/png", data: samplePng },
          },
          {
            type: "content",
            content: {
              type: "audio",
              mimeType: "audio/wav",
              data: tinyWav().toString("base64"),
            },
          },
          {
            type: "content",
            content: {
              type: "resource_link",
              name: "交付报告",
              uri: "https://example.test/report",
            },
          },
        ],
      }),
      finish("预览已生成。"),
    ],
  });
  await page.getByTestId("event-group-toggle").click();
  const details = page.getByTestId("event-group-content");
  await expect
    .poll(() =>
      details
        .getByRole("img")
        .evaluate((image: HTMLImageElement) => image.naturalWidth),
    )
    .toBe(220);
  await details.getByTestId("expand-image-button").click();
  await expect(page.getByTestId("image-lightbox")).toBeVisible();
  await capturePlatformEvidence(page, "acp-image-lightbox", {
    event: "ACPToolCallEvent",
  });
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("image-lightbox")).toHaveCount(0);
  const audio = details.locator("audio[controls]");
  await expect(audio).toBeVisible();
  await audio.evaluate((element: HTMLAudioElement) => element.play());
  await expect
    .poll(() =>
      audio.evaluate((element: HTMLAudioElement) => element.currentTime),
    )
    .toBeGreaterThan(0);
  await expect(details.getByRole("link", { name: "交付报告" })).toHaveAttribute(
    "href",
    "https://example.test/report",
  );
  await capturePlatformEvidence(page, "acp-media-and-resource", {
    event: "ACPToolCallEvent",
  });
});

test("ACP embedded resources download their original data and shell output includes its terminal identifier", async ({
  page,
}) => {
  const binary = Buffer.from([0, 81, 65, 255, 22]);
  await openReplyFixture(page, {
    records: [
      prompt(),
      tool("execute", "Run report export", {
        tool_kind: "execute",
        raw_input: { command: "export-report --summary" },
        raw_output: "saved report",
        content: [
          { type: "terminal", terminal_id: "terminal-809" },
          {
            type: "content",
            content: {
              type: "resource",
              resource: {
                uri: "mcp://export/report.dat",
                mime_type: "application/octet-stream",
                blob: binary.toString("base64"),
              },
            },
          },
        ],
      }),
      finish("报告导出完成。"),
    ],
  });
  await page.getByTestId("event-group-toggle").click();
  const details = page.getByTestId("event-group-content");
  await expect(details).toContainText("export-report --summary");
  await expect(details).toContainText("saved report");
  await expect(details).toContainText("terminal-809");
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    details.getByRole("button", { name: /report\.dat/ }).click(),
  ]);
  expect(download.suggestedFilename()).toBe("report.dat");
  expect(await readFile(await download.path())).toEqual(binary);
  await capturePlatformEvidence(page, "acp-terminal-and-download", {
    event: "ACPToolCallEvent",
  });
});

test("older tool starts cannot replace completed results during history pagination", async ({
  page,
}) => {
  const replay = await openReplyFixture(page, {
    olderCount: 2,
    records: [
      prompt(),
      tool("running", "Read shipment.txt", {
        tool_call_id: "read-shipment",
        tool_kind: "read",
        status: "in_progress",
        raw_output: null,
      }),
      tool("done", "Read shipment.txt", {
        tool_call_id: "read-shipment",
        tool_kind: "read",
        raw_output: "SHIPPING-VERIFIED",
      }),
      finish(
        Array.from(
          { length: 28 },
          (_, index) => `检查结果 ${index + 1}。`,
        ).join("\n\n"),
      ),
    ],
  });
  const scroll = page.getByTestId("chat-scroll-container");
  await scroll.hover();
  await page.mouse.wheel(0, -4000);
  await expect.poll(replay.olderRequests).toBe(1);
  await page.getByTestId("event-group-toggle").click();
  await expect(page.getByTestId("event-group-content")).toContainText(
    "SHIPPING-VERIFIED",
  );
  await expect(page.getByTestId("event-group-toggle")).toHaveCount(1);
  await capturePlatformEvidence(page, "acp-paged-tool-result", {
    event: "ACPToolCallEvent",
    olderPage: true,
  });
});

test("malformed tool results keep the adjacent reply and safe fallback visible", async ({
  page,
}) => {
  await openReplyFixture(page, {
    records: [
      prompt(),
      tool("malformed", "Read settings", {
        raw_output: "Fallback result",
        content: [
          null,
          { type: "diff", path: "/workspace/file.txt", oldText: 5 },
          {
            type: "content",
            content: { type: "image", mimeType: "text/html", data: samplePng },
          },
          {
            type: "content",
            content: { type: "audio", mimeType: "audio/wav", data: "ab===" },
          },
          {
            type: "content",
            content: {
              type: "resource_link",
              name: "Unsupported URI",
              uri: "custom-resource:report",
            },
          },
        ],
      }),
      finish("已显示可用结果。"),
    ],
  });
  await page.getByTestId("event-group-toggle").click();
  const details = page.getByTestId("event-group-content");
  await expect(details).toContainText("Fallback result");
  await expect(details.getByText("Unsupported URI")).toBeVisible();
  await expect(details.getByRole("link")).toHaveCount(0);
  await expect(details.locator("audio, img")).toHaveCount(0);
  await expect(page.getByTestId("agent-message")).toContainText(
    "已显示可用结果。",
  );
  await capturePlatformEvidence(page, "acp-malformed-tool-output", {
    event: "ACPToolCallEvent",
  });
});

test("a pending tool settles once while a late update and duplicate frame leave its result intact", async ({
  page,
}) => {
  const replay = await openReplyFixture(page, { status: "running" });
  const toolCall = { tool_call_id: "streaming-verify", tool_kind: "execute" };
  replay.durable(
    1,
    tool("pending", "Run report check", {
      ...toolCall,
      status: "pending",
      raw_input: { command: "report-check" },
      raw_output: null,
    }),
  );
  const toggle = page.getByTestId("event-group-toggle");
  await expect(toggle).toHaveCount(1);
  await expect(toggle).toContainText(/report check/);
  await toggle.click();
  const details = page.getByTestId("event-group-content");
  await expect(details).toContainText("report-check");
  await expect(details).not.toContainText(/没有输出|no output/i);
  await capturePlatformEvidence(page, "acp-tool-pending", {
    status: "pending",
  });

  const result = tool("settled", "Run report check", {
    ...toolCall,
    status: "failed",
    raw_input: { command: "report-check" },
    raw_output: "Report check failed",
  });
  replay.durable(3, result);
  replay.durable(3, result);
  replay.durable(
    2,
    tool("progress", "Run report check", {
      ...toolCall,
      status: "in_progress",
      raw_output: null,
    }),
  );
  replay.durable(4, finish("校验失败，已保留结果。"));
  replay.status("finished");
  await expect(toggle).toHaveCount(1);
  await expect(toggle).toHaveAttribute("aria-expanded", "true");
  await expect(
    details.getByText("Report check failed", { exact: true }),
  ).toHaveCount(1);
  await expect(page.getByTestId("agent-message")).toContainText(
    "校验失败，已保留结果。",
  );
  await capturePlatformEvidence(page, "acp-tool-failed-after-duplicate", {
    status: "failed",
    lateFrame: true,
  });
});

test("supported tool kinds render their actual names and diff, including a tool sent without output", async ({
  page,
}) => {
  const kinds = [
    "read",
    "edit",
    "delete",
    "move",
    "search",
    "execute",
    "think",
    "fetch",
    "switch_mode",
    "other",
  ];
  await openReplyFixture(page, {
    records: [
      prompt(),
      ...kinds.map((kind) =>
        tool(kind, `qa-${kind}`, {
          tool_kind: kind,
          raw_output: kind === "other" ? null : `tool-result-${kind}`,
          ...(kind === "edit" && {
            content: [
              {
                type: "diff",
                path: "/workspace/check.md",
                oldText: "old line",
                newText: "new line",
              },
            ],
          }),
        }),
      ),
      finish("工具结果已写入对话。"),
    ],
  });
  await page.getByTestId("event-group-toggle").click();
  const rows = page.getByTestId("generic-event-message-title");
  await expect(rows).toHaveCount(kinds.length);
  for (const kind of kinds)
    await expect(rows.filter({ hasText: `qa-${kind}` })).toBeVisible();
  await rows
    .filter({ hasText: "qa-edit" })
    .getByRole("button", { name: label("BUTTON$EXPAND") })
    .click();
  await expect(page.getByTestId("event-group-content")).toContainText(
    "+ new line",
  );
  await rows
    .filter({ hasText: "qa-other" })
    .getByRole("button", { name: label("BUTTON$EXPAND") })
    .click();
  await expect(
    page
      .getByTestId("event-group-content")
      .getByText(label("OBSERVATION$COMMAND_NO_OUTPUT")),
  ).toBeVisible();
  await capturePlatformEvidence(page, "acp-tool-kinds-and-diff", {
    toolKinds: kinds,
  });
});

test("socket errors surface a dismissible notice and do not swallow subsequent messages", async ({
  page,
}) => {
  const replay = await openReplyFixture(page, { status: "running" });
  replay.send({
    type: "error",
    code: "RequestFailed",
    detail: "The sandbox could not process the request.",
  });
  const banner = page.getByTestId("error-message-banner");
  await expect(banner).toBeVisible();
  await expect(banner).toContainText(
    "The sandbox could not process the request.",
  );
  await capturePlatformEvidence(page, "acp-session-error-frame", {
    frameType: "error",
  });
  await banner.getByTestId("error-message-banner-dismiss").click();
  await expect(banner).toHaveCount(0);
  replay.send({ type: "future_frame", event: { kind: "MessageEvent" } });
  replay.send({
    type: "transient",
    event: {
      id: "runtime-private",
      source: "environment",
      kind: "ConversationStateUpdateEvent",
      key: "runtime",
      value: {},
    },
  });
  replay.durable(1, finish("同一连接上的正常回复。"));
  replay.status("finished");
  await expect(page.getByTestId("agent-message")).toContainText(
    "同一连接上的正常回复。",
  );
  await expect(page.getByTestId("reply-actions")).toHaveCount(1);
  await capturePlatformEvidence(page, "acp-session-after-error", {
    frameType: "durable",
  });
});

test("managed sandbox history only exposes message actions supported by its gateway", async ({
  page,
}) => {
  await openReplyFixture(page, { records: [prompt(), finish("完成检查。")] });
  const question = page.getByTestId("user-message");
  await question.hover();
  await expect(
    question.getByRole("button", {
      name: label("CHAT_INTERFACE$BRANCH_FROM_HERE"),
    }),
  ).toHaveCount(0);
  await expect(
    question.getByRole("button", { name: label("BUTTON$COPY") }),
  ).toBeVisible();
  await expect(
    page
      .getByTestId("reply-actions")
      .getByRole("button", { name: label("BUTTON$COPY") }),
  ).toHaveCount(1);
  await capturePlatformEvidence(page, "chat-managed-supported-actions", {
    runtimeManaged: true,
  });
});
