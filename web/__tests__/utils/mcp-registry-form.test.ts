import { describe, expect, it } from "vitest";
import {
  MCP_SECRET_MASK,
  type McpServer,
} from "#/api/mcp-registry/mcp-registry.api";
import {
  EMPTY_MCP_FORM,
  buildCreate,
  buildPatch,
  formFromServer,
  isUnchanged,
  parsePairs,
  validateForm,
} from "#/utils/mcp-registry-form";

const stdio: McpServer = {
  id: 1,
  name: "files",
  transport: "stdio",
  description: null,
  command: "npx",
  args: ["-y", "server"],
  url: null,
  timeout: null,
  secrets: { env: { TOKEN: MCP_SECRET_MASK, OTHER: MCP_SECRET_MASK } },
  created_by: 1,
  bindings: [
    { id: 5, mcp_server_id: 1, scope: "user", name: "files", enabled: true },
  ],
};

const remote: McpServer = {
  ...stdio,
  id: 2,
  name: "search",
  transport: "http",
  command: null,
  args: [],
  url: "https://mcp.example.com/api",
  timeout: 30,
  secrets: { headers: { Authorization: MCP_SECRET_MASK } },
};

describe("parsePairs", () => {
  it("reads KEY=value lines and keeps '=' inside a value", () => {
    expect(parsePairs("A=1\n\nB=x=y\n")).toEqual({ A: "1", B: "x=y" });
  });

  it("refuses a line with no name or no equals sign", () => {
    expect(parsePairs("=1")).toBeNull();
    expect(parsePairs("nothing")).toBeNull();
  });
});

describe("validateForm", () => {
  const valid = { ...EMPTY_MCP_FORM, name: "files", command: "npx" };

  it("accepts a command server", () => {
    expect(validateForm(valid)).toBeNull();
  });

  it.each([
    [{ name: "has space" }, "name"],
    [{ command: "two words" }, "command"],
    [{ command: "" }, "command"],
    [{ env: "broken" }, "env"],
    [{ timeout: "0" }, "timeout"],
    [{ timeout: "4000" }, "timeout"],
  ])("refuses %o as %s", (change, expected) => {
    expect(validateForm({ ...valid, ...change })).toBe(expected);
  });

  it("checks a remote server's address and headers", () => {
    const base = { ...valid, transport: "http" as const };
    expect(validateForm({ ...base, url: "ftp://x.test" })).toBe("url");
    expect(validateForm({ ...base, url: "not a url" })).toBe("url");
    expect(validateForm({ ...base, url: "https://x.test", headers: "x" })).toBe(
      "headers",
    );
    expect(validateForm({ ...base, url: "https://x.test" })).toBeNull();
  });
});

describe("buildCreate", () => {
  it("sends a command server's command, arguments and secrets", () => {
    const input = buildCreate({
      ...EMPTY_MCP_FORM,
      name: " files ",
      command: "npx",
      args: "-y\n server \n",
      env: "TOKEN=abc",
    });
    expect(input).toEqual({
      name: "files",
      transport: "stdio",
      scope: "user",
      command: "npx",
      args: ["-y", "server"],
      env: { TOKEN: "abc" },
    });
  });

  it("sends a remote server's address, headers and timeout and nothing of a command", () => {
    const input = buildCreate({
      ...EMPTY_MCP_FORM,
      name: "search",
      transport: "http",
      scope: "global",
      url: "https://mcp.example.com/api",
      headers: "Authorization=Bearer x",
      timeout: "20",
      command: "ignored",
    });
    expect(input).toEqual({
      name: "search",
      transport: "http",
      scope: "global",
      url: "https://mcp.example.com/api",
      headers: { Authorization: "Bearer x" },
      timeout: 20,
    });
  });
});

describe("formFromServer and buildPatch", () => {
  it("shows each secret name with the mask, never a value", () => {
    expect(formFromServer(stdio).env).toBe(
      `TOKEN=${MCP_SECRET_MASK}\nOTHER=${MCP_SECRET_MASK}`,
    );
  });

  it("reads the scope from the global binding", () => {
    const global = {
      ...stdio,
      bindings: [{ ...stdio.bindings[0], scope: "global" as const }],
    };
    expect(formFromServer(global).scope).toBe("global");
    expect(formFromServer(stdio).scope).toBe("user");
  });

  it("sends nothing when the form is as it was loaded", () => {
    const patch = buildPatch(stdio, formFromServer(stdio));
    expect(isUnchanged(patch)).toBe(true);
    expect(patch.name).toBeUndefined();
    expect(patch.command).toBeUndefined();
  });

  it("deletes a secret whose line was removed and keeps a masked one", () => {
    const form = {
      ...formFromServer(stdio),
      env: `TOKEN=${MCP_SECRET_MASK}`,
    };
    expect(buildPatch(stdio, form).env).toEqual({
      TOKEN: MCP_SECRET_MASK,
      OTHER: null,
    });
  });

  it("sets a secret the user typed over and never sends a value it did not change", () => {
    const form = {
      ...formFromServer(stdio),
      env: `TOKEN=new\nOTHER=${MCP_SECRET_MASK}`,
    };
    expect(buildPatch(stdio, form).env).toEqual({
      TOKEN: "new",
      OTHER: MCP_SECRET_MASK,
    });
    expect(isUnchanged(buildPatch(stdio, form))).toBe(false);
  });

  it("sends only the fields of a remote server that changed", () => {
    const form = { ...formFromServer(remote), url: "https://other.test/x" };
    expect(buildPatch(remote, form)).toEqual({
      url: "https://other.test/x",
      headers: { Authorization: MCP_SECRET_MASK },
    });
  });

  it("renames", () => {
    expect(
      buildPatch(stdio, { ...formFromServer(stdio), name: "renamed" }).name,
    ).toBe("renamed");
  });
});
