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
import ProjectsPage from "#/routes/projects";
import ProjectPage from "#/routes/project";
import {
  __resetActiveStoreForTests,
  setActiveSelection,
  setRegisteredBackends,
} from "#/api/backend-registry/active-store";

configure({ asyncUtilTimeout: 5000 });

/**
 * The pages run against a real HTTP server on this machine that stands in for the Nexus API's
 * project routes and records every request; the run against the real API is a separate step.
 */
interface Seen {
  method: string;
  url: string;
  body: string;
}

let server: http.Server;
let origin = "";
let seen: Seen[] = [];
let projects: Record<string, unknown>[] = [];
let members: Record<string, unknown>[] = [];
let requests: Record<string, unknown>[] = [];
let memory: Record<string, unknown>[] = [];

const project = (over: Record<string, unknown> = {}) => ({
  id: 1,
  name: "Apollo",
  description: "Moon shot",
  visibility: "private",
  created_by: 1,
  created_at: "2026-12-01T00:00:00Z",
  updated_at: null,
  my_role: "maintainer",
  ...over,
});

const member = (over: Record<string, unknown> = {}) => ({
  project_id: 1,
  user_id: 2,
  role: "member",
  username: "grace",
  name: "Grace",
  created_at: "2026-12-01T00:00:00Z",
  ...over,
});

const joinRequest = (over: Record<string, unknown> = {}) => ({
  id: 9,
  project_id: 1,
  user_id: 3,
  message: "Let me in",
  status: "pending",
  username: "linus",
  name: "Linus",
  created_at: "2026-12-02T00:00:00Z",
  ...over,
});

