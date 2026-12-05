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
import { clearCsrfToken } from "@nexus/client";
import { ActiveBackendProvider } from "#/contexts/active-backend-context";
import AutomationsList from "#/routes/automations-list";
import {
  __resetActiveStoreForTests,
  setActiveSelection,
  setRegisteredBackends,
} from "#/api/backend-registry/active-store";

configure({ asyncUtilTimeout: 5000 });

/**
 * The page runs against a real HTTP server on this machine that stands in for the Nexus API's
 * schedule routes and records every request; the run against the real API is a separate step.
 */
interface Seen {
  method: string;
  url: string;
  body: string;
}

let server: http.Server;
let origin = "";
let seen: Seen[] = [];
let schedules: unknown[] = [];
let runs: unknown[] = [];

const run = (over: Record<string, unknown> = {}) => ({
  id: 7,
  job_id: 1,
  tick: "2026-12-03T01:00:00+00:00",
  status: "succeeded",
  conversation_id: "11111111-2222-3333-4444-555555555555",
  error: null,
  created_at: "2026-12-03T01:00:01Z",
  started_at: "2026-12-03T01:00:02Z",
  finished_at: "2026-12-03T01:05:00Z",
  ...over,
});

const schedule = (over: Record<string, unknown> = {}) => ({
  id: 1,
  name: "morning",
  cron: "0 9 * * *",
  timezone: "Asia/Shanghai",
  prompt: "Summarize the news",
  agent_kind: "claude-code",
  project_id: null,
  overlap_policy: "skip",
  enabled: true,
  next_run_at: "2026-12-04T01:00:00Z",
  last_triggered_at: null,
  disabled_reason: null,
  disabled_detail: null,
  disabled_at: null,
  created_at: "2026-12-01T00:00:00Z",
  last_run: null,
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
        res.writeHead(status, { "content-type": "application/json" });
        res.end(JSON.stringify(payload));
      };
      const url = req.url ?? "";
      if (url === "/api/v1/auth/check-auth") {
        send(200, { authenticated: true, user: { id: 1, username: "ada" } });
      } else if (url === "/api/v1/auth/csrf/refresh") {
        send(200, { csrf_token: "t" });
      } else if (url === "/api/schedules" && req.method === "GET") {
        send(200, schedules);
      } else if (url === "/api/schedules" && req.method === "POST") {
        send(201, schedule({ id: 2 }));
      } else if (url.endsWith("/executions")) {
        send(200, runs);
      } else if (url.endsWith("/run")) {
        send(202, run({ id: 8, status: "queued", conversation_id: null }));
      } else if (req.method === "DELETE") {
        send(204, {});
      } else {
        send(200, schedule());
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
  schedules = [schedule()];
  runs = [run()];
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
  return render(<AutomationsList />, {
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

const writes = () =>
  seen.filter(
    (entry) => entry.method !== "GET" && !entry.url.includes("/auth/"),
  );

describe("the scheduled tasks page against the API", () => {
  it("lists each task with its schedule, when it runs next and how its last run went", async () => {
    schedules = [
      schedule({ last_run: run() }),
      schedule({
        id: 2,
        name: "off",
        enabled: false,
        next_run_at: null,
        disabled_reason: "consecutive_failures",
      }),
    ];
    renderPage();

    expect(await screen.findAllByTestId("schedule-item")).toHaveLength(2);
    expect(screen.getByTestId("schedule-last-1").textContent).toContain(
      "SCHED$LAST_RUN",
    );
    expect(screen.getByTestId("schedule-next-2").textContent).toBe("SCHED$OFF");
  });

  it("says so when there are none", async () => {
    schedules = [];
    renderPage();

    expect(await screen.findByTestId("schedules-empty")).toBeInTheDocument();
  });

  it("creates a task from the form", async () => {
    renderPage();
    fireEvent.click(await screen.findByTestId("schedule-add"));
    await screen.findByTestId("schedule-editor");

    fireEvent.change(screen.getByTestId("schedule-name"), {
      target: { value: "report" },
    });
    fireEvent.change(screen.getByTestId("schedule-cron"), {
      target: { value: "30 8 * * 1-5" },
    });
    fireEvent.change(screen.getByTestId("schedule-timezone"), {
      target: { value: "Asia/Shanghai" },
    });
    fireEvent.change(screen.getByTestId("schedule-prompt"), {
      target: { value: "Weekly report" },
    });
    fireEvent.click(screen.getByTestId("schedule-save"));

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].method).toBe("POST");
    expect(JSON.parse(writes()[0].body)).toEqual({
      name: "report",
      cron: "30 8 * * 1-5",
      timezone: "Asia/Shanghai",
      prompt: "Weekly report",
      agent_kind: "claude-code",
      overlap_policy: "skip",
    });
  });

  it("does not send a form that is not valid", async () => {
    renderPage();
    fireEvent.click(await screen.findByTestId("schedule-add"));
    await screen.findByTestId("schedule-editor");
    fireEvent.change(screen.getByTestId("schedule-name"), {
      target: { value: "x" },
    });
    fireEvent.change(screen.getByTestId("schedule-cron"), {
      target: { value: "daily" },
    });
    fireEvent.click(screen.getByTestId("schedule-save"));

    await waitFor(() =>
      expect(screen.getByTestId("schedule-editor")).toBeInTheDocument(),
    );
    expect(writes()).toHaveLength(0);
  });

  it("shows the runs of a task with a link to each conversation", async () => {
    renderPage();
    fireEvent.click(await screen.findByTestId("schedule-item"));

    expect(await screen.findByTestId("schedule-run-7")).toBeInTheDocument();
    expect(screen.getByTestId("schedule-run-status-7").textContent).toBe(
      "SCHED$STATUS_SUCCEEDED",
    );
    expect(screen.getByTestId("schedule-run-open-7").getAttribute("href")).toBe(
      "/conversations/11111111-2222-3333-4444-555555555555",
    );
  });

  it("says why a task was switched off", async () => {
    schedules = [
      schedule({
        enabled: false,
        next_run_at: null,
        disabled_reason: "consecutive_failures",
      }),
    ];
    renderPage();
    fireEvent.click(await screen.findByTestId("schedule-item"));

    expect(
      await screen.findByTestId("schedule-disabled-reason"),
    ).toBeInTheDocument();
  });

  it("queues a run now", async () => {
    renderPage();
    fireEvent.click(await screen.findByTestId("schedule-item"));
    fireEvent.click(await screen.findByTestId("schedule-run-now"));

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].method).toBe("POST");
    expect(writes()[0].url).toBe("/api/schedules/1/run");
  });

  it("switches a task off with the toggle without opening it", async () => {
    renderPage();
    const toggle = await screen.findByTestId("schedule-toggle-1");

    fireEvent.click(toggle.querySelector("button") ?? toggle);

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].method).toBe("PATCH");
    expect(writes()[0].url).toBe("/api/schedules/1");
    expect(JSON.parse(writes()[0].body)).toEqual({ enabled: false });
    expect(screen.queryByTestId("schedule-detail")).not.toBeInTheDocument();
  });

  it("sends only what was changed when a task is edited", async () => {
    renderPage();
    fireEvent.click(await screen.findByTestId("schedule-item"));
    fireEvent.click(await screen.findByTestId("schedule-edit"));
    await screen.findByTestId("schedule-editor");

    fireEvent.change(screen.getByTestId("schedule-cron"), {
      target: { value: "0 10 * * *" },
    });
    fireEvent.click(screen.getByTestId("schedule-save"));

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].method).toBe("PATCH");
    expect(JSON.parse(writes()[0].body)).toEqual({ cron: "0 10 * * *" });
  });

  it("deletes a task after confirmation", async () => {
    renderPage();
    fireEvent.click(await screen.findByTestId("schedule-item"));
    fireEvent.click(await screen.findByTestId("schedule-delete"));
    fireEvent.click(await screen.findByTestId("confirm-button"));

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].method).toBe("DELETE");
    expect(writes()[0].url).toBe("/api/schedules/1");
  });
});
