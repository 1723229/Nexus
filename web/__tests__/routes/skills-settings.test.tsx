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
import SkillsSettingsScreen from "#/routes/skills-settings";
import {
  __resetActiveStoreForTests,
  setActiveSelection,
  setRegisteredBackends,
} from "#/api/backend-registry/active-store";

configure({ asyncUtilTimeout: 5000 });

/**
 * The page runs against a real HTTP server on this machine that stands in for the Nexus API's
 * skill routes and records every request; the run against the real API is a separate step.
 */
interface Seen {
  method: string;
  url: string;
  body: string;
}

let server: http.Server;
let origin = "";
let seen: Seen[] = [];
let skills: unknown[] = [];
let versions: unknown[] = [];
let me: { id: number; is_superuser: boolean } = { id: 1, is_superuser: false };

const version = (over: Record<string, unknown> = {}) => ({
  id: 1,
  skill_id: 10,
  version: 1,
  status: "published",
  description: "Write the report",
  content_hash: "h",
  source: "manual",
  note: null,
  created_by: 1,
  created_at: "2026-12-03T00:00:00Z",
  published_at: "2026-12-03T00:00:00Z",
  files: [],
  ...over,
});

const skill = (over: Record<string, unknown> = {}) => ({
  id: 10,
  name: "report",
  created_by: 1,
  published: version(),
  has_draft: false,
  bindings: [
    { id: 100, skill_id: 10, scope: "user", name: "report", enabled: true },
  ],
  ...over,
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
      } else if (url === "/api/skills-registry" && req.method === "GET") {
        send(200, skills);
      } else if (url === "/api/skills-registry" && req.method === "POST") {
        send(201, skill({ id: 12, name: "created", published: null }));
      } else if (/\/versions\/\d+$/.test(url) && req.method === "GET") {
        const number = Number(url.split("/").pop());
        send(200, {
          ...(versions.find(
            (item) => (item as { version: number }).version === number,
          ) as object),
          content: `# text of ${number}`,
        });
      } else if (url.endsWith("/versions") && req.method === "GET") {
        send(200, versions);
      } else if (url.endsWith("/versions") && req.method === "POST") {
        const draft = version({ id: 3, version: 3, status: "draft" });
        versions = [draft, ...versions];
        send(201, draft);
      } else if (url.endsWith("/draft") || url.endsWith("/publish")) {
        send(200, version({ id: 3, version: 3 }));
      } else if (url.endsWith("/rollback")) {
        send(200, version());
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
  skills = [skill()];
  versions = [
    version({ id: 2, version: 2, status: "archived" }),
    version({ id: 1, version: 1 }),
  ];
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
  return render(<SkillsSettingsScreen />, {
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

describe("the skills page against the registry", () => {
  it("lists each skill with where it is in force and which version is published", async () => {
    skills = [
      skill(),
      skill({
        id: 11,
        name: "draft-only",
        published: null,
        has_draft: true,
        bindings: [
          {
            id: 101,
            skill_id: 11,
            scope: "global",
            name: "draft-only",
            enabled: true,
          },
        ],
        created_by: 99,
      }),
    ];
    renderPage();

    expect(await screen.findAllByTestId("skill-item")).toHaveLength(2);
    expect(screen.getByTestId("skill-version-label-10").textContent).toBe(
      "SKILLREG$VERSION",
    );
    expect(screen.getByTestId("skill-version-label-11").textContent).toBe(
      "SKILLREG$NOT_PUBLISHED",
    );
    expect(screen.getByTestId("skill-scope-11").textContent).toBe(
      "MCP$SCOPE_BADGE_GLOBAL",
    );
  });

  it("says so when there are none", async () => {
    skills = [];
    renderPage();

    expect(await screen.findByTestId("skills-empty")).toBeInTheDocument();
  });

  it("filters by binding and shows the matching scope for a skill bound in both", async () => {
    skills = [
      skill(),
      skill({
        id: 11,
        name: "shared",
        bindings: [
          {
            id: 101,
            skill_id: 11,
            scope: "global",
            name: "shared",
            enabled: true,
          },
          {
            id: 102,
            skill_id: 11,
            scope: "user",
            name: "shared",
            enabled: false,
          },
        ],
      }),
    ];
    renderPage();
    expect(await screen.findAllByTestId("skill-item")).toHaveLength(2);

    const global = screen.getByRole("button", {
      name: "MCP$SCOPE_BADGE_GLOBAL",
    });
    fireEvent.click(global);
    expect(global).toHaveAttribute("aria-pressed", "true");
    expect(screen.getAllByTestId("skill-item")).toHaveLength(1);
    expect(screen.getByTestId("skill-scope-11")).toHaveTextContent(
      "MCP$SCOPE_BADGE_GLOBAL",
    );
    expect(screen.queryByTestId("skill-toggle-11")).not.toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("button", { name: "MCP$SCOPE_BADGE_USER" }),
    );
    expect(screen.getAllByTestId("skill-item")).toHaveLength(2);
    expect(screen.getByTestId("skill-scope-11")).toHaveTextContent(
      "MCP$SCOPE_BADGE_USER",
    );
    expect(screen.getByTestId("skill-toggle-11")).toBeInTheDocument();
  });

  it.each([false, true])(
    "shows both scopes and enforces global save permission (admin: %s)",
    async (isAdmin) => {
      me.is_superuser = isAdmin;
      renderPage();
      fireEvent.click(await screen.findByTestId("skill-add"));
      const scope = await screen.findByTestId("skill-scope");
      fireEvent.change(screen.getByTestId("skill-name"), {
        target: { value: "new-skill" },
      });
      fireEvent.change(screen.getByTestId("skill-content"), {
        target: { value: "# New skill" },
      });
      expect(scope).toHaveValue("MCP$SCOPE_USER");
      fireEvent.click(scope);
      fireEvent.click(
        await screen.findByRole("option", { name: "MCP$SCOPE_GLOBAL" }),
      );

      const save = screen.getByTestId("skill-save");
      const form = save.closest("form")!;
      if (isAdmin) {
        expect(save).toBeEnabled();
        fireEvent.click(save);
        await waitFor(() =>
          expect(
            writes().some((request) => request.url.endsWith("/publish")),
          ).toBe(true),
        );
        expect(JSON.parse(writes()[0].body)).toMatchObject({ scope: "global" });
      } else {
        expect(save).toBeDisabled();
        expect(
          screen.getByText("COMMON$GLOBAL_SCOPE_ADMIN_ONLY"),
        ).toBeVisible();
        fireEvent.submit(form);
        expect(writes()).toHaveLength(0);
        fireEvent.click(scope);
        fireEvent.click(
          await screen.findByRole("option", { name: "MCP$SCOPE_USER" }),
        );
        expect(save).toBeEnabled();
      }
    },
  );

  it("creates a skill with a script marked executable, then publishes it", async () => {
    renderPage();
    fireEvent.click(await screen.findByTestId("skill-add"));
    await screen.findByTestId("skill-editor");

    fireEvent.change(screen.getByTestId("skill-name"), {
      target: { value: "created" },
    });
    fireEvent.change(screen.getByTestId("skill-content"), {
      target: { value: "# Run scripts/run.sh" },
    });
    const script = new File(["echo ran\n"], "run.sh", { type: "text/plain" });
    fireEvent.change(screen.getByTestId("skill-file-input"), {
      target: { files: [script] },
    });
    await screen.findByTestId("skill-file-row");
    expect(
      (screen.getByTestId("skill-file-executable-0") as HTMLInputElement)
        .checked,
    ).toBe(true);
    fireEvent.click(screen.getByTestId("skill-save"));

    await waitFor(() => expect(writes()).toHaveLength(2));
    expect(writes()[0].url).toBe("/api/skills-registry");
    expect(JSON.parse(writes()[0].body)).toEqual({
      name: "created",
      scope: "user",
      content: "# Run scripts/run.sh",
      files: [
        { path: "run.sh", mode: 0o755, content_base64: btoa("echo ran\n") },
      ],
    });
    expect(writes()[1].url).toBe("/api/skills-registry/12/publish");
  });

  it("leaves a skill unpublished when asked to", async () => {
    renderPage();
    fireEvent.click(await screen.findByTestId("skill-add"));
    await screen.findByTestId("skill-editor");
    fireEvent.change(screen.getByTestId("skill-name"), {
      target: { value: "created" },
    });
    fireEvent.change(screen.getByTestId("skill-content"), {
      target: { value: "text" },
    });
    fireEvent.click(screen.getByTestId("skill-publish-now"));
    fireEvent.click(screen.getByTestId("skill-save"));

    await waitFor(() => expect(writes()).toHaveLength(1));
    await waitFor(() =>
      expect(screen.queryByTestId("skill-editor")).not.toBeInTheDocument(),
    );
    expect(writes()).toHaveLength(1);
  });

  it("does not send a form that is not valid", async () => {
    renderPage();
    fireEvent.click(await screen.findByTestId("skill-add"));
    await screen.findByTestId("skill-editor");
    fireEvent.change(screen.getByTestId("skill-name"), {
      target: { value: "bad name" },
    });
    fireEvent.click(screen.getByTestId("skill-save"));

    await waitFor(() =>
      expect(screen.getByTestId("skill-editor")).toBeInTheDocument(),
    );
    expect(writes()).toHaveLength(0);
  });

  it("shows the versions of a skill and reads one of them", async () => {
    renderPage();
    fireEvent.click(await screen.findByTestId("skill-item"));

    expect(await screen.findByTestId("skill-version-1")).toBeInTheDocument();
    expect(screen.getByTestId("skill-version-status-2").textContent).toBe(
      "SKILLREG$STATUS_ARCHIVED",
    );
    fireEvent.click(screen.getByTestId("skill-view-2"));

    expect(
      await screen.findByTestId("skill-version-content"),
    ).toHaveTextContent("# text of 2");
  });

  it("makes an older version current again", async () => {
    renderPage();
    fireEvent.click(await screen.findByTestId("skill-item"));
    fireEvent.click(await screen.findByTestId("skill-rollback-2"));

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].method).toBe("POST");
    expect(writes()[0].url).toBe("/api/skills-registry/10/versions/2/rollback");
  });

  it("starts a draft from the published version and opens it for editing", async () => {
    renderPage();
    fireEvent.click(await screen.findByTestId("skill-item"));
    fireEvent.click(await screen.findByTestId("skill-new-draft"));

    expect(await screen.findByTestId("skill-editor")).toBeInTheDocument();
    expect(writes()[0].url).toBe("/api/skills-registry/10/versions");
  });

  async function openDraftEditor() {
    versions = [
      version({ id: 3, version: 3, status: "draft", files: [] }),
      version(),
    ];
    skills = [skill({ has_draft: true })];
    renderPage();
    fireEvent.click(await screen.findByTestId("skill-item"));
    fireEvent.click(await screen.findByTestId("skill-edit-draft"));
    await screen.findByTestId("skill-editor");
    await waitFor(() =>
      expect(
        (screen.getByTestId("skill-content") as HTMLTextAreaElement).value,
      ).toBe("# text of 3"),
    );
    fireEvent.change(screen.getByTestId("skill-content"), {
      target: { value: "# changed" },
    });
  }

  it("saves an edited draft without touching its files and without publishing it", async () => {
    await openDraftEditor();
    expect(screen.getByTestId("skill-publish-now")).not.toBeChecked();

    fireEvent.click(screen.getByTestId("skill-save"));

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].method).toBe("PUT");
    expect(writes()[0].url).toBe("/api/skills-registry/10/draft");
    expect(JSON.parse(writes()[0].body)).toEqual({ content: "# changed" });
    // Give a stray publish call time to show up before asserting it never came.
    await new Promise((resolve) => setTimeout(resolve, 300));
    expect(writes()).toHaveLength(1);
  });

  it("publishes an edited draft once the publish-now box is ticked", async () => {
    await openDraftEditor();

    fireEvent.click(screen.getByTestId("skill-publish-now"));
    fireEvent.click(screen.getByTestId("skill-save"));

    await waitFor(() => expect(writes()).toHaveLength(2));
    expect(writes()[0].method).toBe("PUT");
    expect(writes()[0].url).toBe("/api/skills-registry/10/draft");
    expect(writes()[1].url).toBe("/api/skills-registry/10/publish");
  });

  it("switches a skill off through its binding", async () => {
    renderPage();
    const toggle = await screen.findByTestId("skill-toggle-10");

    fireEvent.click(toggle.querySelector("button") ?? toggle);

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].method).toBe("PATCH");
    expect(writes()[0].url).toBe("/api/skills-registry/bindings/100");
    expect(JSON.parse(writes()[0].body)).toEqual({ enabled: false });
  });

  it("deletes a skill after confirmation", async () => {
    renderPage();
    fireEvent.click(await screen.findByTestId("skill-item"));
    fireEvent.click(await screen.findByTestId("skill-delete"));
    fireEvent.click(await screen.findByTestId("confirm-button"));

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].method).toBe("DELETE");
    expect(writes()[0].url).toBe("/api/skills-registry/10");
  });

  it("lets somebody who did not make a skill read its versions but not change them", async () => {
    skills = [skill({ created_by: 99 })];
    renderPage();
    fireEvent.click(await screen.findByTestId("skill-item"));

    expect(
      await screen.findByTestId("skill-readonly-hint"),
    ).toBeInTheDocument();
    expect(screen.queryByTestId("skill-delete")).not.toBeInTheDocument();
    expect(screen.queryByTestId("skill-new-draft")).not.toBeInTheDocument();
    expect(screen.queryByTestId("skill-rollback-2")).not.toBeInTheDocument();
  });

  it("lets an administrator change somebody else's skill", async () => {
    me = { id: 2, is_superuser: true };
    skills = [skill({ created_by: 99 })];
    renderPage();
    fireEvent.click(await screen.findByTestId("skill-item"));

    expect(await screen.findByTestId("skill-new-draft")).toBeInTheDocument();
    expect(screen.queryByTestId("skill-readonly-hint")).not.toBeInTheDocument();
  });
});
