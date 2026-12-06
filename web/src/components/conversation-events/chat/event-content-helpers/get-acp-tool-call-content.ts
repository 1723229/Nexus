import { ACPToolCallEvent } from "#/types/agent-server/core/events/acp-tool-call-event";
import i18n from "#/i18n";
import { MAX_CONTENT_LENGTH } from "./shared";
import { I18nKey } from "#/i18n/declaration";
import { markdownFence, markdownInlineCode } from "#/utils/markdown-fence";

/**
 * Match active tool calls to action titles and settled calls to result titles.
 */
export const getACPToolCallTitleKey = (event: ACPToolCallEvent): string => {
  if (event.status === null) return I18nKey.ACTION_MESSAGE$ACP_TOOL;
  const active =
    !event.is_error &&
    (event.status === "pending" || event.status === "in_progress");
  switch (event.tool_kind) {
    case "execute":
      return active
        ? I18nKey.ACTION_MESSAGE$ACP_RUN
        : I18nKey.OBSERVATION_MESSAGE$RUN;
    case "edit":
      return active
        ? I18nKey.ACTION_MESSAGE$ACP_EDIT
        : I18nKey.OBSERVATION_MESSAGE$EDIT;
    case "read":
      return active
        ? I18nKey.ACTION_MESSAGE$ACP_READ
        : I18nKey.OBSERVATION_MESSAGE$READ;
    case "fetch":
      return active
        ? I18nKey.ACTION_MESSAGE$ACP_FETCH
        : I18nKey.ACTION_MESSAGE$ACP_TOOL;
    default:
      return I18nKey.ACTION_MESSAGE$ACP_TOOL;
  }
};

// English verb prefixes ACP servers sometimes inline into the title.
// Claude Code emits ``"Read /Users/foo/bar"`` for a read tool — combined
// with the i18n template ``"Reading <cmd>{{title}}</cmd>"`` that lands as
// ``"Reading Read /Users/foo/bar"``. The redundant leading verb is the
// part we strip; the template's own verb (which is i18n'd) stays.
//
// Keyed by ``tool_kind`` so the strip is scoped to where double-verbing
// actually shows up. The english-only check is intentional — ACP servers
// are anglophone tools and emit english titles regardless of the user's
// canvas locale; matching translated verbs would mean every locale's
// strip list goes stale the moment a new server is added.
const REDUNDANT_TITLE_PREFIXES: Partial<Record<string, readonly string[]>> = {
  read: ["Read"],
  edit: ["Edit", "Write"],
  execute: ["Bash", "Run"],
  fetch: ["Fetch", "WebFetch"],
};

/**
 * Strip a leading verb from ``event.title`` that would duplicate the
 * verb baked into the i18n template (see ``REDUNDANT_TITLE_PREFIXES``).
 *
 * The match is anchored, case-sensitive, and requires the prefix to be
 * followed by whitespace so a token like ``"Reads"`` (an actual verb
 * elsewhere in the title) is left alone. If no prefix matches, the title
 * is returned verbatim.
 */
export const stripRedundantTitlePrefix = (event: ACPToolCallEvent): string => {
  const title = event.title;
  const tool_kind = event.tool_kind;
  if (!title || !tool_kind) return title;
  const prefixes = REDUNDANT_TITLE_PREFIXES[tool_kind];
  if (!prefixes) return title;
  for (const prefix of prefixes) {
    if (
      title.length > prefix.length &&
      title.startsWith(prefix) &&
      /\s/.test(title.charAt(prefix.length))
    ) {
      return title.slice(prefix.length).trimStart();
    }
  }
  return title;
};

/**
 * Stringify an arbitrary raw_input / raw_output payload for markdown
 * rendering. Strings pass through; objects are pretty-printed JSON.
 */
const stringifyPayload = (value: unknown): string => {
  if (value === null || value === undefined) return "";
  if (typeof value === "string") return value;
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
};

const truncate = (content: string): string =>
  content.length > MAX_CONTENT_LENGTH
    ? `${content.slice(0, MAX_CONTENT_LENGTH)}...`
    : content;

const asRecord = (value: unknown): Record<string, unknown> | null =>
  value !== null && typeof value === "object"
    ? (value as Record<string, unknown>)
    : null;

export function getACPToolResource(event: ACPToolCallEvent) {
  if (event.title === "ToolSearch") return { kind: "discovery" } as const;
  const mcp =
    /^mcp__([\w-]+?)__([\w-]+)$/.exec(event.title) ??
    /^mcp\.([\w-]+)\.([\w-]+)$/.exec(event.title);
  if (mcp) return { kind: "mcp", server: mcp[1], operation: mcp[2] } as const;

  if (
    event.tool_kind !== "read" ||
    event.is_error ||
    event.status !== "completed"
  )
    return null;

  const input = asRecord(event.raw_input);
  const path = input?.file_path ?? input?.path;
  if (typeof path !== "string") return null;
  const skill =
    /(?:^|\/)conversations\/[\da-f-]{32,36}\/acp\/skills\/([\w.-]+)\/SKILL\.md$/i.exec(
      path.replaceAll("\\", "/"),
    );
  return skill ? ({ kind: "skill", name: skill[1] } as const) : null;
}