let askStatus = 201;
let memoryReadFails = false;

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
      const [path] = (req.url ?? "").split("?");
      const method = req.method ?? "";
      const part = path
        .replace("/api/v1/projects", "")
        .split("/")
        .filter(Boolean);
      if (path === "/api/v1/auth/check-auth") {
        send(200, { authenticated: true, user: { id: 1, username: "ada" } });
      } else if (path === "/api/v1/auth/csrf/refresh") {
        send(200, { csrf_token: "t" });
      } else if (path === "/api/v1/projects" && method === "GET") {
        send(200, { data: projects, has_more: false });
      } else if (path === "/api/v1/projects" && method === "POST") {
        send(201, project({ id: 5, name: "new" }));
      } else if (part[1] === "members" && method === "GET") {
        send(200, members);
      } else if (part[1] === "members" && method === "POST") {
        send(201, member({ user_id: 8, username: "alan" }));
      } else if (part[1] === "members" && method === "PATCH") {
        send(200, member());
      } else if (part[1] === "members" && method === "DELETE") {
        send(204, {});
      } else if (part[1] === "join-requests" && method === "GET") {
        send(200, requests);
      } else if (part[1] === "join-requests" && method === "POST") {
        if (part[3] === "decision")
          send(200, joinRequest({ status: "approved" }));
        else
          send(askStatus, askStatus === 201 ? joinRequest() : { detail: "x" });
      } else if (part[1] === "memory" && part.length === 2) {
        send(200, memory);
      } else if (part[1] === "memory") {
        if (memoryReadFails)
          send(503, { detail: "Memory is temporarily unavailable" });
        else send(200, { ...memory[0], content: "# Notes\nlaunch is Tuesday" });
      } else if (part.length === 1 && method === "GET") {
        const found = projects.find((p) => String(p.id) === part[0]);
        if (found) send(200, found);
        else send(404, { detail: "missing" });
      } else if (part.length === 1 && method === "DELETE") {
        send(204, {});
      } else if (part.length === 1 && method === "PATCH") {
        send(200, project({ name: "renamed" }));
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
  askStatus = 201;
  memoryReadFails = false;
  projects = [project()];
  members = [
    member({ user_id: 1, role: "maintainer", username: "ada", name: "Ada" }),
    member(),
  ];
  requests = [joinRequest()];
  memory = [
    {
      name: "MEMORY.md",
      size: 20,
      updated_at: "2026-12-02T00:00:00Z",
      revision: "r1",
    },
  ];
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
        <Route path="/projects" element={<ProjectsPage />} />
        <Route path="/projects/:projectId" element={<ProjectPage />} />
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

describe("the projects list against the API", () => {
  it("shows each project with its visibility and the caller's role", async () => {
    projects = [
      project(),
      project({ id: 2, name: "Gemini", visibility: "listed", my_role: null }),
    ];
    renderAt("/projects");

    expect(await screen.findAllByTestId("project-row")).toHaveLength(2);
    expect(screen.getByTestId("project-role-1").textContent).toBe(
      "PROJ$ROLE_MAINTAINER",
    );
    expect(screen.getByTestId("project-role-2").textContent).toBe(
      "PROJ$NOT_A_MEMBER",
    );
    expect(screen.getByTestId("project-visibility-2").textContent).toBe(
      "PROJ$BADGE_LISTED",
    );
    expect(screen.queryByTestId("project-ask-1")).toBeNull();
    expect(screen.getByTestId("project-ask-2")).toBeInTheDocument();
  });

  it("says so when there are none", async () => {
    projects = [];
    renderAt("/projects");

    expect(await screen.findByTestId("projects-empty")).toBeInTheDocument();
  });

  it("opens a project the caller is in", async () => {
    renderAt("/projects");

    fireEvent.click(await screen.findByTestId("project-row"));

    expect(await screen.findByTestId("project-page")).toBeInTheDocument();
    expect(seen.some((entry) => entry.url === "/api/v1/projects/1")).toBe(true);
  });

  it("creates a project and goes to it", async () => {
    renderAt("/projects");
    fireEvent.click(await screen.findByTestId("project-new"));
    await screen.findByTestId("project-form");

    fireEvent.change(screen.getByTestId("project-name"), {
      target: { value: "new" },
    });
    fireEvent.click(screen.getByTestId("project-save"));

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].method).toBe("POST");
    expect(writes()[0].url).toBe("/api/v1/projects");
    expect(JSON.parse(writes()[0].body)).toEqual({
      name: "new",
      visibility: "private",
    });
    await waitFor(() =>
      expect(seen.some((entry) => entry.url === "/api/v1/projects/5")).toBe(
        true,
      ),
    );
  });

  it("will not save a project without a name", async () => {
    renderAt("/projects");
    fireEvent.click(await screen.findByTestId("project-new"));
    await screen.findByTestId("project-form");

    fireEvent.click(screen.getByTestId("project-save"));

    expect(writes()).toHaveLength(0);
  });

  it("asks to join a listed project with a reason", async () => {
    projects = [project({ id: 2, visibility: "listed", my_role: null })];
    renderAt("/projects");

    fireEvent.click(await screen.findByTestId("project-ask-2"));
    await screen.findByTestId("ask-to-join");
    fireEvent.change(screen.getByTestId("ask-message"), {
      target: { value: "I can help" },
    });
    fireEvent.click(screen.getByTestId("ask-send"));

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].url).toBe("/api/v1/projects/2/join-requests");
    expect(JSON.parse(writes()[0].body)).toEqual({ message: "I can help" });
    await waitFor(() => expect(screen.queryByTestId("ask-to-join")).toBeNull());
  });

  it("closes the dialog when a request is already waiting", async () => {
    askStatus = 409;
    projects = [project({ id: 2, visibility: "listed", my_role: null })];
    renderAt("/projects");

    fireEvent.click(await screen.findByTestId("project-ask-2"));
    await screen.findByTestId("ask-to-join");
    fireEvent.click(screen.getByTestId("ask-send"));

    await waitFor(() => expect(screen.queryByTestId("ask-to-join")).toBeNull());
  });
});

