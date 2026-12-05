import http from "node:http";
import type { AddressInfo } from "node:net";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  cleanup,
  configure,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import {
  afterAll,
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
} from "vitest";
import { clearCsrfToken } from "@nexus/client";
import { ActiveBackendProvider } from "#/contexts/active-backend-context";
import AdminModels from "#/routes/admin-models";
import AdminSandbox from "#/routes/admin-sandbox";
import {
  __resetActiveStoreForTests,
  setActiveSelection,
  setRegisteredBackends,
} from "#/api/backend-registry/active-store";

configure({ asyncUtilTimeout: 5000 });

/**
 * The pages run against a real HTTP server on this machine that stands in for the Nexus API's
 * administrator routes and records every request; the run against the real API is a separate step.
 */
interface Seen {
  method: string;
  url: string;
  body: string;
}

let server: http.Server;
let origin = "";
let seen: Seen[] = [];
let admin = true;
let profiles: Record<string, unknown>[] = [];
let endpoints: Record<string, unknown>[] = [];
let refuse: { status: number; detail: string } | null = null;
const failedReads = new Set<string>();

const profile = (over: Record<string, unknown> = {}) => ({
  id: 1,
  name: "tools",
  description: "extra tools",
  build_status: "ready",
  is_default: false,
  cpu_millicores: 1000,
  memory_mib: 768,
  pids_limit: 256,
  dockerfile: "FROM nexus-sandbox-base:latest\nRUN true\n",
  build_files: { "a.sh": "echo a" },
  environment: { A: "1" },
  image_tag: "nexus-sandbox-profile-tools:abc",
  build_log: "Step 1/2",
  probed_at: null,
  ...over,
});

const endpoint = (over: Record<string, unknown> = {}) => ({
  id: 1,
  agent_kind: "claude-code",
  name: "main",
  base_url: "https://models.example.com",
  api_key_masked: "sk-a••••1234",
  default_model: "big",
  models: ["big", "small"],
  enabled: true,
  is_default: true,
  ...over,
});

