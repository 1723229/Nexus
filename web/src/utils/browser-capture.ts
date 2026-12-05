import type { AgentEvent } from "#/types/agent-server/core";
import {
  isACPToolCallEvent,
  isBrowserNavigateActionEvent,
  isBrowserObservationEvent,
} from "#/types/agent-server/type-guards";

export function getBrowserCapture(events: AgentEvent[]) {
  const urls = new Map<string, string>();
  let nativeUrl = "";
  let capture: { url: string; screenshotSrc: string } | null = null;
  for (const event of events) {
    if (isBrowserNavigateActionEvent(event)) nativeUrl = event.action.url;
    if (isBrowserObservationEvent(event) && event.observation.screenshot_data) {
      capture = {
        url: nativeUrl,
        screenshotSrc: event.observation.screenshot_data,
      };
    }
    if (
      !isACPToolCallEvent(event) ||
      event.status !== "completed" ||
      event.is_error
    )
      continue;
    // Playwright MCP tools are named browser_navigate, browser_take_screenshot,
    // etc. Keep each server's last reported page separate.
    const name = /(.*?)\bbrowser_([a-z_]+)\b/i.exec(
      event.title.replaceAll("__", "."),
    );
    if (!name) continue;
    const server = name[1];
    const raw = event.raw_output as {
      content?: unknown;
      result?: { content?: unknown };
    } | null;
    const blocks = (event.content ?? []).flatMap((block) =>
      block.type === "content" ? [block.content] : [],
    );
    if (Array.isArray(raw)) blocks.push(...raw);
    else if (Array.isArray(raw?.content)) blocks.push(...raw.content);
    else if (Array.isArray(raw?.result?.content))
      blocks.push(...raw.result.content);
    let image: string | undefined;
    for (const block of blocks) {
      if (!block || typeof block !== "object") continue;
      const item = block as Record<string, unknown>;
      if (item.type === "text" && typeof item.text === "string") {
        const url = /^### Page\r?\n- Page URL: (\S+)$/m.exec(item.text)?.[1];
        if (url) urls.set(server, /^https?:\/\//i.test(url) ? url : "");
      }
      const mime = item.mimeType ?? item.mime_type;
      if (
        item.type === "image" &&
        typeof mime === "string" &&
        /^image\/(png|jpeg|webp)$/.test(mime) &&
        typeof item.data === "string" &&
        item.data
      ) {
        image = `data:${mime};base64,${item.data}`;
      }
    }
    if (name[2] === "take_screenshot" && image) {
      capture = { url: urls.get(server) ?? "", screenshotSrc: image };
    }
  }
  return capture;
}
