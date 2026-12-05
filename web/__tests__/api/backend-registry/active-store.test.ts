import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  __resetActiveStoreForTests,
  getActiveBackend,
  getEffectiveLocalBackend,
  NO_BACKEND_ID,
  setActiveSelection,
  setRegisteredBackends,
  subscribeActiveBackend,
} from "#/api/backend-registry/active-store";
import { SEEDED_DEFAULT_BACKEND_ID } from "#/api/backend-registry/default-backend";
import { MAX_CONSECUTIVE_FAILURES } from "#/api/backend-registry/health-storage";
import {
  __resetHealthStoreForTests,
  recordBackendFailure,
} from "#/api/backend-registry/health-store";
import {
  ACTIVE_BACKEND_STORAGE_KEY,
  BACKENDS_STORAGE_KEY,
} from "#/api/backend-registry/storage";
import { BACKEND_QUERY_PARAM } from "#/api/backend-registry/url-selection";
import type { Backend } from "#/api/backend-registry/types";

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
  __resetHealthStoreForTests();
  __resetActiveStoreForTests();
});

afterEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
  vi.unstubAllEnvs();
  __resetHealthStoreForTests();
  __resetActiveStoreForTests();
});

const otherBackend: Backend = {
  id: "prod",
  name: "Production",
  host: "https://nexus.invalid",
  apiKey: "bearer-key",
  kind: "local",
};

const localBackend: Backend = {
  id: "local-1",
  name: "Local 1",
  host: "http://localhost:9000",
  apiKey: "k",
  kind: "local",
};

const secondLocalBackend: Backend = {
  id: "local-2",
  name: "Local 2",
  host: "http://localhost:9001",
  apiKey: "k2",
  kind: "local",
};

function markBackendUnhealthy(id: string): void {
  for (let i = 0; i < MAX_CONSECUTIVE_FAILURES; i += 1) {
    recordBackendFailure(id, new Error("connection failed"));
  }
}

describe("active-store", () => {
  it("seeds a keyless default backend at this site's origin when nothing else is known", () => {
    window.localStorage.clear();
    window.sessionStorage.clear();
    vi.stubEnv("VITE_SESSION_API_KEY", "");
    __resetActiveStoreForTests();

    const { backend } = getActiveBackend();
    expect(backend.id).not.toBe(NO_BACKEND_ID);
    expect(backend).toMatchObject({ kind: "local", apiKey: "" });
    expect(backend.host).toBe(window.location.origin);
  });

  it("seeds the registry with a default local backend when host and API key are available", () => {
    vi.stubEnv("VITE_BACKEND_BASE_URL", "http://localhost:9000");
    vi.stubEnv("VITE_SESSION_API_KEY", "session-key");
    __resetActiveStoreForTests();

    const { backend } = getActiveBackend();
    expect(backend.id).toBe(SEEDED_DEFAULT_BACKEND_ID);
    expect(backend.kind).toBe("local");
  });

  it("returns the registered backend matching the active selection", () => {
    setRegisteredBackends([otherBackend]);
    setActiveSelection({ backendId: otherBackend.id });

    const { backend } = getActiveBackend();
    expect(backend).toEqual(otherBackend);
  });

  it("falls back to the first local backend when the active selection points at a removed entry", () => {
    setRegisteredBackends([otherBackend, localBackend]);
    setActiveSelection({ backendId: otherBackend.id });
    setRegisteredBackends([localBackend]);

    expect(getActiveBackend().backend).toEqual(localBackend);
  });

  it("skips an unhealthy local backend in favor of a healthy one further down", () => {
    markBackendUnhealthy(localBackend.id);
    setRegisteredBackends([localBackend, secondLocalBackend]);
    setActiveSelection(null);

    expect(getActiveBackend().backend).toEqual(secondLocalBackend);
  });

  it("selects a single healthy local backend at the first registry position", () => {
    setRegisteredBackends([localBackend]);
    setActiveSelection(null);

    expect(getActiveBackend().backend).toEqual(localBackend);
  });

  it("falls back to the first registered backend when the registry has no local entry", () => {
    setRegisteredBackends([otherBackend]);
    setActiveSelection(null);

    expect(getActiveBackend().backend).toEqual(otherBackend);
  });

  it("uses the active local backend as the effective local backend", () => {
    setRegisteredBackends([localBackend, otherBackend]);
    setActiveSelection({ backendId: localBackend.id });

    expect(getEffectiveLocalBackend()).toEqual(localBackend);
  });

  it("keeps an explicit selection even when another healthy backend exists", () => {
    setRegisteredBackends([localBackend, otherBackend]);
    setActiveSelection({ backendId: otherBackend.id });

    const { backend } = getActiveBackend();
    expect(backend).toEqual(otherBackend);
  });

  it("notifies subscribers when selection changes", () => {
    const listener = vi.fn();
    const unsubscribe = subscribeActiveBackend(listener);

    setRegisteredBackends([otherBackend]);
    setActiveSelection({ backendId: otherBackend.id });

    expect(listener).toHaveBeenCalled();

    unsubscribe();
    listener.mockClear();
    setActiveSelection(null);
    expect(listener).not.toHaveBeenCalled();
  });
});

