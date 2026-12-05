import {
  MCP_SECRET_MASK,
  type McpScope,
  type McpServer,
  type McpServerInput,
  type McpServerPatch,
  type McpTransport,
} from "#/api/mcp-registry/mcp-registry.api";

/** What the editor holds: text boxes, not the API's shapes. */
export interface McpFormValues {
  name: string;
  transport: McpTransport;
  scope: McpScope;
  command: string;
  args: string;
  url: string;
  timeout: string;
  env: string;
  headers: string;
}

export const EMPTY_MCP_FORM: McpFormValues = {
  name: "",
  transport: "stdio",
  scope: "user",
  command: "",
  args: "",
  url: "",
  timeout: "",
  env: "",
  headers: "",
};

export type McpFormError =
  "name" | "command" | "url" | "timeout" | "env" | "headers";

const NAME_PATTERN = /^[a-zA-Z0-9_-]+$/;

/** KEY=value per line; null when a line has no name or no "=". Blank lines are skipped. */
export function parsePairs(text: string): Record<string, string> | null {
  const pairs: Record<string, string> = {};
  for (const line of text.split("\n")) {
    if (line.trim() === "") continue;
    const at = line.indexOf("=");
    const key = at > 0 ? line.slice(0, at).trim() : "";
    if (!key) return null;
    pairs[key] = line.slice(at + 1).trim();
  }
  return pairs;
}

/** A stored server's secret names, each with the mask, as editable lines. */
function maskedLines(names: Record<string, string> | undefined): string {
  return Object.keys(names ?? {})
    .map((key) => `${key}=${MCP_SECRET_MASK}`)
    .join("\n");
}

export function formFromServer(server: McpServer): McpFormValues {
  const scope: McpScope = server.bindings.some((b) => b.scope === "global")
    ? "global"
    : "user";
  return {
    name: server.name,
    transport: server.transport,
    scope,
    command: server.command ?? "",
    args: server.args.join("\n"),
    url: server.url ?? "",
    timeout: server.timeout === null ? "" : String(server.timeout),
    env: maskedLines(server.secrets.env),
    headers: maskedLines(server.secrets.headers),
  };
}

/** The first thing wrong with the form, or null. The API checks everything again. */
export function validateForm(values: McpFormValues): McpFormError | null {
  if (!NAME_PATTERN.test(values.name.trim())) return "name";
  if (values.transport === "stdio") {
    const command = values.command.trim();
    if (!command || /\s/.test(command)) return "command";
    if (parsePairs(values.env) === null) return "env";
  } else {
    try {
      const url = new URL(values.url.trim());
      if (url.protocol !== "http:" && url.protocol !== "https:") return "url";
    } catch {
      return "url";
    }
    if (parsePairs(values.headers) === null) return "headers";
  }
  const timeout = values.timeout.trim();
  if (timeout) {
    const seconds = Number(timeout);
    if (!Number.isFinite(seconds) || seconds < 1 || seconds > 3600)
      return "timeout";
  }
  return null;
}

function argList(text: string): string[] {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
}

/** The request that defines a new server; the form must already be valid. */
export function buildCreate(values: McpFormValues): McpServerInput {
  const input: McpServerInput = {
    name: values.name.trim(),
    transport: values.transport,
    scope: values.scope,
  };
  if (values.transport === "stdio") {
    input.command = values.command.trim();
    input.args = argList(values.args);
    input.env = parsePairs(values.env) ?? {};
  } else {
    input.url = values.url.trim();
    input.headers = parsePairs(values.headers) ?? {};
    if (values.timeout.trim()) input.timeout = Number(values.timeout);
  }
  return input;
}

/** Secrets are a sparse patch: a name the form dropped is deleted, a masked value is kept. */
function secretPatch(
  stored: Record<string, string> | undefined,
  text: string,
): Record<string, string | null> | undefined {
  const next = parsePairs(text) ?? {};
  const patch: Record<string, string | null> = { ...next };
  for (const key of Object.keys(stored ?? {})) {
    if (!(key in next)) patch[key] = null;
  }
  return Object.keys(patch).length > 0 ? patch : undefined;
}

/** Only what changed, so a save never writes back a value the page never saw. */
export function buildPatch(
  server: McpServer,
  values: McpFormValues,
): McpServerPatch {
  const patch: McpServerPatch = {};
  if (values.name.trim() !== server.name) patch.name = values.name.trim();

  if (server.transport === "stdio") {
    if (values.command.trim() !== (server.command ?? ""))
      patch.command = values.command.trim();
    const args = argList(values.args);
    if (args.join("\n") !== server.args.join("\n")) patch.args = args;
    const env = secretPatch(server.secrets.env, values.env);
    if (env) patch.env = env;
  } else {
    if (values.url.trim() !== (server.url ?? "")) patch.url = values.url.trim();
    const headers = secretPatch(server.secrets.headers, values.headers);
    if (headers) patch.headers = headers;
    const timeout = values.timeout.trim();
    if (timeout && Number(timeout) !== server.timeout)
      patch.timeout = Number(timeout);
  }
  return patch;
}

/** True when the form changes nothing the API stores. */
export function isUnchanged(patch: McpServerPatch): boolean {
  return (
    Object.keys(patch).length === 0 ||
    (Object.keys(patch).length === 1 &&
      (patch.env !== undefined || patch.headers !== undefined) &&
      Object.values(patch.env ?? patch.headers ?? {}).every(
        (value) => value === MCP_SECRET_MASK,
      ))
  );
}
