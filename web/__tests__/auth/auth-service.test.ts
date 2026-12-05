import http from "node:http";
import type { AddressInfo } from "node:net";
import {
  afterAll,
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";
import {
  clearCsrfToken,
  csrfHeaderFor,
  getCsrfToken,
  setCsrfToken,
} from "@nexus/client";
import AuthService from "#/api/auth-service/auth-service.api";
import { getAgentServerClientOptions } from "#/api/agent-server-client-options";
import { makeDefaultLocalBackend } from "#/api/backend-registry/default-backend";
import {
  __resetActiveStoreForTests,
  setActiveSelection,
  setRegisteredBackends,
} from "#/api/backend-registry/active-store";
import { loginRedirectTarget } from "#/components/features/auth/auth-gate";
import { safeReturnPath } from "#/routes/login";

/**
 * These talk to a real HTTP server on this machine, not to a mock. The server only stands in for the
 * Nexus API's account routes; the browser end-to-end run against the real API is a separate step.
 */
interface Seen {
  method: string;
  url: string;
  headers: http.IncomingHttpHeaders;
  body: string;
}

let server: http.Server;
let origin = "";
let seen: Seen[] = [];
let signedIn = true;
let refuseLogin = false;

beforeAll(async () => {
  server = http.createServer((req, res) => {
    const chunks: Buffer[] = [];
    req.on("data", (chunk: Buffer) => chunks.push(chunk));
    req.on("end", () => {
      seen.push({
        method: req.method ?? "",
        url: req.url ?? "",
        headers: req.headers,
        body: Buffer.concat(chunks).toString(),
      });
      const send = (status: number, body: unknown) => {
        res.writeHead(status, { "content-type": "application/json" });
        res.end(JSON.stringify(body));
      };
      if (req.url === "/api/v1/auth/check-auth") {
        send(
          200,
          signedIn
            ? {
                authenticated: true,
                user: { id: 7, username: "ada", email: "ada@example.com" },
              }
            : { authenticated: false },
        );
      } else if (req.url === "/api/v1/auth/csrf/refresh") {
        send(200, { csrf_token: "token-from-refresh" });
      } else if (req.url === "/api/v1/auth/login") {
        if (
          refuseLogin ||
          !req.headers["content-type"]?.includes("multipart/form-data")
        ) {
          send(401, { detail: "bad" });
        } else {
          send(200, { csrf_token: "token-from-login" });
        }
      } else if (req.url === "/api/v1/auth/logout") {
        send(200, { message: "Logged out successfully" });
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
  signedIn = true;
  refuseLogin = false;
  clearCsrfToken();
  window.localStorage.clear();
  __resetActiveStoreForTests();
  setRegisteredBackends([
    { id: "t", name: "t", host: origin, apiKey: "", kind: "local" },
  ]);
  setActiveSelection({ backendId: "t" });
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
  clearCsrfToken();
  window.localStorage.clear();
  __resetActiveStoreForTests();
});

describe("the CSRF header", () => {
  it.each(["GET", "HEAD", "OPTIONS", "get"])("is not sent for %s", (method) => {
    setCsrfToken("abc");
    expect(csrfHeaderFor(method)).toEqual({});
  });

  it.each(["POST", "PUT", "PATCH", "DELETE", "post"])(
    "is sent for %s",
    (method) => {
      setCsrfToken("abc");
      expect(csrfHeaderFor(method)).toEqual({ "X-CSRF-Token": "abc" });
    },
  );

  it("is not sent before a token is known, or after it is cleared", () => {
    expect(csrfHeaderFor("POST")).toEqual({});
    setCsrfToken("abc");
    clearCsrfToken();
    expect(csrfHeaderFor("POST")).toEqual({});
  });
});

describe("AuthService", () => {
  it("signs in with a form, keeps the token the API answers with, and sends it on writes only", async () => {
    await AuthService.login("ada", "pw-123456");

    expect(getCsrfToken()).toBe("token-from-login");
    expect(seen[0].method).toBe("POST");
    expect(seen[0].headers["content-type"]).toContain("multipart/form-data");
    expect(seen[0].body).toContain('name="username"');
    expect(seen[0].body).toContain("ada");
    expect(seen[0].headers["x-csrf-token"]).toBeUndefined();

    await AuthService.logout();
    expect(seen[1].url).toBe("/api/v1/auth/logout");
    expect(seen[1].headers["x-csrf-token"]).toBe("token-from-login");
  });

  it("sends the cookie mode on every request and no session key when there is none", async () => {
    const spy = vi.spyOn(globalThis, "fetch");

    await AuthService.currentUser();

    expect(spy).toHaveBeenCalled();
    spy.mock.calls.forEach(([, init]) => {
      expect(init?.credentials).toBe("include");
    });
    seen.forEach((request) => {
      expect(request.headers["x-session-api-key"]).toBeUndefined();
    });
  });

  it("restores the session after a reload: asks who is signed in, then fetches the token", async () => {
    const user = await AuthService.currentUser();

    expect(user).toEqual({ id: 7, username: "ada", email: "ada@example.com" });
    expect(seen.map((request) => `${request.method} ${request.url}`)).toEqual([
      "GET /api/v1/auth/check-auth",
      "POST /api/v1/auth/csrf/refresh",
    ]);
    expect(getCsrfToken()).toBe("token-from-refresh");
  });

  it("answers null and forgets the token when nobody is signed in", async () => {
    signedIn = false;
    setCsrfToken("stale");

    expect(await AuthService.currentUser()).toBeNull();
    expect(getCsrfToken()).toBeNull();
    expect(seen).toHaveLength(1);
  });

  it("raises on a refused sign-in and keeps no token", async () => {
    refuseLogin = true;

    await expect(AuthService.login("ada", "wrong")).rejects.toMatchObject({
      status: 401,
    });
    expect(getCsrfToken()).toBeNull();
  });

  it("registers an account as JSON", async () => {
    await AuthService.signUp({
      name: "Ada Lovelace",
      username: "ada",
      email: "ada@example.com",
      password: "pw-123456",
    });

    expect(seen[0].url).toBe("/api/v1/users/");
    expect(JSON.parse(seen[0].body)).toMatchObject({
      username: "ada",
      email: "ada@example.com",
    });
  });

  it("forgets the token on sign out", async () => {
    setCsrfToken("abc");
    await AuthService.logout();
    expect(getCsrfToken()).toBeNull();
  });
});

describe("client options without a registered backend", () => {
  it("do not throw and point at the page's origin", () => {
    setRegisteredBackends([]);

    const options = getAgentServerClientOptions();

    expect(options.host).toBe(window.location.origin);
    expect(options).not.toHaveProperty("apiKey");
  });

  it("point at VITE_BACKEND_BASE_URL when it is set", () => {
    setRegisteredBackends([]);
    vi.stubEnv("VITE_BACKEND_BASE_URL", "https://api.example.test/");

    expect(getAgentServerClientOptions().host).toBe("https://api.example.test");
  });

  it("seed a default backend with no key at all", () => {
    vi.stubEnv("VITE_SESSION_API_KEY", "");

    expect(makeDefaultLocalBackend()).toMatchObject({
      id: "default-local",
      kind: "local",
      apiKey: "",
    });
  });
});

describe("where a signed-out visitor is sent", () => {
  it("remembers the page that was asked for", () => {
    expect(loginRedirectTarget("/projects", "?x=1")).toBe(
      "/login?next=%2Fprojects%3Fx%3D1",
    );
  });

  it("does not remember the home page or the login page itself", () => {
    expect(loginRedirectTarget("/", "")).toBe("/login");
    expect(loginRedirectTarget("/login", "?next=/a")).toBe("/login");
  });

  it.each([
    ["/projects/3", "/projects/3"],
    ["/conversations/abc?x=1", "/conversations/abc?x=1"],
    [null, "/"],
    ["", "/"],
    ["//evil.example/path", "/"],
    ["https://evil.example", "/"],
    ["javascript:alert(1)", "/"],
    ["/login?next=/x", "/"],
  ])("returns %s to %s", (next, expected) => {
    expect(safeReturnPath(next)).toBe(expected);
  });
});
