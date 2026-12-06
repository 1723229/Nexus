import http from "node:http";
import type { AddressInfo } from "node:net";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import {
  afterAll,
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
} from "vitest";
import { configure } from "@testing-library/react";
import MCPPage from "#/routes/mcp";
import { clearCsrfToken } from "@nexus/client";
import { ActiveBackendProvider } from "#/contexts/active-backend-context";
import {
  __resetActiveStoreForTests,
  setActiveSelection,
  setRegisteredBackends,
} from "#/api/backend-registry/active-store";

// The whole suite runs these in parallel with others; a busy machine needs more than one second.
configure({ asyncUtilTimeout: 5000 });

/**
 * The page runs against a real HTTP server on this machine that keeps the registry in memory and
 * records every request. It stands in for the Nexus API's MCP routes; the browser run against the
 * real API is a separate step.
 */
const MASK = "**********";
const SECRET = "sk-secret-value-123";

interface Seen {
  method: string;
  url: string;
  body: string;
}

let server: http.Server;
let origin = "";
let seen: Seen[] = [];
let servers: unknown[] = [];
let me: { id: number; is_superuser: boolean } = { id: 1, is_superuser: false };

const stdioServer = (over: Record<string, unknown> = {}) => ({
  id: 10,
  name: "files",
  transport: "stdio",
  description: null,
  command: "npx",
  args: ["-y", "server"],
  url: null,
  timeout: null,
  secrets: { env: { TOKEN: MASK } },
  created_by: 1,
  bindings: [
    { id: 100, mcp_server_id: 10, scope: "user", name: "files", enabled: true },
  ],
  ...over,
});

const remoteServer = () =>
  stdioServer({
    id: 11,
    name: "search",
    transport: "http",
    command: null,
    args: [],
    url: "https://mcp.example.com/api",
    secrets: { headers: { Authorization: MASK } },
    bindings: [
      {
        id: 101,
        mcp_server_id: 11,
        scope: "user",
        name: "search",
        enabled: false,
      },
    ],
  });

beforeAll(async () => {
  server = http.createServer((req, res) => {
    const chunks: Buffer[] = [];
    req.on("data", (chunk: Buffer) => chunks.push(chunk));
    req.on("end", () => {
      const body = Buffer.concat(chunks).toString();
      seen.push({ method: req.method ?? "", url: req.url ?? "", body });
      const send = (status: number, payload: unknown) => {
        res.writeHead(status, { "content-type": "application/json" });
        res.end(JSON.stringify(payload));
      };
      const url = req.url ?? "";
      if (url === "/api/v1/auth/check-auth") {
        send(200, {
          authenticated: true,
          user: { username: "ada", email: "ada@example.com", ...me },
        });
      } else if (url === "/api/v1/auth/csrf/refresh") {
        send(200, { csrf_token: "t" });
      } else if (url === "/api/mcp/servers" && req.method === "GET") {
        send(200, servers);
      } else if (url === "/api/mcp/servers" && req.method === "POST") {
        send(201, stdioServer({ id: 12, name: "created" }));
      } else if (url.endsWith("/test")) {
        send(200, { ok: true, tools: ["a", "b"] });
      } else if (req.method === "DELETE") {
        send(204, {});
      } else {
        send(200, {});
      }
    });
  });
  await new Promise<void>((resolve) => {
    server.listen(0, "127.0.0.1", resolve);
  });
  origin = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
});

afterAll(async () => {
  await new Promise<void>((resolve) => {
    server.close(() => resolve());
  });
});

beforeEach(() => {
  seen = [];
  servers = [stdioServer(), remoteServer()];
  me = { id: 1, is_superuser: false };
  clearCsrfToken();
  window.localStorage.clear();
  __resetActiveStoreForTests();
  setRegisteredBackends([
    { id: "t", name: "t", host: origin, apiKey: "", kind: "local" },
  ]);
  setActiveSelection({ backendId: "t" });
});

afterEach(() => {
  cleanup();
  clearCsrfToken();
  window.localStorage.clear();
  __resetActiveStoreForTests();
});

function renderPage() {
  return render(<MCPPage />, {
    wrapper: ({ children }) => (
      <QueryClientProvider
        client={
          new QueryClient({ defaultOptions: { queries: { retry: false } } })
        }
      >
        <ActiveBackendProvider>{children}</ActiveBackendProvider>
      </QueryClientProvider>
    ),
  });
}

// The sign-in check refreshes the CSRF token with a POST; that is not a registry write.
const writes = () =>
  seen.filter(
    (entry) => entry.method !== "GET" && !entry.url.includes("/auth/"),
  );