describe("a project's page against the API", () => {
  it("keeps the project usable when a memory file fails to load and can be retried", async () => {
    memoryReadFails = true;
    renderAt("/projects/1");
    fireEvent.click(await screen.findByTestId("memory-file-MEMORY.md"));
    const memorySection = within(screen.getByTestId("memory-section"));
    await memorySection.findByRole("alert");
    expect(screen.getByTestId("project-title")).toHaveTextContent("Apollo");
    expect(screen.queryByTestId("memory-content")).not.toBeInTheDocument();

    memoryReadFails = false;
    fireEvent.click(
      memorySection.getByRole("button", { name: "LAUNCH$TRY_AGAIN" }),
    );
    expect(await screen.findByTestId("memory-content")).toHaveTextContent(
      "launch is Tuesday",
    );
  });
  it("lets a maintainer see the people, the requests and the notes", async () => {
    renderAt("/projects/1");

    expect(await screen.findByTestId("project-title")).toHaveTextContent(
      "Apollo",
    );
    expect(screen.getByTestId("project-my-role").textContent).toBe(
      "PROJ$ROLE_MAINTAINER",
    );
    expect(await screen.findByTestId("member-2")).toHaveTextContent("Grace");
    expect(await screen.findByTestId("request-9")).toHaveTextContent("Linus");
    expect(await screen.findByTestId("memory-file-MEMORY.md")).toBeTruthy();
  });

  it("changes a member's role", async () => {
    renderAt("/projects/1");

    fireEvent.change(await screen.findByTestId("member-role-2"), {
      target: { value: "viewer" },
    });

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].method).toBe("PATCH");
    expect(writes()[0].url).toBe("/api/v1/projects/1/members/2");
    expect(JSON.parse(writes()[0].body)).toEqual({ role: "viewer" });
  });

  it("adds somebody by their username", async () => {
    renderAt("/projects/1");

    fireEvent.change(await screen.findByTestId("member-username"), {
      target: { value: "alan" },
    });
    fireEvent.click(screen.getByTestId("member-add"));

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].method).toBe("POST");
    expect(writes()[0].url).toBe("/api/v1/projects/1/members");
    expect(JSON.parse(writes()[0].body)).toEqual({
      username: "alan",
      role: "member",
    });
  });

  it("removes a member only after confirmation", async () => {
    renderAt("/projects/1");

    fireEvent.click(await screen.findByTestId("member-remove-2"));
    expect(writes()).toHaveLength(0);
    fireEvent.click(await screen.findByTestId("confirm-button"));

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].method).toBe("DELETE");
    expect(writes()[0].url).toBe("/api/v1/projects/1/members/2");
  });

  it("approves a request to join", async () => {
    renderAt("/projects/1");

    fireEvent.click(await screen.findByTestId("request-approved-9"));

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].url).toBe("/api/v1/projects/1/join-requests/9/decision");
    expect(JSON.parse(writes()[0].body)).toEqual({ status: "approved" });
  });

  it("shows a note's text", async () => {
    renderAt("/projects/1");

    fireEvent.click(await screen.findByTestId("memory-file-MEMORY.md"));

    expect(await screen.findByTestId("memory-content")).toHaveTextContent(
      "launch is Tuesday",
    );
  });

  it("renames the project", async () => {
    renderAt("/projects/1");

    fireEvent.click(await screen.findByTestId("project-edit"));
    await screen.findByTestId("project-form");
    fireEvent.change(screen.getByTestId("project-name"), {
      target: { value: "renamed" },
    });
    fireEvent.click(screen.getByTestId("project-save"));

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].method).toBe("PATCH");
    expect(JSON.parse(writes()[0].body)).toEqual({ name: "renamed" });
  });

  it("deletes the project after confirmation and goes back to the list", async () => {
    renderAt("/projects/1");

    fireEvent.click(await screen.findByTestId("project-delete"));
    expect(writes()).toHaveLength(0);
    fireEvent.click(await screen.findByTestId("confirm-button"));

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].method).toBe("DELETE");
    expect(writes()[0].url).toBe("/api/v1/projects/1");
    expect(await screen.findByTestId("projects-page")).toBeInTheDocument();
  });

  it("gives an ordinary member nothing to change", async () => {
    projects = [project({ my_role: "member" })];
    renderAt("/projects/1");

    expect(await screen.findByTestId("member-2")).toBeInTheDocument();
    expect(screen.getByTestId("project-readonly-hint")).toBeInTheDocument();
    expect(screen.queryByTestId("member-role-2")).toBeNull();
    expect(screen.getByTestId("member-role-text-2")).toBeInTheDocument();
    expect(screen.queryByTestId("member-username")).toBeNull();
    expect(screen.queryByTestId("requests-section")).toBeNull();
    expect(screen.queryByTestId("project-edit")).toBeNull();
    expect(screen.queryByTestId("project-delete")).toBeNull();
    expect(seen.some((entry) => entry.url.includes("join-requests"))).toBe(
      false,
    );
  });

  it("shows only the project itself to somebody who is not in it", async () => {
    projects = [project({ visibility: "listed", my_role: null })];
    renderAt("/projects/1");

    expect(await screen.findByTestId("project-title")).toBeInTheDocument();
    expect(screen.getByTestId("project-my-role").textContent).toBe(
      "PROJ$NOT_A_MEMBER",
    );
    expect(screen.queryByTestId("members-section")).toBeNull();
    expect(screen.queryByTestId("memory-section")).toBeNull();
    expect(screen.queryByTestId("project-delete")).toBeNull();
    expect(seen.some((entry) => entry.url.includes("/members"))).toBe(false);
    expect(seen.some((entry) => entry.url.includes("/memory"))).toBe(false);
  });

  it("says so when the project does not exist", async () => {
    renderAt("/projects/77");

    expect(await screen.findByTestId("project-missing")).toBeInTheDocument();
  });
});
