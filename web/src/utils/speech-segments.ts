import { fromMarkdown } from "mdast-util-from-markdown";
import type { Nodes } from "mdast";
import { splitInlineThink } from "#/components/conversation-events/chat/event-thought-helpers";

function prose(node: Nodes): string {
  if (
    node.type === "text" ||
    node.type === "inlineCode" ||
    node.type === "code"
  )
    return node.value;
  if (node.type === "image" || node.type === "imageReference")
    return node.alt ?? "";
  if (node.type === "break") return "\n";
  if (!("children" in node)) return "";
  const inline = [
    "paragraph",
    "heading",
    "link",
    "linkReference",
    "strong",
    "emphasis",
    "delete",
  ].includes(node.type);
  return node.children.map(prose).join(inline ? "" : "\n");
}

/** Keep sentences together, accounting for the JSON escapes and UTF-8 bytes sent upstream. */
export function speechSegments(
  markdown: string,
  maxChars: number,
  maxBytes: number,
): string[] {
  const body = splitInlineThink(markdown, { streaming: true }).message;
  const text = prose(fromMarkdown(body)).trim();
  const segments: string[] = [];
  const encoder = new TextEncoder();
  let buffer = "",
    chars = 0,
    bytes = 0;
  const flush = () => {
    if (buffer.trim()) segments.push(buffer.trim());
    buffer = "";
    chars = 0;
    bytes = 0;
  };
  for (const ch of text) {
    const size = encoder.encode(JSON.stringify(ch)).length - 2;
    if (size > maxBytes || maxChars < 1)
      throw new Error("Unsupported speech limit");
    if (chars === Math.min(maxChars, 300) || bytes + size > maxBytes) flush();
    buffer += ch;
    bytes += size;
    chars++;
    if (/[。！？!?\n]/u.test(ch) || (ch === "." && chars > 40)) flush();
  }
  flush();
  return segments;
}