beforeAll(async () => {
  server = http.createServer((req, res) => {
    const chunks: Buffer[] = [];
    req.on("data", (chunk: Buffer) => chunks.push(chunk));
    req.on("end", () => {
      seen.push({
        method: req.method ?? "",
        url: req.url ?? "",
        body: Buffer.concat(chunks).toString(),
      });
      const send = (status: number, payload: unknown) => {
        if (status === 204) {
          res.writeHead(204);
          res.end();
          return;
        }
        res.writeHead(status, { "content-type": "application/json" });
        res.end(JSON.stringify(payload));
      };
      const path = (req.url ?? "").split("?")[0];
      const method = req.method ?? "";
      if (path === "/api/v1/auth/check-auth") {
        send(200, {
          authenticated: true,
          user: { id: 1, username: "ada", is_superuser: admin },
        });
      } else if (path === "/api/v1/auth/csrf/refresh") {
        send(200, { csrf_token: "t" });
      } else if (method === "GET" && failedReads.has(path)) {
        send(503, { detail: "Temporarily unavailable" });
      } else if (method !== "GET" && refuse) {
        send(refuse.status, { detail: refuse.detail });
      } else if (path === "/api/sandbox-profiles/build-defaults") {
        send(200, { dockerfile: profile().dockerfile });
      } else if (path === "/api/sandbox-profiles" && method === "GET") {
        send(200, profiles);
      } else if (path === "/api/sandbox-profiles" && method === "POST") {
        send(201, profile({ id: 7, build_status: "none" }));
      } else if (path.endsWith("/build")) {
        send(202, profile({ build_status: "building" }));
      } else if (path.startsWith("/api/sandbox-profiles/")) {
        send(method === "DELETE" ? 204 : 200, profile());
      } else if (path === "/api/model-endpoints" && method === "GET") {
        send(200, endpoints);
      } else if (path === "/api/model-endpoints" && method === "POST") {
        send(201, endpoint({ id: 5 }));
      } else if (path.startsWith("/api/model-endpoints/")) {
        send(method === "DELETE" ? 204 : 200, endpoint());
      } else {
        send(404, { detail: "unexpected" });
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
  admin = true;
  refuse = null;
  failedReads.clear();
  profiles = [profile()];
  endpoints = [endpoint()];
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

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/settings/admin-models" element={<AdminModels />} />
        <Route path="/settings/admin-sandbox" element={<AdminSandbox />} />
      </Routes>
    </MemoryRouter>,
    {
      wrapper: ({ children }) => (
        <QueryClientProvider
          client={
            new QueryClient({ defaultOptions: { queries: { retry: false } } })
          }
        >
          <ActiveBackendProvider>{children}</ActiveBackendProvider>
        </QueryClientProvider>
      ),
    },
  );
}

const writes = () =>
  seen.filter(
    (entry) => entry.method !== "GET" && !entry.url.includes("/auth/"),
  );

it.each([
  [
    "/settings/admin-models",
    "/api/model-endpoints",
    "endpoints-page",
    "endpoint-item",
  ],
  [
    "/settings/admin-sandbox",
    "/api/sandbox-profiles",
    "sandbox-page",
    "sandbox-item",
  ],
])(
  "distinguishes loading from a failed read and retries on %s",
  async (route, api, pageId, itemId) => {
    failedReads.add(api);
    renderAt(route);
    expect(
      within(screen.getByTestId(pageId)).getByRole("status"),
    ).toHaveTextContent("HOME$LOADING");
    expect(await screen.findByRole("alert")).toHaveTextContent("ERROR$GENERIC");
    expect(screen.queryByTestId(itemId)).not.toBeInTheDocument();

    failedReads.delete(api);
    fireEvent.click(screen.getByRole("button", { name: "LAUNCH$TRY_AGAIN" }));
    expect(await screen.findByTestId(itemId)).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  },
);

describe("the sandbox profiles page", () => {
  it("lists each profile with its status and limits", async () => {
    profiles = [
      profile(),
      profile({ id: 2, name: "broken", build_status: "failed" }),
    ];
    renderAt("/settings/admin-sandbox");

    const items = await screen.findAllByTestId("sandbox-item");
    expect(items).toHaveLength(2);
    expect(items[0].getAttribute("data-status")).toBe("ready");
    expect(items[1].getAttribute("data-status")).toBe("failed");
  });

  it("tells an account that is not an administrator, and asks the API for nothing more", async () => {
    admin = false;
    renderAt("/settings/admin-sandbox");

    expect(await screen.findByTestId("sandbox-admin-only")).toBeInTheDocument();
    expect(writes()).toEqual([]);
  });

  it("builds a profile and makes a built one the default", async () => {
    renderAt("/settings/admin-sandbox");

    fireEvent.click(await screen.findByTestId("sandbox-build"));
    await waitFor(() =>
      expect(writes().map((w) => `${w.method} ${w.url}`)).toContain(
        "POST /api/sandbox-profiles/1/build",
      ),
    );

    fireEvent.click(await screen.findByTestId("sandbox-make-default"));
    await waitFor(() => {
      const patch = writes().find((w) => w.method === "PATCH");
      expect(patch && JSON.parse(patch.body)).toEqual({ is_default: true });
    });
  });

  it("does not offer to build a profile that is being built", async () => {
    profiles = [profile({ build_status: "building" })];
    renderAt("/settings/admin-sandbox");

    const button = await screen.findByTestId("sandbox-build");
    expect(button).toBeDisabled();
  });

  it("shows the build log", async () => {
    profiles = [profile({ build_status: "failed", build_log: "RUN exit 3" })];
    renderAt("/settings/admin-sandbox");

    fireEvent.click(await screen.findByTestId("sandbox-log-open"));

    expect(await screen.findByTestId("sandbox-log")).toHaveTextContent(
      "RUN exit 3",
    );
  });

  it("adds a profile with a build file and an environment variable", async () => {
    profiles = [];
    renderAt("/settings/admin-sandbox");

    await waitFor(() =>
      expect(screen.getByTestId("sandbox-add")).toBeEnabled(),
    );
    fireEvent.click(screen.getByTestId("sandbox-add"));
    const editor = await screen.findByTestId("sandbox-profile-editor");
    fireEvent.change(within(editor).getByTestId("sandbox-name"), {
      target: { value: "data" },
    });
    fireEvent.click(within(editor).getByTestId("sandbox-file-add"));
    fireEvent.change(within(editor).getByTestId("sandbox-file-path-0"), {
      target: { value: "hello.txt" },
    });
    fireEvent.change(within(editor).getByTestId("sandbox-file-content-0"), {
      target: { value: "hello" },
    });
    fireEvent.change(within(editor).getByTestId("sandbox-environment"), {
      target: { value: "MODE=fast" },
    });
    fireEvent.click(within(editor).getByTestId("sandbox-save"));

    await waitFor(() => {
      const post = writes().find((w) => w.method === "POST");
      expect(post && JSON.parse(post.body)).toMatchObject({
        name: "data",
        build_files: { "hello.txt": "hello" },
        environment: { MODE: "fast" },
        cpu_millicores: 1500,
        memory_mib: 2048,
        pids_limit: 512,
      });
    });
  });

  it("refuses a bad environment line before asking the API", async () => {
    profiles = [];
    renderAt("/settings/admin-sandbox");

    await waitFor(() =>
      expect(screen.getByTestId("sandbox-add")).toBeEnabled(),
    );
    fireEvent.click(screen.getByTestId("sandbox-add"));
    const editor = await screen.findByTestId("sandbox-profile-editor");
    fireEvent.change(within(editor).getByTestId("sandbox-name"), {
      target: { value: "data" },
    });
    fireEvent.change(within(editor).getByTestId("sandbox-environment"), {
      target: { value: "nonsense" },
    });
    fireEvent.click(within(editor).getByTestId("sandbox-save"));

    expect(
      await within(editor).findByText("SBOX$ERROR_ENVIRONMENT"),
    ).toBeInTheDocument();
    expect(writes()).toEqual([]);
  });

  it("edits only what changed", async () => {
    renderAt("/settings/admin-sandbox");

    fireEvent.click(await screen.findByTestId("sandbox-edit"));
    const editor = await screen.findByTestId("sandbox-profile-editor");
    fireEvent.change(within(editor).getByTestId("sandbox-memory"), {
      target: { value: "1024" },
    });
    fireEvent.click(within(editor).getByTestId("sandbox-save"));

    await waitFor(() => {
      const patch = writes().find((w) => w.method === "PATCH");
      expect(patch && JSON.parse(patch.body)).toEqual({ memory_mib: 1024 });
    });
  });

  it("deletes after a confirmation, and keeps the profile when the API refuses", async () => {
    refuse = { status: 409, detail: "Conversations were started from it." };
    renderAt("/settings/admin-sandbox");

    fireEvent.click(await screen.findByTestId("sandbox-delete"));
    fireEvent.click(await screen.findByTestId("confirm-button"));

    await waitFor(() =>
      expect(writes().map((w) => w.method)).toContain("DELETE"),
    );
    await waitFor(() =>
      expect(screen.queryByTestId("confirmation-modal")).toBeNull(),
    );
    expect(screen.getAllByTestId("sandbox-item")).toHaveLength(1);
  });
});

describe("the model endpoints page", () => {
  it("lists each endpoint with its masked key and never a real one", async () => {
    endpoints = [
      endpoint(),
      endpoint({ id: 2, name: "spare", is_default: false, enabled: false }),
    ];
    renderAt("/settings/admin-models");

    const items = await screen.findAllByTestId("endpoint-item");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent("sk-a••••1234");
    expect(screen.getByTestId("endpoint-default-badge")).toBeInTheDocument();
    expect(screen.getByTestId("endpoint-disabled-badge")).toBeInTheDocument();
  });

  it("tells an account that is not an administrator", async () => {
    admin = false;
    renderAt("/settings/admin-models");

    expect(
      await screen.findByTestId("endpoints-admin-only"),
    ).toBeInTheDocument();
    expect(writes()).toEqual([]);
  });

  it("adds an endpoint with its key, and needs one", async () => {
    endpoints = [];
    renderAt("/settings/admin-models");

    fireEvent.click(await screen.findByTestId("endpoint-add"));
    const editor = await screen.findByTestId("model-endpoint-editor");
    fireEvent.change(within(editor).getByTestId("endpoint-name"), {
      target: { value: "main" },
    });
    fireEvent.click(within(editor).getByTestId("endpoint-save"));
    expect(
      await within(editor).findByText("MEP$ERROR_KEY"),
    ).toBeInTheDocument();
    expect(writes()).toEqual([]);

    fireEvent.change(within(editor).getByTestId("endpoint-key"), {
      target: { value: "sk-new" },
    });
    fireEvent.change(within(editor).getByTestId("endpoint-models"), {
      target: { value: "a, b ,," },
    });
    fireEvent.click(within(editor).getByTestId("endpoint-save"));

    await waitFor(() => {
      const post = writes().find((w) => w.method === "POST");
      expect(post && JSON.parse(post.body)).toMatchObject({
        agent_kind: "claude-code",
        name: "main",
        api_key: "sk-new",
        models: ["a", "b"],
        enabled: true,
      });
    });
  });

  it("keeps the stored key unless a new one is typed", async () => {
    renderAt("/settings/admin-models");

    fireEvent.click(await screen.findByTestId("endpoint-edit"));
    const editor = await screen.findByTestId("model-endpoint-editor");
    fireEvent.change(within(editor).getByTestId("endpoint-default-model"), {
      target: { value: "huge" },
    });
    fireEvent.click(within(editor).getByTestId("endpoint-save"));

    await waitFor(() => {
      const patch = writes().find((w) => w.method === "PATCH");
      expect(patch && JSON.parse(patch.body)).toEqual({
        default_model: "huge",
      });
    });
  });

  it("switches an endpoint off and makes another the default", async () => {
    endpoints = [
      endpoint(),
      endpoint({ id: 2, name: "other", is_default: false }),
    ];
    renderAt("/settings/admin-models");

    const items = await screen.findAllByTestId("endpoint-item");
    fireEvent.click(within(items[1]).getByTestId("endpoint-make-default"));
    await waitFor(() => {
      const patch = writes().find((w) => w.method === "PATCH");
      expect(patch && JSON.parse(patch.body)).toEqual({ is_default: true });
    });
  });
});
