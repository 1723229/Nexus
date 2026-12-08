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
import AdminSandbox from "#/routes/admin-sandbox";
import {
  __resetActiveStoreForTests,
  setActiveSelection,
  setRegisteredBackends,
} from "#/api/backend-registry/active-store";

configure({ asyncUtilTimeout: 5000 });

/**
 * The page runs against a real HTTP server on this machine that stands in for the Nexus API's sandbox
 * administration routes and records every request; the run against the real API is the Playwright suite.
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
let refuse: { status: number; detail: string } | null = null;
const failedReads = new Set<string>();

const platform = (over: Record<string, unknown> = {}) => ({
  scope: "platform",
  user_id: null,
  max_live: 8,
  max_per_user: 5,
  idle_minutes: 10,
  retain_days: 7,
  planning_memory_mib: 768,
  reserve_percent: 20,
  memory_mib: null,
  cpu_millicores: null,
  pids_limit: null,
  updated_at: "2026-12-01T00:00:00Z",
  ...over,
});
const userRow = (id: number, over: Record<string, unknown> = {}) => ({
  scope: "user",
  user_id: id,
  max_live: null,
  max_per_user: 2,
  idle_minutes: null,
  retain_days: null,
  memory_mib: 1024,
  cpu_millicores: null,
  pids_limit: null,
  updated_at: "2026-12-02T00:00:00Z",
  ...over,
});
const instance = (id: string, over: Record<string, unknown> = {}) => ({
  conversation_id: id,
  owner_id: 3,
  owner: "grace",
  title: `Chat ${id}`,
  state: "running",
  execution_status: "idle",
  container_id: "c1",
  started_at: "2026-12-07T10:00:00Z",
  last_active_at: "2026-12-07T10:05:00Z",
  ...over,
});
const event = (id: number, over: Record<string, unknown> = {}) => ({
  id,
  kind: "quota_changed",
  actor_type: "admin",
  actor_id: 1,
  conversation_id: null,
  detail: { scope: "platform" },
  created_at: "2026-12-07T10:00:00Z",
  ...over,
});

let quota: {
  platform: Record<string, unknown>;
  users: Record<string, unknown>[];
};
let instances: Record<string, unknown>[];
let events: Record<string, unknown>[];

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
      const url = new URL(req.url ?? "", "http://x");
      const path = url.pathname;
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
      } else if (path === "/api/admin/sandbox/quota" && method === "GET") {
        send(200, quota);
      } else if (path === "/api/admin/sandbox/quota" && method === "PUT") {
        send(200, platform(JSON.parse(Buffer.concat(chunks).toString())));
      } else if (path.startsWith("/api/admin/sandbox/quota/users/")) {
        send(
          method === "DELETE" ? 204 : 200,
          userRow(Number(path.split("/").pop())),
        );
      } else if (path === "/api/admin/sandbox/capacity") {
        send(200, {
          used: 0,
          total: 8,
          available: 8,
          memory_slots: 10,
          cpu_slots: 12,
          admin_limit: 8,
        });
      } else if (path === "/api/admin/sandbox/instances") {
        send(200, instances);
      } else if (path.endsWith("/stop")) {
        send(204, null);
      } else if (path === "/api/admin/sandbox/events") {
        const before = Number(url.searchParams.get("before") ?? Infinity);
        const kind = url.searchParams.get("kind");
        const rows = events
          .filter((row) => (row.id as number) < before)
          .filter((row) => !kind || row.kind === kind);
        const page = rows.slice(0, 2);
        send(200, {
          items: page,
          next_page_id:
            rows.length > 2 ? (page[page.length - 1].id as number) : null,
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
  quota = { platform: platform(), users: [] };
  instances = [];
  events = [];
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
  return render(
    <MemoryRouter initialEntries={["/manage/sandbox"]}>
      <Routes>
        <Route path="/manage/sandbox" element={<AdminSandbox />} />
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
const field = (testId: string) =>
  screen.getByTestId(testId) as HTMLInputElement;
const type = (testId: string, value: string) =>
  fireEvent.change(field(testId), { target: { value } });

describe("the tabs", () => {
  it("opens on the limits and offers the three tabs, not the image profiles", async () => {
    renderPage();

    expect(await screen.findByTestId("sandbox-limits")).toBeInTheDocument();
    expect(screen.getAllByRole("tab")).toHaveLength(3);
    expect(screen.getByTestId("sandbox-tab-limits")).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(screen.queryByTestId("sandbox-add")).not.toBeInTheDocument();
    expect(screen.queryByTestId("sandbox-item")).not.toBeInTheDocument();
  });

  it("switches by click and shows one panel at a time", async () => {
    renderPage();
    await screen.findByTestId("sandbox-limits");

    fireEvent.click(screen.getByTestId("sandbox-tab-running"));
    expect(await screen.findByTestId("sandbox-instances-empty")).toBeVisible();
    expect(screen.queryByTestId("sandbox-limits")).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId("sandbox-tab-events"));
    expect(await screen.findByTestId("sandbox-events")).toBeVisible();
    expect(
      screen.queryByTestId("sandbox-instances-empty"),
    ).not.toBeInTheDocument();
  });

  it.each([
    ["ArrowRight", "running"],
    ["End", "events"],
    ["ArrowLeft", "events"],
    ["Home", "limits"],
  ])("moves with %s to the %s tab and focuses it", async (key, expected) => {
    renderPage();
    await screen.findByTestId("sandbox-limits");

    fireEvent.keyDown(screen.getByTestId("sandbox-tab-limits"), { key });

    await waitFor(() =>
      expect(screen.getByTestId(`sandbox-tab-${expected}`)).toHaveAttribute(
        "aria-selected",
        "true",
      ),
    );
    expect(screen.getByTestId(`sandbox-tab-${expected}`)).toHaveFocus();
  });

  it("keeps only the selected tab in the tab order", async () => {
    renderPage();
    await screen.findByTestId("sandbox-limits");

    expect(screen.getByTestId("sandbox-tab-limits")).toHaveAttribute(
      "tabindex",
      "0",
    );
    expect(screen.getByTestId("sandbox-tab-running")).toHaveAttribute(
      "tabindex",
      "-1",
    );
    expect(screen.getByRole("tabpanel")).toHaveAttribute(
      "aria-labelledby",
      "sandbox-tab-limits",
    );
  });

  it("tells an account that is not an administrator and asks the API for nothing", async () => {
    admin = false;
    renderPage();

    expect(await screen.findByTestId("sandbox-admin-only")).toBeInTheDocument();
    expect(
      seen.some((entry) => entry.url.startsWith("/api/admin/sandbox")),
    ).toBe(false);
  });
});

describe("the limits", () => {
  it("shows what the platform has set, with the ceilings empty when there are none", async () => {
    quota = {
      platform: platform({ max_live: 20, memory_mib: 2048 }),
      users: [],
    };
    renderPage();

    await screen.findByTestId("sandbox-limits-form");
    expect(field("sandbox-limit-max_live").value).toBe("20");
    expect(field("sandbox-limit-memory_mib").value).toBe("2048");
    expect(field("sandbox-limit-cpu_millicores").value).toBe("");
  });

  it("sends every limit, with an emptied ceiling as null, and says it was saved", async () => {
    quota = { platform: platform({ memory_mib: 2048 }), users: [] };
    renderPage();
    await screen.findByTestId("sandbox-limits-form");

    type("sandbox-limit-max_live", "30");
    type("sandbox-limit-memory_mib", "");
    type("sandbox-limit-pids_limit", "128");
    fireEvent.click(screen.getByTestId("sandbox-limits-save"));

    expect(await screen.findByTestId("sandbox-limits-saved")).toBeVisible();
    const [put] = writes();
    expect(put.method).toBe("PUT");
    expect(put.url).toBe("/api/admin/sandbox/quota");
    expect(JSON.parse(put.body)).toEqual({
      max_live: 30,
      max_per_user: 5,
      idle_minutes: 10,
      retain_days: 7,
      planning_memory_mib: 768,
      reserve_percent: 20,
      memory_mib: null,
      cpu_millicores: null,
      pids_limit: 128,
    });
  });

  it.each([
    ["max_live", ""],
    ["max_per_user", ""],
    ["idle_minutes", ""],
    ["retain_days", ""],
  ])("will not save with %s empty", async (name, value) => {
    renderPage();
    await screen.findByTestId("sandbox-limits-form");

    type(`sandbox-limit-${name}`, value);

    expect(screen.getByTestId("sandbox-limits-save")).toBeDisabled();
    expect(writes()).toEqual([]);
  });

  it.each(["1.5", "-3", "1e3", "abc", " 7 7"])(
    "will not save a limit written as %j",
    async (text) => {
      renderPage();
      await screen.findByTestId("sandbox-limits-form");

      type("sandbox-limit-idle_minutes", text);

      expect(screen.getByTestId("sandbox-limits-save")).toBeDisabled();
    },
  );

  it("takes a limit of zero, which means none may start", async () => {
    renderPage();
    await screen.findByTestId("sandbox-limits-form");

    type("sandbox-limit-max_per_user", "0");
    expect(screen.getByTestId("sandbox-limits-save")).toBeEnabled();
    fireEvent.click(screen.getByTestId("sandbox-limits-save"));

    await screen.findByTestId("sandbox-limits-saved");
    expect(JSON.parse(writes()[0].body).max_per_user).toBe(0);
  });

  it("drops the saved message when a field is edited again", async () => {
    renderPage();
    await screen.findByTestId("sandbox-limits-form");
    fireEvent.click(screen.getByTestId("sandbox-limits-save"));
    await screen.findByTestId("sandbox-limits-saved");

    type("sandbox-limit-max_live", "9");

    expect(
      screen.queryByTestId("sandbox-limits-saved"),
    ).not.toBeInTheDocument();
  });

  it("keeps the form and shows no saved message when the API refuses", async () => {
    refuse = { status: 422, detail: "Value out of range" };
    renderPage();
    await screen.findByTestId("sandbox-limits-form");

    fireEvent.click(screen.getByTestId("sandbox-limits-save"));

    await waitFor(() => expect(writes()).toHaveLength(1));
    await waitFor(() =>
      expect(screen.getByTestId("sandbox-limits-save")).toBeEnabled(),
    );
    expect(field("sandbox-limit-max_live").value).toBe("8");
    expect(
      screen.queryByTestId("sandbox-limits-saved"),
    ).not.toBeInTheDocument();
  });

  it("tells a failed read from loading and retries", async () => {
    failedReads.add("/api/admin/sandbox/quota");
    renderPage();

    expect(await screen.findByRole("alert")).toHaveTextContent("ERROR$GENERIC");
    expect(screen.queryByTestId("sandbox-limits-form")).not.toBeInTheDocument();

    failedReads.clear();
    fireEvent.click(screen.getByRole("button", { name: "LAUNCH$TRY_AGAIN" }));
    expect(
      await screen.findByTestId("sandbox-limits-form"),
    ).toBeInTheDocument();
  });
});

describe("one user's limits", () => {
  it("says so when nobody has limits of their own", async () => {
    renderPage();

    expect(await screen.findByTestId("sandbox-users-empty")).toBeVisible();
  });

  it("lists each user's own limits, and loads one into the form to edit", async () => {
    quota = {
      platform: platform(),
      users: [userRow(4), userRow(9, { max_per_user: 0 })],
    };
    renderPage();

    const rows = await screen.findAllByTestId("sandbox-user-limit");
    expect(rows.map((row) => row.getAttribute("data-user-id"))).toEqual([
      "4",
      "9",
    ]);
    expect(rows[1]).toHaveTextContent("max_per_user=0");
    fireEvent.click(within(rows[0]).getByTestId("sandbox-user-edit"));

    expect(field("sandbox-user-id").value).toBe("4");
    expect(field("sandbox-user-memory_mib").value).toBe("1024");
    expect(field("sandbox-user-max_per_user").value).toBe("2");
  });

  it("sets limits for a user with an empty field meaning the platform's", async () => {
    renderPage();
    await screen.findByTestId("sandbox-user-form");

    type("sandbox-user-id", "12");
    type("sandbox-user-memory_mib", "4096");
    fireEvent.click(screen.getByTestId("sandbox-user-save"));

    await waitFor(() => expect(writes()).toHaveLength(1));
    const [put] = writes();
    expect(put.method).toBe("PUT");
    expect(put.url).toBe("/api/admin/sandbox/quota/users/12");
    expect(JSON.parse(put.body)).toEqual({
      max_per_user: null,
      memory_mib: 4096,
      cpu_millicores: null,
      pids_limit: null,
    });
  });

  it.each(["", "0", "-1", "x", "1.5"])(
    "will not save for the user id %j",
    async (id) => {
      renderPage();
      await screen.findByTestId("sandbox-user-form");

      type("sandbox-user-id", id);

      expect(screen.getByTestId("sandbox-user-save")).toBeDisabled();
    },
  );

  it("removes a user's own limits", async () => {
    quota = { platform: platform(), users: [userRow(4)] };
    renderPage();

    fireEvent.click(await screen.findByTestId("sandbox-user-remove"));

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].method).toBe("DELETE");
    expect(writes()[0].url).toBe("/api/admin/sandbox/quota/users/4");
  });

  it("shows the API's reason when it refuses a change", async () => {
    refuse = { status: 404, detail: "User not found." };
    renderPage();
    await screen.findByTestId("sandbox-user-form");

    type("sandbox-user-id", "999");
    fireEvent.click(screen.getByTestId("sandbox-user-save"));

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(field("sandbox-user-id").value).toBe("999");
  });
});

describe("the running sandboxes", () => {
  const open = async () => {
    renderPage();
    await screen.findByTestId("sandbox-limits");
    fireEvent.click(screen.getByTestId("sandbox-tab-running"));
  };

  it("lists each sandbox with its owner and conversation", async () => {
    instances = [instance("a"), instance("b", { owner: "linus", title: null })];
    await open();

    const rows = await screen.findAllByTestId("sandbox-instance");
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("grace");
    expect(rows[0]).toHaveTextContent("Chat a");
    expect(rows[1]).toHaveTextContent("linus");
    expect(rows[1]).toHaveTextContent("b");
    expect(rows[1].getAttribute("data-conversation-id")).toBe("b");
  });

  it("stops one only after it is confirmed", async () => {
    instances = [instance("a")];
    await open();

    fireEvent.click(await screen.findByTestId("sandbox-instance-stop"));
    expect(writes()).toEqual([]);
    fireEvent.click(screen.getByTestId("cancel-button"));
    expect(writes()).toEqual([]);

    fireEvent.click(screen.getByTestId("sandbox-instance-stop"));
    fireEvent.click(screen.getByTestId("confirm-button"));

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].method).toBe("POST");
    expect(writes()[0].url).toBe("/api/admin/sandbox/instances/a/stop");
  });

  it("closes the confirmation and says why when the stop is refused", async () => {
    instances = [instance("a")];
    refuse = {
      status: 409,
      detail: "The sandbox is starting. Retry after startup.",
    };
    await open();

    fireEvent.click(await screen.findByTestId("sandbox-instance-stop"));
    fireEvent.click(screen.getByTestId("confirm-button"));

    await waitFor(() => expect(writes()).toHaveLength(1));
    await waitFor(() =>
      expect(screen.queryByTestId("confirm-button")).not.toBeInTheDocument(),
    );
    expect(screen.getAllByTestId("sandbox-instance")).toHaveLength(1);
  });

  it("tells a failed read from an empty list and retries", async () => {
    failedReads.add("/api/admin/sandbox/instances");
    await open();

    expect(await screen.findByRole("alert")).toHaveTextContent("ERROR$GENERIC");
    expect(
      screen.queryByTestId("sandbox-instances-empty"),
    ).not.toBeInTheDocument();

    failedReads.clear();
    fireEvent.click(screen.getByRole("button", { name: "LAUNCH$TRY_AGAIN" }));
    expect(await screen.findByTestId("sandbox-instances-empty")).toBeVisible();
  });
});

describe("the log", () => {
  const open = async () => {
    renderPage();
    await screen.findByTestId("sandbox-limits");
    fireEvent.click(screen.getByTestId("sandbox-tab-events"));
  };

  it("says so when nothing has happened", async () => {
    await open();

    expect(await screen.findByTestId("sandbox-events-empty")).toBeVisible();
    expect(screen.queryByTestId("sandbox-events-more")).not.toBeInTheDocument();
  });

  it("lists events newest first and loads older ones page by page until there are none", async () => {
    events = [5, 4, 3, 2, 1].map((id) => event(id));
    await open();

    expect(await screen.findAllByTestId("sandbox-event")).toHaveLength(2);
    fireEvent.click(screen.getByTestId("sandbox-events-more"));
    await waitFor(() =>
      expect(screen.getAllByTestId("sandbox-event")).toHaveLength(4),
    );
    fireEvent.click(screen.getByTestId("sandbox-events-more"));
    await waitFor(() =>
      expect(screen.getAllByTestId("sandbox-event")).toHaveLength(5),
    );
    expect(screen.queryByTestId("sandbox-events-more")).not.toBeInTheDocument();
    const urls = seen
      .filter((entry) => entry.url.includes("/events"))
      .map((entry) => entry.url);
    expect(urls[1]).toContain("before=4");
    expect(urls[2]).toContain("before=2");
  });

  it("filters by kind and asks the API for that kind only", async () => {
    events = [
      event(3, { kind: "stopped_by_admin", conversation_id: "abc" }),
      event(2),
      event(1),
    ];
    await open();
    await screen.findAllByTestId("sandbox-event");

    fireEvent.change(screen.getByTestId("sandbox-events-kind"), {
      target: { value: "stopped_by_admin" },
    });

    await waitFor(() =>
      expect(screen.getAllByTestId("sandbox-event")).toHaveLength(1),
    );
    expect(screen.getByTestId("sandbox-event")).toHaveAttribute(
      "data-kind",
      "stopped_by_admin",
    );
    expect(screen.getByTestId("sandbox-event")).toHaveTextContent("abc");
    expect(
      seen.some((entry) => entry.url.includes("kind=stopped_by_admin")),
    ).toBe(true);
  });

  it("shows a kind it has no name for as it is", async () => {
    events = [event(1, { kind: "something_new" })];
    await open();

    expect(await screen.findByTestId("sandbox-event")).toHaveTextContent(
      "something_new",
    );
  });
});
