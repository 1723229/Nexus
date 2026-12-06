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

/** Synthesize the whole text unless it exceeds the provider's character or byte limit. */
export function speechSegments(
  markdown: string,
  maxChars: number,
  maxBytes: number,
): string[] {
  const body = splitInlineThink(markdown, { streaming: true }).message;
  const text = prose(fromMarkdown(body)).trim();
  const segments: string[] = [];
  const encoder = new TextEncoder();
  const chars = Array.from(text);
  const sizes = chars.map(
    (char) => encoder.encode(JSON.stringify(char)).length - 2,
  );
  for (let start = 0; start < chars.length;) {
    let end = start;
    let bytes = 0;
    let sentence = start;
    let word = start;
    while (
      end < chars.length &&
      end - start < maxChars &&
      bytes + sizes[end] <= maxBytes
    ) {
      const char = chars[end];
      bytes += sizes[end++];
      if (/\s/u.test(char)) word = end - 1;
      if (
        /[。！？!?\n]/u.test(char) ||
        (char === "." && /\s/u.test(chars[end] ?? ""))
      ) {
        sentence = end;
      }
    }
    if (end === start) throw new Error("Unsupported speech limit");
    // Prefer a natural break only when this request would exceed the limit.
    // An oversized token still has a code-point boundary to make progress.
    const wordBoundary = /\s/u.test(chars[end] ?? "") ? end : word;
    const cut =
      end === chars.length
        ? end
        : sentence > start
          ? sentence
          : wordBoundary > start
            ? wordBoundary
            : end;
    const segment = chars.slice(start, cut).join("").trim();
    if (segment) segments.push(segment);
    start = cut;
    while (start < chars.length && /\s/u.test(chars[start])) start += 1;
  }
  return segments;
}