export type ACPToolAttachment =
  | { type: "image" | "audio"; src: string }
  | {
      type: "resource";
      name: string;
      uri: string;
      data?: string;
      mimeType?: string;
    }
  | { type: "terminal"; id: string };

type ACPDisplayBlock =
  | { type: "text"; text: string; language: string }
  | { type: "diff"; path: string; oldText: string | null; newText: string }
  | ACPToolAttachment;

const IMAGE_MIME_TYPES = new Set([
  "image/png",
  "image/jpeg",
  "image/gif",
  "image/webp",
  "image/avif",
]);
const AUDIO_MIME_TYPES = new Set([
  "audio/wav",
  "audio/mpeg",
  "audio/mp4",
  "audio/ogg",
  "audio/webm",
  "audio/flac",
]);

function base64Field(value: unknown) {
  if (
    typeof value !== "string" ||
    !value ||
    value.length > 4 * 1024 * 1024 ||
    value.length % 4 === 1 ||
    (value.endsWith("=") && value.length % 4 !== 0) ||
    !/^[A-Za-z0-9+/]+={0,2}$/.test(value)
  )
    return undefined;
  return value;
}

function mediaBlock(
  value: Record<string, unknown>,
  type: "image" | "audio",
): ACPToolAttachment | null {
  const mime = value.mime_type ?? value.mimeType;
  const data = base64Field(value.data ?? value.blob);
  const allowed = type === "image" ? IMAGE_MIME_TYPES : AUDIO_MIME_TYPES;
  return typeof mime === "string" && allowed.has(mime) && data
    ? { type, src: `data:${mime};base64,${data}` }
    : null;
}

// A text block that is exactly one fenced code block (claude-agent-acp
// markdown-escapes file reads and shell output this way). Captures the fence,
// its language and the body so the body can be re-fenced after truncation
// without leaving an unterminated fence behind.
const WHOLLY_FENCED_RE = /^(`{3,})([^`\n]*)\n([\s\S]*?)\n?\1[ \t]*$/;

const toTextBlock = (text: string): ACPDisplayBlock | null => {
  const trimmed = text.trim();
  if (!trimmed) return null;
  const fenced = WHOLLY_FENCED_RE.exec(trimmed);
  return fenced
    ? { type: "text", text: fenced[3], language: fenced[2].trim() }
    : { type: "text", text: trimmed, language: "" };
};

/**
 * Normalize ``event.content`` — the client-facing view of an ACP tool call —
 * into the blocks the card can display. The SDK persists blocks as snake_case
 * (``old_text``) while the ACP wire uses camelCase (``oldText``); both are
 * accepted. Media and resources remain structured for the tool detail panel.
 */
export const getACPDisplayBlocks = (
  event: ACPToolCallEvent,
): ACPDisplayBlock[] => {
  if (!Array.isArray(event.content)) return [];
  const blocks: ACPDisplayBlock[] = [];
  for (const value of event.content ?? []) {
    const block = asRecord(value);
    if (!block) continue;
    if (block.type === "diff") {
      const path = block.path;
      const newText = block.new_text ?? block.newText;
      const oldText = block.old_text ?? block.oldText ?? null;
      if (
        typeof path === "string" &&
        typeof newText === "string" &&
        (oldText === null || typeof oldText === "string")
      ) {
        blocks.push({ type: "diff", path, oldText, newText });
      }
    } else if (block.type === "terminal") {
      const id = block.terminal_id ?? block.terminalId;
      if (typeof id === "string" && id) blocks.push({ type: "terminal", id });
    } else if (block.type === "content") {
      const inner = asRecord(block.content);
      if (inner?.type === "text") {
        const textBlock =
          typeof inner.text === "string" ? toTextBlock(inner.text) : null;
        if (textBlock) blocks.push(textBlock);
      } else if (inner?.type === "image" || inner?.type === "audio") {
        const media = mediaBlock(inner, inner.type);
        if (media) blocks.push(media);
      } else if (
        inner?.type === "resource" ||
        inner?.type === "resource_link"
      ) {
        const resource =
          inner.type === "resource" ? asRecord(inner.resource) : inner;
        if (!resource) continue;
        const uri = typeof resource.uri === "string" ? resource.uri : "";
        const mime = resource.mime_type ?? resource.mimeType;
        const media =
          typeof mime === "string" &&
          (mime.startsWith("image/") || mime.startsWith("audio/"))
            ? mediaBlock(
                resource,
                mime.startsWith("image/") ? "image" : "audio",
              )
            : null;
        if (media) {
          blocks.push(media);
          continue;
        }
        const data = base64Field(resource.blob);
        if (uri) {
          blocks.push({
            type: "resource",
            name:
              [resource.title, resource.name].find(
                (name): name is string =>
                  typeof name === "string" && !!name.trim(),
              ) ?? uri,
            uri,
            data,
            mimeType: typeof mime === "string" ? mime : undefined,
          });
        }
        const textBlock =
          typeof resource.text === "string" ? toTextBlock(resource.text) : null;
        if (textBlock) blocks.push(textBlock);
      }
    }
  }
  return blocks;
};

