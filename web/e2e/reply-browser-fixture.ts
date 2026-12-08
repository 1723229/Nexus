import type { Page, WebSocketRoute } from "@playwright/test";
import { expect } from "./fixtures";

const id = "4acfca51-2897-4abd-882a-92a056480682";
const api = `/api/conversations/${id}`;
const epoch = Date.UTC(2026, 5, 12, 10);
export const replyTime = (seq: number) =>
  new Date(epoch + seq * 1000).toISOString();

export type RecordedEvent = Record<string, unknown> & {
  id: string;
  source: string;
  kind: string;
};

export function prompt(text = "请检查工作区"): RecordedEvent {
  return {
    id: "question",
    source: "user",
    kind: "MessageEvent",
    activated_skills: [],
    extended_content: [],
    llm_message: { role: "user", content: [{ type: "text", text }] },
  };
}

export function say(
  id: string,
  text: string,
  reasoning?: string,
): RecordedEvent {
  return {
    id,
    source: "agent",
    kind: "MessageEvent",
    activated_skills: [],
    extended_content: [],
    llm_message: {
      role: "assistant",
      content: [{ type: "text", text }],
      reasoning_content: reasoning,
    },
  };
}

export function finish(
  text: string,
  reasoning?: string,
  id = "answer",
): RecordedEvent {
  return {
    id,
    source: "agent",
    kind: "ActionEvent",
    thought: [],
    thinking_blocks: [],
    reasoning_content: reasoning,
    action: { kind: "FinishAction", message: text },
    tool_name: "finish",
    tool_call_id: `${id}-call`,
    security_risk: "LOW",
    tool_call: {
      id: `${id}-call`,
      name: "finish",
      arguments: "{}",
      origin: "acp",
    },
  };
}

export function tool(
  id: string,
  title: string,
  fields: Record<string, unknown> = {},
): RecordedEvent {
  return {
    id,
    source: "agent",
    kind: "ACPToolCallEvent",
    tool_call_id: id,
    title,
    status: "completed",
    tool_kind: "other",
    is_error: false,
    raw_input: null,
    raw_output: "测试工具结果",
    content: null,
    ...fields,
  };
}

export function state(status: string): RecordedEvent {
  return {
    id: `state-${status}`,
    source: "environment",
    kind: "ConversationStateUpdateEvent",
    key: "execution_status",
    value: status,
  };
}

export function plan(
  status: "pending" | "in_progress" | "completed",
): RecordedEvent {
  return {
    id: `plan-${status}`,
    source: "environment",
    kind: "ConversationStateUpdateEvent",
    key: "acp_plan",
    value: [{ content: "检查部署清单", status }],
  };
}

export function tinyWav() {
  const rate = 8000;
  const bytes = rate * 2;
  const buffer = Buffer.alloc(44 + bytes);
  buffer.write("RIFF", 0);
  buffer.writeUInt32LE(buffer.length - 8, 4);
  buffer.write("WAVEfmt ", 8);
  buffer.writeUInt32LE(16, 16);
  buffer.writeUInt16LE(1, 20);
  buffer.writeUInt16LE(1, 22);
  buffer.writeUInt32LE(rate, 24);
  buffer.writeUInt32LE(rate * 2, 28);
  buffer.writeUInt16LE(2, 32);
  buffer.writeUInt16LE(16, 34);
  buffer.write("data", 36);
  buffer.writeUInt32LE(bytes, 40);
  return buffer;
}

interface FixtureOptions {
  records?: RecordedEvent[];
  status?: string;
  olderCount?: number;
  files?: string[];
  theme?: string;
  tts?: boolean;
  canWrite?: boolean;
  title?: string | null;
  fallbackTitle?: string;
}

