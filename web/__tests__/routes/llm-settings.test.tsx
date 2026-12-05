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
import { http as mswHttp, passthrough } from "msw";
import { clearCsrfToken } from "@nexus/client";
import { server as mocks } from "#/mocks/node";
import { ActiveBackendProvider } from "#/contexts/active-backend-context";
import LlmSettingsRoute from "#/routes/llm-settings";
import {
  __resetActiveStoreForTests,
  setActiveSelection,
  setRegisteredBackends,
} from "#/api/backend-registry/active-store";

configure({ asyncUtilTimeout: 5000 });

/**
 * The page runs against a real HTTP server on this machine that stands in for the Nexus API's
 * model status and settings routes and records every request; the run against the real API is a
 * separate step.
 */
interface Seen {
  method: string;
  url: string;
  body: string;
}

let server: http.Server;
let origin = "";
let seen: Seen[] = [];
let status: unknown[] = [];

const adapter = (over: Record<string, unknown> = {}) => ({
  agent_kind: "claude-code",
  source: "none",
  base_url: null,
  model: null,
  models: [],
  subscription: false,
  unreadable: false,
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
      const send = (code: number, payload: unknown) => {
        res.writeHead(code, { "content-type": "application/json" });
        res.end(JSON.stringify(payload));
      };
      const url = req.url ?? "";
      if (url === "/api/v1/auth/check-auth") {
        send(200, { authenticated: true, user: { id: 1, username: "ada" } });
      } else if (url === "/api/v1/auth/csrf/refresh") {
        send(200, { csrf_token: "t" });
      } else if (url === "/api/model-endpoints/status") {
        send(200, status);
      } else if (
        url.includes("ANTHROPIC_BASE_URL") &&
        req.method === "DELETE"
      ) {
        send(404, { detail: "not found" });
      } else if (req.method === "DELETE") {
        send(200, {});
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
  // The shared mock server answers the settings routes itself; these tests want the real local server.
  mocks.use(
    mswHttp.all("*/api/settings", () => passthrough()),
    mswHttp.all("*/api/settings/*", () => passthrough()),
  );
  seen = [];
  status = [adapter(), adapter({ agent_kind: "codex" })];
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
  return render(<LlmSettingsRoute />, {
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

describe("the model page against the API", () => {
  it("says for each agent whether it runs on the account's own key, the platform's default or nothing", async () => {
    status = [
      adapter({
        source: "personal",
        model: "mine",
        base_url: "https://a.test",
      }),
      adapter({
        agent_kind: "codex",
        source: "default",
        model: "platform",
        models: ["platform", "other"],
      }),
    ];
    renderPage();

    expect(
      (await screen.findByTestId("model-source-claude-code")).dataset.source,
    ).toBe("personal");
    expect(screen.getByTestId("model-source-codex").dataset.source).toBe(
      "default",
    );
    expect(screen.getByTestId("model-current-claude-code").textContent).toBe(
      "MODELPAGE$MODEL_IS",
    );
  });

  it("tells somebody with no key at all, and cannot save without one", async () => {
    renderPage();

    expect(
      (await screen.findByTestId("model-source-claude-code")).dataset.source,
    ).toBe("none");
    expect(
      (screen.getByTestId("model-save-claude-code") as HTMLButtonElement)
        .disabled,
    ).toBe(true);
    expect(
      screen.queryByTestId("model-remove-claude-code"),
    ).not.toBeInTheDocument();
  });

  it("saves a new key, endpoint and model as the account's own", async () => {
    renderPage();
    await screen.findByTestId("model-card-claude-code");

    fireEvent.change(screen.getByTestId("model-key-claude-code"), {
      target: { value: "sk-mine" },
    });
    fireEvent.change(screen.getByTestId("model-endpoint-claude-code"), {
      target: { value: "https://mine.test/anthropic" },
    });
    fireEvent.change(screen.getByTestId("model-name-claude-code"), {
      target: { value: "my-model" },
    });
    fireEvent.click(screen.getByTestId("model-save-claude-code"));

    await waitFor(() => expect(writes()).toHaveLength(3));
    expect(writes().map((entry) => [entry.method, entry.url])).toEqual([
      ["PUT", "/api/settings/secrets"],
      ["PUT", "/api/settings/secrets"],
      ["PATCH", "/api/settings"],
    ]);
    expect(JSON.parse(writes()[0].body)).toEqual({
      name: "ANTHROPIC_API_KEY",
      value: "sk-mine",
    });
    expect(JSON.parse(writes()[1].body)).toEqual({
      name: "ANTHROPIC_BASE_URL",
      value: "https://mine.test/anthropic",
    });
    expect(JSON.parse(writes()[2].body)).toEqual({
      misc_settings_diff: { model_by_agent: { "claude-code": "my-model" } },
    });
  });

  it("uses the codex secret names for codex, and leaves an empty endpoint out", async () => {
    renderPage();
    await screen.findByTestId("model-card-codex");

    fireEvent.change(screen.getByTestId("model-key-codex"), {
      target: { value: "sk-codex" },
    });
    fireEvent.click(screen.getByTestId("model-save-codex"));

    await waitFor(() => expect(writes().length).toBeGreaterThanOrEqual(2));
    expect(JSON.parse(writes()[0].body).name).toBe("OPENAI_API_KEY");
    expect(
      writes().some((entry) => entry.url.includes("OPENAI_BASE_URL")),
    ).toBe(true);
  });

  it("changes only the model of an account that already has a key, without asking for the key again", async () => {
    status = [
      adapter({ source: "personal", model: "old", base_url: "https://a.test" }),
      adapter({ agent_kind: "codex" }),
    ];
    renderPage();
    await screen.findByTestId("model-card-claude-code");

    fireEvent.change(screen.getByTestId("model-name-claude-code"), {
      target: { value: "new" },
    });
    fireEvent.click(screen.getByTestId("model-save-claude-code"));

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].method).toBe("PATCH");
    expect(JSON.parse(writes()[0].body)).toEqual({
      misc_settings_diff: { model_by_agent: { "claude-code": "new" } },
    });
  });

  it("clears a model by saving it empty", async () => {
    status = [
      adapter({ source: "personal", model: "old" }),
      adapter({ agent_kind: "codex" }),
    ];
    renderPage();
    await screen.findByTestId("model-card-claude-code");

    fireEvent.change(screen.getByTestId("model-name-claude-code"), {
      target: { value: "" },
    });
    fireEvent.click(screen.getByTestId("model-save-claude-code"));

    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(JSON.parse(writes()[0].body)).toEqual({
      misc_settings_diff: { model_by_agent: { "claude-code": "" } },
    });
  });

  it("removes the account's own key and endpoint after confirmation", async () => {
    status = [
      adapter({ source: "personal", base_url: "https://a.test" }),
      adapter({ agent_kind: "codex" }),
    ];
    renderPage();
    fireEvent.click(await screen.findByTestId("model-remove-claude-code"));
    fireEvent.click(await screen.findByTestId("confirm-button"));

    await waitFor(() => expect(writes()).toHaveLength(2));
    expect(writes().map((entry) => [entry.method, entry.url])).toEqual([
      ["DELETE", "/api/settings/secrets/ANTHROPIC_API_KEY"],
      ["DELETE", "/api/settings/secrets/ANTHROPIC_BASE_URL"],
    ]);
  });

  it("never shows a key that was typed once the form is saved", async () => {
    renderPage();
    await screen.findByTestId("model-card-claude-code");
    fireEvent.change(screen.getByTestId("model-key-claude-code"), {
      target: { value: "sk-secret-typed" },
    });
    fireEvent.click(screen.getByTestId("model-save-claude-code"));

    await waitFor(() => expect(writes().length).toBeGreaterThan(0));
    await waitFor(() =>
      expect(
        (screen.getByTestId("model-key-claude-code") as HTMLInputElement).value,
      ).toBe(""),
    );
    expect(document.body.textContent).not.toContain("sk-secret-typed");
  });
});
