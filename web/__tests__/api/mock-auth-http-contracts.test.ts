import { beforeEach, describe, expect, it, vi } from "vitest";
import { http, HttpResponse } from "msw";

import { server } from "#/mocks/node";

const API_ORIGIN = "http://auth.test";

beforeEach(async () => {
  vi.resetModules();
  const { AUTH_HANDLERS } = await import("#/mocks/auth-handlers");
  server.resetHandlers(
    ...AUTH_HANDLERS,
    http.all("*", () => new HttpResponse(null, { status: 599 })),
  );
});

describe("mock authentication HTTP contracts", () => {
  it("acknowledges authentication", async () => {
    const response = await fetch(`${API_ORIGIN}/api/authenticate`, {
      method: "POST",
    });

    expect(response.status).toBe(200);
    await expect(response.json()).resolves.toEqual({
      message: "Authenticated",
    });
  });

  it("acknowledges logout with a JSON null body", async () => {
    const response = await fetch(`${API_ORIGIN}/api/logout`, {
      method: "POST",
    });

    expect(response.status).toBe(200);
    expect(response.headers.get("content-type")).toContain("application/json");
    await expect(response.json()).resolves.toBeNull();
  });
});
