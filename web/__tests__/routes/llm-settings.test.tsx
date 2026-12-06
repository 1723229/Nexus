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
let provider = {
  id: 1,
  scope: "personal",
  name: "Local relay",
  base_url: "https://models.example",
  protocol: "openai-responses",
  revision: 3,
  has_api_key: true,
};
let route = {
  id: 2,
  provider_id: 1,
  model: "demo",
  revision: 4,
  verified: false,
  active: false,
};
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
      } else if (url === "/api/model-providers?scope=personal") {
        send(200, [provider]);
      } else if (url === "/api/model-routes?scope=personal") {
        send(200, {
          policy_revision: 5,
          protocols: ["openai-responses"],
          items: [route],
        });
      } else if (url === "/api/model-routes/effective") {
        send(200, {
          source: route.active ? "personal" : "global",
          model: route.active ? "demo" : "platform",
        });
      } else if (url === "/api/model-routes/2/probe") {
        route = { ...route, verified: true };
        send(200, route);
      } else if (url === "/api/model-routes/2/activate") {
        route = { ...route, active: true };
        send(200, route);
      } else if (url === "/api/model-providers/1" && req.method === "PUT") {
        provider = { ...provider, name: "Edited" };
        send(200, provider);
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
  route = { ...route, verified: false, active: false };
  provider = { ...provider, name: "Local relay" };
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

describe("personal model settings against HTTP", () => {
  it("shows fallback and gates activation on a successful test", async () => {
    renderPage();
    expect(await screen.findByText("platform")).toBeInTheDocument();
    const activate = screen.getByRole("button", { name: "MODEL$ACTIVATE" });
    expect(activate).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "MODEL$TEST" }));
    await waitFor(() => expect(activate).toBeEnabled());
    fireEvent.click(activate);
    await waitFor(() =>
      expect(writes().map((w) => JSON.parse(w.body))).toEqual([
        { expected_revision: 4 },
        { expected_revision: 4, expected_policy_revision: 5 },
      ]),
    );
    expect(seen.some((entry) => entry.url.includes("/executors"))).toBe(false);
  });
  it("retains the sealed credential on a name edit", async () => {
    renderPage();
    await screen.findByText("Local relay");
    fireEvent.click(screen.getAllByRole("button", { name: "MODEL$EDIT" })[0]);
    fireEvent.change(screen.getByLabelText("MODEL$PROVIDER_NAME"), {
      target: { value: "Edited" },
    });
    expect(screen.getByLabelText("MODEL$KEY")).toHaveValue("");
    fireEvent.click(screen.getByRole("button", { name: "MODEL$SAVE" }));
    await waitFor(() =>
      expect(writes().some((w) => w.method === "PUT")).toBe(true),
    );
    expect(JSON.parse(writes()[0].body)).toEqual({
      name: "Edited",
      protocol: "openai-responses",
      base_url: "https://models.example",
      expected_revision: 3,
    });
  });
});