describe("MCPPage against the registry", () => {
  it("lists each server with its kind and where it is in force, and never a secret", async () => {
    renderPage();

    const cards = await screen.findAllByTestId("mcp-server-item");
    expect(cards).toHaveLength(2);
    expect(screen.getByTestId("mcp-server-detail-10")).toHaveTextContent(
      "npx -y server",
    );
    expect(screen.getByTestId("mcp-server-detail-11")).toHaveTextContent(
      "https://mcp.example.com/api",
    );
    expect(screen.getByTestId("mcp-page").textContent).not.toContain(SECRET);
  });

  it("says so when there are none", async () => {
    servers = [];
    renderPage();

    expect(
      await screen.findByTestId("mcp-installed-empty"),
    ).toBeInTheDocument();
  });

  it("shows a global server as global", async () => {
    servers = [
      stdioServer({
        bindings: [
          {
            id: 102,
            mcp_server_id: 10,
            scope: "global",
            name: "files",
            enabled: true,
          },
        ],
        created_by: 99,
      }),
    ];
    renderPage();

    await screen.findByTestId("mcp-server-item");
    expect(screen.getByTestId("mcp-scope-10").textContent).toBe(
      "MCP$SCOPE_BADGE_GLOBAL",
    );
  });

  it("filters global and personal bindings and shows an empty filtered list", async () => {
    servers = [stdioServer()];
    renderPage();
    expect(await screen.findAllByTestId("mcp-server-item")).toHaveLength(1);

    const global = screen.getByRole("button", {
      name: "MCP$SCOPE_BADGE_GLOBAL",
    });
    fireEvent.click(global);
    expect(global).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByTestId("mcp-server-item")).not.toBeInTheDocument();
    expect(screen.getByTestId("mcp-installed-empty")).toHaveTextContent(
      "COMMON$NO_RESULTS",
    );

    fireEvent.click(
      screen.getByRole("button", { name: "MCP$SCOPE_BADGE_USER" }),
    );
    expect(screen.getByTestId("mcp-scope-10")).toHaveTextContent(
      "MCP$SCOPE_BADGE_USER",
    );
    fireEvent.click(screen.getByRole("button", { name: "SETTINGS$ALL" }));
    expect(screen.getAllByTestId("mcp-server-item")).toHaveLength(1);
  });

  it.each([false, true])(
    "shows both scopes and enforces global save permission (admin: %s)",
    async (isAdmin) => {
      me.is_superuser = isAdmin;
      renderPage();
      fireEvent.click(await screen.findByTestId("mcp-add-custom-server"));
      const scope = await screen.findByTestId("mcp-scope");
      fireEvent.change(screen.getByTestId("mcp-name"), {
        target: { value: "new-server" },
      });
      fireEvent.change(screen.getByTestId("mcp-command"), {
        target: { value: "node" },
      });
      expect(scope).toHaveValue("user");
      fireEvent.change(scope, { target: { value: "global" } });

      const save = screen.getByTestId("mcp-save");
      if (isAdmin) {
        expect(save).toBeEnabled();
        fireEvent.click(save);
        await waitFor(() => expect(writes()).toHaveLength(1));
        expect(JSON.parse(writes()[0].body)).toMatchObject({ scope: "global" });
      } else {
        expect(save).toBeDisabled();
        expect(
          screen.getByText("COMMON$GLOBAL_SCOPE_ADMIN_ONLY"),
        ).toBeVisible();
        fireEvent.submit(save.closest("form")!);
        expect(writes()).toHaveLength(0);
        fireEvent.change(scope, { target: { value: "user" } });
        expect(save).toBeEnabled();
      }
    },
  );

  it("adds a command server with its arguments and secrets in the request", async () => {
    renderPage();
    fireEvent.click(await screen.findByTestId("mcp-add-custom-server"));
    await screen.findByTestId("mcp-custom-editor");

    fireEvent.change(screen.getByTestId("mcp-name"), {
      target: { value: "files2" },
    });
    fireEvent.change(screen.getByTestId("mcp-command"), {
      target: { value: "npx" },
    });
    fireEvent.change(screen.getByTestId("mcp-args"), {
      target: { value: "-y\nserver" },
    });
    fireEvent.change(screen.getByTestId("mcp-env"), {
      target: { value: `TOKEN=${SECRET}` },
    });
    fireEvent.click(screen.getByTestId("mcp-save"));

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].method).toBe("POST");
    expect(JSON.parse(writes()[0].body)).toEqual({
      name: "files2",
      transport: "stdio",
      scope: "user",
      command: "npx",
      args: ["-y", "server"],
      env: { TOKEN: SECRET },
    });
    await waitFor(() =>
      expect(screen.queryByTestId("mcp-custom-editor")).not.toBeInTheDocument(),
    );
  });

  it("does not send a form that is not valid", async () => {
    renderPage();
    fireEvent.click(await screen.findByTestId("mcp-add-custom-server"));
    await screen.findByTestId("mcp-custom-editor");

    fireEvent.change(screen.getByTestId("mcp-name"), {
      target: { value: "bad name" },
    });
    fireEvent.click(screen.getByTestId("mcp-save"));

    await waitFor(() =>
      expect(screen.getByTestId("mcp-custom-editor")).toBeInTheDocument(),
    );
    expect(writes()).toHaveLength(0);
  });

  it("opens a stored server with its secret names and a mask, never the value", async () => {
    renderPage();
    fireEvent.click(
      within((await screen.findAllByTestId("mcp-server-item"))[0]).getByRole(
        "button",
      ),
    );

    const env = (await screen.findByTestId("mcp-env")) as HTMLTextAreaElement;
    expect(env.value).toBe(`TOKEN=${MASK}`);
    expect(document.body.textContent).not.toContain(SECRET);
  });

  it("saves with nothing changed without writing anything", async () => {
    renderPage();
    fireEvent.click(
      within((await screen.findAllByTestId("mcp-server-item"))[0]).getByRole(
        "button",
      ),
    );
    await screen.findByTestId("mcp-custom-editor");

    fireEvent.click(screen.getByTestId("mcp-save"));

    await waitFor(() =>
      expect(screen.queryByTestId("mcp-custom-editor")).not.toBeInTheDocument(),
    );
    expect(writes()).toHaveLength(0);
  });

  it("patches only what changed, and deletes a secret whose line was removed", async () => {
    renderPage();
    fireEvent.click(
      within((await screen.findAllByTestId("mcp-server-item"))[0]).getByRole(
        "button",
      ),
    );
    await screen.findByTestId("mcp-custom-editor");

    fireEvent.change(screen.getByTestId("mcp-command"), {
      target: { value: "node" },
    });
    fireEvent.change(screen.getByTestId("mcp-env"), { target: { value: "" } });
    fireEvent.click(screen.getByTestId("mcp-save"));

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].method).toBe("PATCH");
    expect(writes()[0].url).toBe("/api/mcp/servers/10");
    expect(JSON.parse(writes()[0].body)).toEqual({
      command: "node",
      env: { TOKEN: null },
    });
  });

  it("switches a server off through its binding", async () => {
    renderPage();
    const toggle = await screen.findByTestId("mcp-installed-toggle-10");

    fireEvent.click(toggle.querySelector("button") ?? toggle);

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].method).toBe("PATCH");
    expect(writes()[0].url).toBe("/api/mcp/servers/bindings/100");
    expect(JSON.parse(writes()[0].body)).toEqual({ enabled: false });
  });

  it("deletes a server after confirmation", async () => {
    renderPage();
    fireEvent.click(
      within((await screen.findAllByTestId("mcp-server-item"))[0]).getByRole(
        "button",
      ),
    );
    fireEvent.click(await screen.findByTestId("mcp-delete"));
    fireEvent.click(await screen.findByTestId("confirm-button"));

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].method).toBe("DELETE");
    expect(writes()[0].url).toBe("/api/mcp/servers/10");
  });

  it("offers sandbox discovery for commands and probes a stored remote server", async () => {
    renderPage();
    const cards = await screen.findAllByTestId("mcp-server-item");

    fireEvent.click(within(cards[0]).getByRole("button"));
    await screen.findByTestId("mcp-custom-editor");
    expect(screen.getByTestId("mcp-test")).toBeEnabled();
    fireEvent.click(screen.getByTestId("mcp-cancel"));
    await waitFor(() =>
      expect(screen.queryByTestId("mcp-custom-editor")).not.toBeInTheDocument(),
    );

    fireEvent.click(
      within(screen.getAllByTestId("mcp-server-item")[1]).getByRole("button"),
    );
    fireEvent.click(await screen.findByTestId("mcp-test"));

    expect(await screen.findByTestId("mcp-test-result")).toHaveTextContent(
      "MCP$TEST_SUCCESS",
    );
    expect(
      seen.some(
        (entry) =>
          entry.method === "POST" && entry.url === "/api/mcp/servers/11/test",
      ),
    ).toBe(true);
  });

  it("lets somebody who did not make a server read it but not change it", async () => {
    servers = [stdioServer({ created_by: 99 })];
    renderPage();

    fireEvent.click(
      within(await screen.findByTestId("mcp-server-item")).getByRole("button"),
    );

    expect(await screen.findByTestId("mcp-readonly-hint")).toBeInTheDocument();
    expect(screen.queryByTestId("mcp-save")).not.toBeInTheDocument();
    expect(screen.queryByTestId("mcp-delete")).not.toBeInTheDocument();
  });

  it("lets an administrator change somebody else's server", async () => {
    me = { id: 2, is_superuser: true };
    servers = [stdioServer({ created_by: 99 })];
    renderPage();

    fireEvent.click(
      within(await screen.findByTestId("mcp-server-item")).getByRole("button"),
    );

    expect(await screen.findByTestId("mcp-save")).toBeInTheDocument();
    expect(screen.queryByTestId("mcp-readonly-hint")).not.toBeInTheDocument();
  });
});
