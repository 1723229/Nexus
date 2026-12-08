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
let memberSaveConflict = false;
let currentUserId = 1;
let memory: Record<string, unknown>[] = [];

const project = (over: Record<string, unknown> = {}) => ({
  id: 1,
  name: "Apollo",
  description: "Moon shot",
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

const directory = [
  { user_id: 1, username: "ada", name: "Ada" },
  { user_id: 2, username: "grace", name: "Grace" },
  { user_id: 8, username: "alan", name: "Alan Turing" },
  { user_id: 9, username: "margaret", name: "Margaret Hamilton" },
];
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
      const { pathname: path, searchParams } = new URL(
        req.url ?? "/",
        "http://127.0.0.1",
      );
      const method = req.method ?? "";
      const part = path
        .replace("/api/v1/projects", "")
        .split("/")
        .filter(Boolean);
      if (path === "/api/v1/auth/check-auth") {
        send(200, {
          authenticated: true,
          user: { id: currentUserId, username: "ada" },
        });
      } else if (path === "/api/v1/auth/csrf/refresh") {
        send(200, { csrf_token: "t" });
      } else if (path === "/api/v1/projects" && method === "GET") {
        send(200, { data: projects, has_more: false });
      } else if (path === "/api/v1/projects" && method === "POST") {
        const created = project({ id: 5, name: "new" });
        projects.push(created);
        send(201, created);
      } else if (part[1] === "members" && method === "GET") {
        send(200, members);
      } else if (part[1] === "members" && method === "PUT") {
        if (memberSaveConflict) {
          send(409, {
            code: "project_members_changed",
            detail: "Members changed",
          });
        } else {
          const { user_ids: ids } = JSON.parse(
            Buffer.concat(chunks).toString(),
          ) as { user_ids: number[] };
          members = ids.map(
            (id) =>
              members.find((record) => record.user_id === id) ??
              member(directory.find((record) => record.user_id === id)),
          );
          send(200, members);
        }
      } else if (part[1] === "candidates" && method === "GET") {
        const query = searchParams.get("q")?.toLowerCase() ?? "";
        const matches = directory.filter(
          ({ name, username }) =>
            name.toLowerCase().includes(query) || username.includes(query),
        );
        const page = Number(searchParams.get("page") ?? "1");
        send(200, {
          data: matches.slice((page - 1) * 3, page * 3),
          has_more: matches.length > page * 3,
        });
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
  memberSaveConflict = false;
  currentUserId = 1;
  memoryReadFails = false;
  projects = [project()];
  members = [
    member({ user_id: 1, role: "maintainer", username: "ada", name: "Ada" }),
    member(),
  ];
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
  it("shows the caller's role on each project and identifies the project they own", async () => {
    projects = [
      project(),
      project({ id: 2, name: "Gemini", created_by: 2, my_role: "member" }),
    ];
    renderAt("/projects");

    expect(await screen.findAllByTestId("project-row")).toHaveLength(2);
    await waitFor(() =>
      expect(screen.getByTestId("project-role-1")).toHaveTextContent(
        "PROJ$OWNER",
      ),
    );
    expect(screen.getByTestId("project-role-2").textContent).toBe(
      "PROJ$ROLE_MEMBER",
    );
    expect(screen.queryByTestId("project-ask-1")).toBeNull();
    expect(screen.queryByTestId("project-ask-2")).not.toBeInTheDocument();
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
});

async function openMemberEditor() {
  const open = await screen.findByTestId("project-manage-members");
  await waitFor(() => expect(open).toBeEnabled());
  fireEvent.click(open);
  return screen.findByTestId("project-members-editor");
}

describe("a project's page against the API", () => {
  it("opens a searchable two-pane editor with the owner already selected", async () => {
    renderAt("/projects/1");
    const picker = await openMemberEditor();
    expect(
      within(picker).getByTestId("project-candidate-search"),
    ).toBeVisible();
    expect(within(picker).getByTestId("project-member-search")).toBeVisible();
    expect(within(picker).getByTestId("project-selected-1")).toHaveTextContent(
      "PROJ$OWNER",
    );
    expect(within(picker).getByTestId("project-member-save")).toBeDisabled();
  });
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
  it("shows the owner, other members and project notes", async () => {
    renderAt("/projects/1");
    expect(await screen.findByTestId("project-title")).toHaveTextContent(
      "Apollo",
    );
    expect(await screen.findByTestId("member-1")).toHaveTextContent("Ada");
    expect(screen.getByTestId("member-role-text-1")).toHaveTextContent(
      "PROJ$OWNER",
    );
    expect(await screen.findByTestId("member-2")).toHaveTextContent("Grace");
    expect(
      await screen.findByTestId("memory-file-MEMORY.md"),
    ).toBeInTheDocument();
  });

  it("stages selected users from multiple directory pages and sends one atomic save with removals", async () => {
    renderAt("/projects/1");
    await openMemberEditor();
    expect(screen.queryByTestId("project-candidate-1")).not.toBeInTheDocument();
    expect(
      screen.queryByTestId("project-selected-check-1"),
    ).not.toBeInTheDocument();
    fireEvent.click(await screen.findByTestId("project-candidate-8"));
    fireEvent.click(screen.getByTestId("project-candidates-more"));
    fireEvent.click(await screen.findByTestId("project-candidate-9"));
    fireEvent.click(screen.getByTestId("project-member-add-selected"));
    expect(screen.getByTestId("project-selected-8")).toHaveTextContent(
      "Alan Turing",
    );
    expect(screen.getByTestId("project-selected-9")).toHaveTextContent(
      "Margaret Hamilton",
    );
    fireEvent.click(screen.getByTestId("project-selected-check-2"));
    fireEvent.click(screen.getByTestId("project-member-remove-selected"));
    expect(screen.queryByTestId("project-selected-2")).not.toBeInTheDocument();
    expect(writes()).toHaveLength(0);
    fireEvent.click(screen.getByTestId("project-member-save"));
    expect(await screen.findByTestId("member-9")).toBeInTheDocument();
    expect(screen.queryByTestId("member-2")).not.toBeInTheDocument();
    expect(writes()).toHaveLength(1);
    expect(writes()[0].method).toBe("PUT");
    expect(writes()[0].url).toBe("/api/v1/projects/1/members");
    expect(JSON.parse(writes()[0].body)).toEqual({
      user_ids: [1, 8, 9],
      expected_user_ids: [1, 2],
    });
  });

  it("searches the whole directory with a server query and allows cancelling staged changes", async () => {
    renderAt("/projects/1");
    await openMemberEditor();
    fireEvent.change(screen.getByTestId("project-candidate-search"), {
      target: { value: " Hamilton " },
    });
    fireEvent.click(await screen.findByTestId("project-candidate-9"));
    expect(
      seen.some(
        (entry) =>
          new URL(entry.url, origin).searchParams.get("q") === "Hamilton",
      ),
    ).toBe(true);
    fireEvent.click(screen.getByTestId("project-member-add-selected"));
    fireEvent.change(screen.getByTestId("project-member-search"), {
      target: { value: "HamILton" },
    });
    expect(screen.getByTestId("project-selected-9")).toBeVisible();
    expect(screen.queryByTestId("project-selected-1")).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId("project-member-cancel"));
    expect(
      screen.queryByTestId("project-members-editor"),
    ).not.toBeInTheDocument();
    expect(screen.queryByTestId("member-9")).not.toBeInTheDocument();
    expect(writes()).toHaveLength(0);
    await openMemberEditor();
    expect(screen.getByTestId("project-member-save")).toBeDisabled();
  });

  it("requires reloading the roster after a conflicting membership save", async () => {
    renderAt("/projects/1");
    await openMemberEditor();
    fireEvent.click(await screen.findByTestId("project-candidate-8"));
    fireEvent.click(screen.getByTestId("project-member-add-selected"));
    memberSaveConflict = true;
    fireEvent.click(screen.getByTestId("project-member-save"));
    expect(await screen.findByText("PROJ$MEMBERS_CHANGED")).toBeVisible();
    expect(screen.getByTestId("project-member-save")).toBeDisabled();
    expect(screen.getByTestId("project-selected-8")).toBeInTheDocument();
    members.push(member({ user_id: 9, name: "Margaret Hamilton" }));
    fireEvent.click(screen.getByTestId("project-member-reload"));
    await waitFor(() =>
      expect(
        screen.queryByTestId("project-members-editor"),
      ).not.toBeInTheDocument(),
    );
    await openMemberEditor();
    expect(screen.getByTestId("project-selected-9")).toBeInTheDocument();
    expect(screen.queryByTestId("project-selected-8")).not.toBeInTheDocument();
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

  it.each(["maintainer", "member", "viewer"])(
    "gives a non-owner %s the roster without member management",
    async (role) => {
      currentUserId = 2;
      projects = [project({ my_role: role })];
      renderAt("/projects/1");
      expect(await screen.findByTestId("member-2")).toBeInTheDocument();
      expect(
        screen.queryByTestId("project-manage-members"),
      ).not.toBeInTheDocument();
      expect(seen.some((entry) => entry.url.includes("/candidates"))).toBe(
        false,
      );
      expect(screen.getByTestId("project-new-chat")).toBeInTheDocument();
      if (role !== "maintainer") {
        expect(screen.queryByTestId("project-edit")).not.toBeInTheDocument();
        expect(screen.queryByTestId("project-delete")).not.toBeInTheDocument();
      }
    },
  );

  it("says so when the project does not exist", async () => {
    renderAt("/projects/77");

    expect(await screen.findByTestId("project-missing")).toBeInTheDocument();
  });
});
