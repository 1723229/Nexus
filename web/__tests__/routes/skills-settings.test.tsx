import {
  bindHomeComposerAccount,
  homePromptDraftKey,
} from "#/stores/resource-choices";
import userEvent from "@testing-library/user-event";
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
import { useResourceChoices } from "#/stores/resource-choices";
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
      } else if (url === "/api/skills" && req.method === "GET") {
        send(200, skills);
      } else if (url === "/api/skills" && req.method === "POST") {
        send(201, skill({ id: 12, name: "created", published: null }));
      } else if (/\/versions\/\d+$/.test(url) && req.method === "GET") {
        const number = Number(url.split("/").pop());
        send(200, {
          content: `# text of ${number}`,
          ...(versions.find(
            (item) => (item as { version: number }).version === number,
          ) as object),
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
  bindHomeComposerAccount(17);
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
    await userEvent.click(screen.getByTestId("skill-more-10"));
    expect(screen.getByTestId("skill-version-label-10").textContent).toBe(
      "SKILLREG$VERSION",
    );
    await userEvent.keyboard("{Escape}");
    await userEvent.click(screen.getByTestId("skill-more-11"));
    expect(screen.getByTestId("skill-version-label-11").textContent).toBe(
      "SKILLREG$NOT_PUBLISHED",
    );
    expect(screen.getByTestId("skill-scope-11").textContent).toBe(
      "MCP$SCOPE_BADGE_GLOBAL",
    );
  });

  it("combines category chips with search and keeps the filters after reading a skill", async () => {
    skills = [
      skill({
        published: version({ category: "Reports", triggers: ["invoice"] }),
      }),
      skill({
        id: 11,
        name: "outline",
        published: version({ category: "Writing" }),
      }),
    ];
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Reports" }));
    fireEvent.change(screen.getByTestId("skill-search"), {
      target: { value: "invoice" },
    });
    expect(screen.getAllByTestId("skill-item")).toHaveLength(1);
    screen.getByRole("main").scrollTop = 90;
    fireEvent.click(screen.getByTestId("skill-open-10"));
    expect(
      await screen.findByRole("heading", { name: "report", level: 1 }),
    ).toHaveFocus();
    fireEvent.click(await screen.findByTestId("skill-detail-close"));
    expect(screen.getByRole("main").scrollTop).toBe(90);
    expect(screen.getByTestId("skill-open-10")).toHaveFocus();
    expect(screen.getByRole("button", { name: "Reports" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByTestId("skill-search")).toHaveValue("invoice");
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
    await userEvent.click(screen.getByTestId("skill-more-11"));
    expect(screen.getByTestId("skill-scope-11")).toHaveTextContent(
      "MCP$SCOPE_BADGE_GLOBAL",
    );
    expect(screen.getByTestId("skill-toggle-11")).toBeEnabled();
    await userEvent.keyboard("{Escape}");

    fireEvent.click(
      screen.getByRole("button", { name: "MCP$SCOPE_BADGE_USER" }),
    );
    expect(screen.getAllByTestId("skill-item")).toHaveLength(2);
    await userEvent.click(screen.getByTestId("skill-more-11"));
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
    expect(screen.getByTestId("skill-editor-preview")).toContainElement(
      screen.getByRole("heading", { name: "Run scripts/run.sh", level: 2 }),
    );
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
    expect(writes()[0].url).toBe("/api/skills");
    expect(JSON.parse(writes()[0].body)).toEqual({
      name: "created",
      scope: "user",
      content: "# Run scripts/run.sh",
      files: [
        { path: "run.sh", mode: 0o755, content_base64: btoa("echo ran\n") },
      ],
    });
    expect(writes()[1].url).toBe("/api/skills/12/publish");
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
    fireEvent.click(await screen.findByTestId("skill-open-10"));

    expect(await screen.findByTestId("skill-version-1")).toBeInTheDocument();
    expect(screen.getByTestId("skill-version-status-2").textContent).toBe(
      "SKILLREG$STATUS_ARCHIVED",
    );
    expect(
      await screen.findByRole("heading", { name: "text of 1", level: 2 }),
    ).toBeVisible();
    expect(screen.queryByTestId("skill-search")).toBeNull();
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(screen.getByTestId("skill-view-2"));
    expect(
      await screen.findByRole("heading", { name: "text of 2", level: 2 }),
    ).toBeVisible();
  });

  it.each([null, "Continue my existing request"])(
    "tries the selected archived version and preserves an existing prompt (%s)",
    async (existing) => {
      const trigger = "Summarize the last invoice";
      const previous = version({
        id: 72,
        version: 2,
        status: "archived",
        triggers: [trigger],
      });
      versions = [previous, version()];
      sessionStorage.clear();
      useResourceChoices.getState().clear();
      if (existing) sessionStorage.setItem(homePromptDraftKey(17), existing);
      try {
        renderPage();
        fireEvent.click(await screen.findByTestId("skill-open-10"));
        fireEvent.click(await screen.findByTestId("skill-view-2"));
        await screen.findByRole("heading", { name: "text of 2" });
        fireEvent.click(screen.getByTestId("skill-try-once"));
        expect(useResourceChoices.getState().choices).toEqual([
          { kind: "skill", resource_id: 10, version_id: 72, name: "report" },
        ]);
        expect(sessionStorage.getItem(homePromptDraftKey(17))).toBe(
          existing || trigger,
        );
      } finally {
        sessionStorage.clear();
        useResourceChoices.getState().clear();
      }
    },
  );

  it("forks the version being read into a personal draft", async () => {
    renderPage();
    fireEvent.click(await screen.findByTestId("skill-open-10"));
    fireEvent.click(await screen.findByTestId("skill-view-2"));
    await screen.findByRole("heading", { name: "text of 2" });
    fireEvent.click(screen.getByText("RESOURCE$CREATE_PERSONAL_COPY"));
    fireEvent.change(screen.getByLabelText("RESOURCE$COPY_NAME"), {
      target: { value: "report-copy" },
    });
    fireEvent.click(screen.getByTestId("skill-fork"));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0]).toMatchObject({
      method: "POST",
      url: "/api/skills/10/fork",
    });
    expect(JSON.parse(writes()[0].body)).toEqual({
      name: "report-copy",
      version: 2,
    });
  });

  it("resolves package links against the displayed version and leaves missing, escaping, and remote image references inert", async () => {
    const content =
      "[Guide](./refs/ref%20one.md) [Missing](missing.md) [Outside](../refs/ref%20one.md) [Remote guide](https://example.org/guide) ![Outside image](https://example.org/tracker.png)";
    const file = { path: "refs/ref one.md", mode: 420, size: 1, sha256: "h" };
    versions = [
      version({ id: 2, version: 2, status: "archived", content, files: [] }),
      version({ content, files: [file] }),
    ];
    renderPage();
    fireEvent.click(await screen.findByTestId("skill-open-10"));
    expect(await screen.findByRole("link", { name: "Guide" })).toHaveAttribute(
      "href",
      `${origin}/api/skills/10/versions/1/files/refs/ref%20one.md`,
    );
    expect(screen.queryByRole("link", { name: "Missing" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Outside" })).toBeNull();
    expect(screen.getByRole("link", { name: "Remote guide" })).toHaveAttribute(
      "rel",
      "noopener noreferrer",
    );
    expect(screen.getByText("Outside image")).toBeVisible();
    expect(screen.queryByRole("img", { name: "Outside image" })).toBeNull();
    fireEvent.click(screen.getByTestId("skill-view-2"));
    await waitFor(() =>
      expect(screen.queryByRole("link", { name: "Guide" })).toBeNull(),
    );
    await screen.findByText("Guide");
  });

  it("draft preview switches from saved attachments to the replacement set and back", async () => {
    const file = { path: "ref.txt", mode: 420, size: 1, sha256: "h" };
    versions = [
      version({
        id: 3,
        version: 3,
        status: "draft",
        content: "[Reference](ref.txt)",
        files: [file],
      }),
      version(),
    ];
    skills = [skill({ has_draft: true })];
    renderPage();
    fireEvent.click(await screen.findByTestId("skill-open-10"));
    fireEvent.click(await screen.findByTestId("skill-edit-draft"));
    expect(
      await screen.findByRole("link", { name: "Reference" }),
    ).toHaveAttribute(
      "href",
      `${origin}/api/skills/10/versions/3/files/ref.txt`,
    );
    fireEvent.click(screen.getByTestId("skill-replace-files"));
    expect(screen.queryByRole("link", { name: "Reference" })).toBeNull();
    fireEvent.change(screen.getByTestId("skill-file-input"), {
      target: { files: [new File(["replacement"], "ref.txt")] },
    });
    expect(
      await screen.findByRole("button", { name: "Reference" }),
    ).toBeVisible();
    fireEvent.click(screen.getByTestId("skill-replace-files"));
    expect(screen.getByRole("link", { name: "Reference" })).toBeVisible();
    expect(writes()).toHaveLength(0);
  });

  it.each([
    [[], "RESOURCE$USE_NAME_TO"],
    [[" ", "The authored example"], "The authored example"],
  ])(
    "uses the shared motion-design starter with triggers %s",
    async (triggers, expected) => {
      skills = [
        skill({ name: "motion-design", published: version({ triggers }) }),
      ];
      try {
        sessionStorage.removeItem(homePromptDraftKey(17));
        renderPage();
        fireEvent.click(await screen.findByTestId("skill-card-try-10"));
        expect(sessionStorage.getItem(homePromptDraftKey(17))).toBe(expected);
      } finally {
        sessionStorage.removeItem(homePromptDraftKey(17));
        useResourceChoices.getState().clear();
      }
    },
  );

  it("makes an older version current again", async () => {
    renderPage();
    fireEvent.click(await screen.findByTestId("skill-open-10"));
    fireEvent.click(await screen.findByTestId("skill-rollback-2"));

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].method).toBe("POST");
    expect(writes()[0].url).toBe("/api/skills/10/versions/2/rollback");
  });

  it("starts a draft from the published version and opens it for editing", async () => {
    renderPage();
    fireEvent.click(await screen.findByTestId("skill-open-10"));
    fireEvent.click(await screen.findByTestId("skill-new-draft"));

    expect(await screen.findByTestId("skill-editor")).toBeInTheDocument();
    expect(writes()[0].url).toBe("/api/skills/10/versions");
  });

  async function openDraftEditor() {
    versions = [
      version({ id: 3, version: 3, status: "draft", files: [] }),
      version(),
    ];
    skills = [skill({ has_draft: true })];
    renderPage();
    fireEvent.click(await screen.findByTestId("skill-open-10"));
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
    expect(writes()[0].url).toBe("/api/skills/10/draft");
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
    expect(writes()[0].url).toBe("/api/skills/10/draft");
    expect(writes()[1].url).toBe("/api/skills/10/publish");
  });

  it("switches a skill off through its binding", async () => {
    renderPage();
    await userEvent.click(await screen.findByTestId("skill-more-10"));
    const toggle = await screen.findByTestId("skill-toggle-10");

    fireEvent.click(toggle.querySelector("button") ?? toggle);

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].method).toBe("PATCH");
    expect(writes()[0].url).toBe("/api/skills/bindings/100");
    expect(JSON.parse(writes()[0].body)).toEqual({ enabled: false });
  });

  it("deletes a skill after confirmation", async () => {
    renderPage();
    fireEvent.click(await screen.findByTestId("skill-open-10"));
    fireEvent.click(await screen.findByTestId("skill-delete"));
    fireEvent.click(await screen.findByTestId("confirm-button"));

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].method).toBe("DELETE");
    expect(writes()[0].url).toBe("/api/skills/10");
  });

  it("lets somebody who did not make a skill read its versions but not change them", async () => {
    skills = [skill({ created_by: 99 })];
    renderPage();
    fireEvent.click(await screen.findByTestId("skill-open-10"));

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
    fireEvent.click(await screen.findByTestId("skill-open-10"));

    expect(await screen.findByTestId("skill-new-draft")).toBeInTheDocument();
    expect(screen.queryByTestId("skill-readonly-hint")).not.toBeInTheDocument();
  });
});