export async function openReplyFixture(
  page: Page,
  {
    records = [prompt()],
    status = "finished",
    olderCount = 0,
    files = [],
    theme = "light-plus",
    tts = true,
    canWrite = true,
    title = "Nexus 回复浏览器验收",
    fallbackTitle,
  }: FixtureOptions = {},
) {
  const events = records.map((event, seq) => ({
    ...event,
    seq,
    timestamp: replyTime(seq),
  }));
  const sound = tinyWav();
  const posts: { path: string; body: unknown }[] = [];
  let socket: WebSocketRoute;
  let connections = 0;
  let olderRequests = 0;
  let explicitTitle = title;
  const titleUpdates: unknown[] = [];
  const metadata = () => ({
    id,
    runtime_managed: true,
    can_write: canWrite,
    can_move: true,
    workspace: { working_dir: "/workspace" },
    title: explicitTitle ?? fallbackTitle ?? null,
    fallback_title: explicitTitle ? null : (fallbackTitle ?? null),
    created_at: replyTime(0),
    updated_at: replyTime(events.length),
    execution_status: status,
    sandbox_status: "RUNNING",
    project_id: null,
    model: "QA",
    tags: {},
    metrics: null,
  });
  const send = (frame: Record<string, unknown>) =>
    socket.send(JSON.stringify(frame));
  await page.addInitScript((colorTheme) => {
    if (window.top !== window) return;
    localStorage.setItem("i18nextLng", "zh-CN");
    localStorage.setItem("nexus-color-theme", colorTheme);
  }, theme);
  await page.routeWebSocket(/\/sockets\/session\//, (route) => {
    socket = route;
    connections += 1;
    send({ type: "sync", from_seq: null });
  });
  await page.route(/^https?:\/\/[^/]+\/api\//, async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    if (path === "/api/v1/auth/check-auth")
      return route.fulfill({
        json: {
          authenticated: true,
          user: {
            id: 99,
            username: "reply-qa",
            email: "reply-qa@example.test",
            email_verified: true,
            is_superuser: false,
          },
          session: {},
        },
        headers: {
          "set-cookie": "csrf_token=local-replay; Path=/; SameSite=Lax",
        },
      });
    if (path === "/api/v1/auth/csrf/refresh")
      return route.fulfill({ json: { csrf_token: "local-replay" } });
    if (path === "/api/settings")
      return route.fulfill({
        json: {
          agent_settings: {},
          conversation_settings: {},
          misc_settings: {},
        },
      });
    if (
      [
        "/api/settings/experimental",
        "/api/skills",
        "/api/skills-registry",
        "/api/mcp/servers",
        "/api/sandbox-profiles",
      ].includes(path)
    )
      return route.fulfill({ json: [] });
    if (path === "/api/v1/projects")
      return route.fulfill({
        json: {
          data: [],
          total_count: 0,
          has_more: false,
          page: 1,
          items_per_page: 50,
        },
      });
    if (path === "/api/model-routes/effective")
      return route.fulfill({ json: { source: "global", model: "QA" } });
    if (path === "/api/voice/capabilities")
      return route.fulfill({
        json: { asr: true, tts, tts_max_chars: 300, tts_max_text_bytes: 4000 },
      });
    if (path === "/api/conversations/batch")
      return route.fulfill({ json: [metadata()] });
    if (path === "/api/conversations/count") return route.fulfill({ json: 1 });
    if (path === "/api/conversations/search")
      return route.fulfill({
        json: { items: [metadata()], next_page_id: null },
      });
    if (path === "/api/conversations")
      return route.fulfill({
        json: url.search
          ? [metadata()]
          : { items: [metadata()], next_page_id: null },
      });
    if (path === api) {
      if (request.method() === "PATCH") {
        const update = request.postDataJSON() as {
          title?: string;
          fallback_title?: string;
        };
        titleUpdates.push(update);
        if (!explicitTitle && !fallbackTitle)
          fallbackTitle = update.fallback_title;
        if (update.title) explicitTitle = update.title;
      }
      return route.fulfill({ json: metadata() });
    }
    if (
      path === `${api}/runtime/ensure` ||
      path === "/api/auth/workspace-session"
    )
      return route.fulfill({ status: 204 });
    if (path === `${api}/history` || path === `${api}/events/search`) {
      const older = url.searchParams.has("page_id");
      if (older) olderRequests += 1;
      return route.fulfill({
        json: {
          items: (older
            ? events.slice(0, olderCount)
            : events.slice(olderCount)
          ).reverse(),
          tail_seq: events.length - 1,
          next_page_id: !older && olderCount ? "older" : null,
        },
      });
    }
    if (path === `${api}/events/count`)
      return route.fulfill({ json: { count: events.length } });
    if (path === `${api}/resources`)
      return route.fulfill({ json: { skills: [], mcp: [], mcp_skipped: [] } });
    if (path === `${api}/file/list`)
      return route.fulfill({ json: { paths: files, isTruncated: false } });
    if (path.startsWith(`${api}/workspace/`)) {
      return path.endsWith(".html")
        ? route.fulfill({
            contentType: "text/html; charset=utf-8",
            body: "<!doctype html><html lang='zh'><meta charset='utf-8'><h1>工作区 HTML 产物</h1></html>",
          })
        : route.fulfill({
            contentType: "text/plain; charset=utf-8",
            body: "# 工作区文档\n\n文件内容。",
          });
    }
    if (request.method() === "POST") {
      posts.push({
        path,
        body: request.postData() ? request.postDataJSON() : null,
      });
      if (path === "/api/voice/speech")
        return route.fulfill({ contentType: "audio/wav", body: sound });
      return route.fulfill({ json: { success: true, id } });
    }
    if (path.endsWith("/status"))
      return route.fulfill({
        json: { configured: true, has_credentials: true, model: "QA" },
      });
    return route.fulfill({ json: {} });
  });
  await page.goto(`/conversations/${id}`);
  await expect(page.getByTestId("chat-scroll-container")).toBeVisible({
    timeout: 20_000,
  });
  await expect.poll(() => connections, { timeout: 10_000 }).toBeGreaterThan(0);
  return {
    send,
    posts,
    titleUpdates,
    setTitle: (next: string) => {
      explicitTitle = next;
    },
    disconnect: () =>
      socket.close({ code: 1011, reason: "QA connection interruption" }),
    connections: () => connections,
    olderRequests: () => olderRequests,
    durable: (seq: number, event: RecordedEvent) =>
      send({
        type: "durable",
        seq,
        event: { ...event, seq, timestamp: replyTime(seq) },
      }),
    status: (next: string) => {
      status = next;
      send({
        type: "transient",
        event: { ...state(next), timestamp: replyTime(events.length + 10) },
      });
    },
  };
}