describe("backend pinned in the URL", () => {
  function seedRegistry(backends: Backend[], selection: string) {
    window.localStorage.setItem(BACKENDS_STORAGE_KEY, JSON.stringify(backends));
    window.localStorage.setItem(
      ACTIVE_BACKEND_STORAGE_KEY,
      JSON.stringify({ backendId: selection }),
    );
  }

  function bootAt(search: string) {
    window.history.replaceState({}, "", `/conversations/abc${search}`);
    __resetActiveStoreForTests();
  }

  afterEach(() => {
    window.history.replaceState({}, "", "/");
  });

  it("boots on the backend named in the URL instead of the stored one", () => {
    seedRegistry([localBackend, secondLocalBackend], localBackend.id);

    bootAt(`?${BACKEND_QUERY_PARAM}=${secondLocalBackend.id}`);

    expect(getActiveBackend().backend).toEqual(secondLocalBackend);
  });

  it("persists the pinned selection so later in-tab navigation keeps it", () => {
    seedRegistry([localBackend, secondLocalBackend], localBackend.id);

    bootAt(`?${BACKEND_QUERY_PARAM}=${secondLocalBackend.id}`);

    expect(
      JSON.parse(
        window.sessionStorage.getItem(ACTIVE_BACKEND_STORAGE_KEY) ?? "null",
      ),
    ).toEqual({ backendId: secondLocalBackend.id });
  });

  it("ignores a legacy org parameter in the URL", () => {
    seedRegistry([localBackend, otherBackend], localBackend.id);

    bootAt(`?${BACKEND_QUERY_PARAM}=${otherBackend.id}&org=org-9`);

    expect(getActiveBackend().backend).toEqual(otherBackend);
  });

  it("falls back to the stored selection when the URL names an unknown backend", () => {
    seedRegistry([localBackend, secondLocalBackend], secondLocalBackend.id);

    bootAt(`?${BACKEND_QUERY_PARAM}=removed-backend`);

    expect(getActiveBackend().backend).toEqual(secondLocalBackend);
  });

  it("prefers the URL over a tab-scoped sessionStorage selection", () => {
    seedRegistry([localBackend, secondLocalBackend], localBackend.id);
    window.sessionStorage.setItem(
      ACTIVE_BACKEND_STORAGE_KEY,
      JSON.stringify({ backendId: localBackend.id }),
    );

    bootAt(`?${BACKEND_QUERY_PARAM}=${secondLocalBackend.id}`);

    expect(getActiveBackend().backend).toEqual(secondLocalBackend);
  });
});