const diffLines = (text: string | null, prefix: string): string[] =>
  text
    ? text
        .replace(/\n$/, "")
        .split("\n")
        .map((line) => prefix + line)
    : [];

const formatDiffBlock = (
  block: Extract<ACPDisplayBlock, { type: "diff" }>,
): string => {
  const body = [
    ...diffLines(block.oldText, "- "),
    ...diffLines(block.newText, "+ "),
  ].join("\n");
  return `${markdownInlineCode(block.path)}\n${markdownFence(truncate(body), "diff")}`;
};

/**
 * Build the markdown-flavored body for an ACP tool call card. Mirrors the
 * shape of ``getTerminalObservationContent`` (``Command:`` + ``Output:``
 * fenced blocks) so the rendered card lines up with regular Nexus
 * observations.
 *
 * The body prefers ``content``, the ACP field meant for display: ``diff``
 * blocks render as a diff under the file path, and text blocks as the output.
 * ``raw_output`` is provider-defined — absent for Gemini CLI, the model-facing
 * tool result for Claude Code — so it is only used when ``content`` has
 * nothing displayable, with the same "(no output)" fallback copy used by the
 * bash observation renderer.
 *
 * For ``tool_kind === "execute"`` we surface ``raw_input.command`` as the
 * command line; for others we fall back to a pretty-printed JSON dump of
 * the input, unless a diff already shows what the call changed.
 */
export const getACPToolCallContent = (event: ACPToolCallEvent): string => {
  const toolKind = event.tool_kind;
  const rawInput = event.raw_input;
  const rawOutput = event.raw_output;
  const isError = event.is_error || event.status === "failed";
  const active =
    !isError && (event.status === "pending" || event.status === "in_progress");

  const blocks = getACPDisplayBlocks(event);
  const diffBlocks = blocks.filter((block) => block.type === "diff");
  const textBlocks = blocks.filter((block) => block.type === "text");

  const sections: string[] = [];
  if (getACPToolResource(event)?.kind === "mcp") {
    sections.push(markdownInlineCode(event.title));
  }

  // Input block — command for execute, JSON dump otherwise.
  if (
    toolKind === "execute" &&
    rawInput &&
    typeof rawInput === "object" &&
    "command" in rawInput &&
    typeof (rawInput as { command: unknown }).command === "string"
  ) {
    const { command } = rawInput as { command: string };
    sections.push(`Command: ${markdownInlineCode(command)}`);
  } else if (
    diffBlocks.length === 0 &&
    rawInput !== null &&
    rawInput !== undefined &&
    rawInput !== ""
  ) {
    const inputStr = stringifyPayload(rawInput);
    if (inputStr.trim()) {
      sections.push(`Input:\n${markdownFence(inputStr, "json")}`);
    }
  }

  sections.push(...diffBlocks.map(formatDiffBlock));

  const outputLabel = isError ? "**Error:**" : "Output:";
  if (textBlocks.length > 0) {
    const outputs = textBlocks.map((block) =>
      markdownFence(truncate(block.text), block.language),
    );
    sections.push(`${outputLabel}\n${outputs.join("\n\n")}`);
  } else {
    // Output block — matches the bash observation layout exactly. A diff
    // already shows what the call did, so raw_output is skipped alongside
    // one — except on failure, where it may be the only place the error lives.
    const outputStr = truncate(stringifyPayload(rawOutput).trim());
    if (
      diffBlocks.length === 0 &&
      (outputStr || (!active && blocks.length === 0))
    ) {
      const outputBody =
        outputStr || i18n.t(I18nKey.OBSERVATION$COMMAND_NO_OUTPUT);
      sections.push(`${outputLabel}\n${markdownFence(outputBody)}`);
    } else if (isError && outputStr) {
      sections.push(`${outputLabel}\n${markdownFence(outputStr)}`);
    }
  }

  return sections.join("\n\n");
};
