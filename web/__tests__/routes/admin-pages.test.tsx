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
import Executors from "#/routes/executors";
import { SandboxProfilesPanel } from "#/components/features/sandbox-profiles/sandbox-profiles-panel";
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

const endpoint = () => ({
  id: 1,
  name: "main",
  base_url: "https://models.example.com",
  protocol: "anthropic-messages",
  has_api_key: true,
  scope: "global",
  revision: 1,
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
      } else if (path === "/api/model-providers") {
        send(200, endpoints);
      } else if (path === "/api/executors") {
        send(
          200,
          ["claude-code", "codex"].map((id) => ({
            id,
            name: id,
            installed: true,
            protocols: ["anthropic-messages"],
            cli_version: "1.0",
            adapter_version: "2.0",
            image_digest: "sha256:abc",
          })),
        );
      } else if (path === "/api/execution-policy") {
        send(200, { executor_id: "codex", active_route_id: 2, revision: 2 });
      } else if (path === "/api/model-routes/effective") {
        send(200, { source: "global", model: "big" });
      } else if (path === "/api/model-routes") {
        send(200, {
          policy_revision: 2,
          protocols: ["anthropic-messages"],
          items: [
            {
              id: 2,
              model: "big",
              provider_id: 1,
              active: true,
              verified: true,
              revision: 1,
            },
          ],
        });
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
        <Route path="/manage/models" element={<AdminModels />} />
        <Route path="/manage/executors" element={<Executors />} />
        <Route path="/manage/sandbox" element={<SandboxProfilesPanel />} />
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
  ["/manage/sandbox", "/api/sandbox-profiles", "sandbox-page", "sandbox-item"],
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
    renderAt("/manage/sandbox");

    const items = await screen.findAllByTestId("sandbox-item");
    expect(items).toHaveLength(2);
    expect(items[0].getAttribute("data-status")).toBe("ready");
    expect(items[1].getAttribute("data-status")).toBe("failed");
  });

  it("tells an account that is not an administrator, and asks the API for nothing more", async () => {
    admin = false;
    renderAt("/manage/sandbox");

    expect(await screen.findByTestId("sandbox-admin-only")).toBeInTheDocument();
    expect(writes()).toEqual([]);
  });

  it("builds a profile and makes a built one the default", async () => {
    renderAt("/manage/sandbox");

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
    renderAt("/manage/sandbox");

    const button = await screen.findByTestId("sandbox-build");
    expect(button).toBeDisabled();
  });

  it("shows the build log", async () => {
    profiles = [profile({ build_status: "failed", build_log: "RUN exit 3" })];
    renderAt("/manage/sandbox");

    fireEvent.click(await screen.findByTestId("sandbox-log-open"));

    expect(await screen.findByTestId("sandbox-log")).toHaveTextContent(
      "RUN exit 3",
    );
  });

  it("adds a profile with a build file and an environment variable", async () => {
    profiles = [];
    renderAt("/manage/sandbox");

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
    renderAt("/manage/sandbox");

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
    renderAt("/manage/sandbox");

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
    renderAt("/manage/sandbox");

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

describe("shared models", () => {
  it("offers allowed provider presets and fills a draft without saving its configuration", async () => {
    endpoints = [];
    renderAt("/manage/models");
    fireEvent.click(await screen.findByRole("button", { name: "Anthropic" }));
    expect(screen.queryByRole("button", { name: "OpenAI" })).toBeNull();
    expect(screen.getByLabelText("MODEL$PROVIDER_NAME")).toHaveValue(
      "Anthropic",
    );
    expect(screen.getByLabelText("MODEL$ENDPOINT")).toHaveValue(
      "https://api.anthropic.com",
    );
    expect(screen.getByLabelText("MODEL$KEY")).toHaveValue("");
    expect(writes()).toEqual([]);
  });
  it("shows the active provider first and switches detail without changing the route", async () => {
    endpoints = [{ ...endpoint(), id: 3, name: "second" }, endpoint()];
    renderAt("/manage/models");
    const group = await screen.findByRole("group", { name: "MODEL$PROVIDERS" });
    expect(within(group).getByRole("button", { name: "main" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    fireEvent.click(within(group).getByRole("button", { name: "second" }));
    expect(screen.getByRole("heading", { name: "second" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "main" })).toBeNull();
    expect(writes()).toEqual([]);
  });
  it("opens the active executor and lets an administrator inspect another without activating it", async () => {
    renderAt("/manage/executors");
    const current = within(await screen.findByTestId("executor-codex"));
    const other = within(screen.getByTestId("executor-claude-code"));
    expect(current.getByRole("combobox")).toBeVisible();
    expect(other.queryByRole("combobox")).toBeNull();
    fireEvent.click(other.getByRole("button", { expanded: false }));
    expect(other.getByRole("combobox")).toBeVisible();
    expect(current.queryByRole("combobox")).toBeNull();
    expect(writes()).toEqual([]);
  });
  it("reads only global provider configuration in management", async () => {
    renderAt("/manage/models");
    expect(await screen.findByText("main")).toBeInTheDocument();
    expect(
      seen.some((entry) => entry.url === "/api/model-providers?scope=global"),
    ).toBe(true);
    expect(seen.some((entry) => entry.url.includes("scope=personal"))).toBe(
      false,
    );
  });
  it("does not query shared resources for members", async () => {
    admin = false;
    renderAt("/manage/models");
    await waitFor(() =>
      expect(seen.some((entry) => entry.url.includes("check-auth"))).toBe(true),
    );
    expect(
      screen.queryByTestId("global-model-settings"),
    ).not.toBeInTheDocument();
    expect(seen.some((entry) => entry.url.includes("model-providers"))).toBe(
      false,
    );
  });
});
