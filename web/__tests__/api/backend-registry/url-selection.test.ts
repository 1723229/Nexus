import { describe, expect, it } from "vitest";
import {
  BACKEND_QUERY_PARAM,
  readBackendSelectionFromUrl,
  withBackendSelectionParams,
} from "#/api/backend-registry/url-selection";
import type { Backend } from "#/api/backend-registry/types";

const localBackend: Backend = {
  id: "local-1",
  name: "Local 1",
  host: "http://localhost:9000",
  apiKey: "k",
  kind: "local",
};

const otherBackend: Backend = {
  id: "prod",
  name: "Production",
  host: "https://nexus.invalid",
  apiKey: "bearer-key",
  kind: "local",
};

const backends = [localBackend, otherBackend];

describe("withBackendSelectionParams", () => {
  it("pins the active backend id onto the path", () => {
    const path = withBackendSelectionParams("/conversations/abc", {
      backend: localBackend,
    });

    expect(path).toBe(`/conversations/abc?${BACKEND_QUERY_PARAM}=local-1`);
  });

  it("preserves query parameters already on the path", () => {
    const path = withBackendSelectionParams("/conversations/abc?tab=files", {
      backend: localBackend,
    });

    expect(path).toBe(
      `/conversations/abc?tab=files&${BACKEND_QUERY_PARAM}=local-1`,
    );
  });

  it("keeps a fragment after existing query parameters intact and after the query", () => {
    const path = withBackendSelectionParams(
      "/conversations/abc?tab=files#detail",
      { backend: localBackend },
    );

    expect(path).toBe(
      `/conversations/abc?tab=files&${BACKEND_QUERY_PARAM}=local-1#detail`,
    );
  });

  it("keeps a fragment on a path without query parameters after the query", () => {
    const path = withBackendSelectionParams("/conversations/abc#detail", {
      backend: localBackend,
    });

    expect(path).toBe(
      `/conversations/abc?${BACKEND_QUERY_PARAM}=local-1#detail`,
    );
  });

  it("does not treat a ? inside the fragment as a query separator", () => {
    const path = withBackendSelectionParams("/conversations/abc#detail?x=1", {
      backend: localBackend,
    });

    expect(path).toBe(
      `/conversations/abc?${BACKEND_QUERY_PARAM}=local-1#detail?x=1`,
    );
  });

  it("round-trips an empty fragment verbatim", () => {
    const path = withBackendSelectionParams("/conversations/abc#", {
      backend: localBackend,
    });

    expect(path).toBe(`/conversations/abc?${BACKEND_QUERY_PARAM}=local-1#`);
  });

  it("keeps query data that itself contains a ?", () => {
    const path = withBackendSelectionParams("/conversations/abc?next=/a?b=1", {
      backend: localBackend,
    });

    expect(path).toBe(
      `/conversations/abc?next=%2Fa%3Fb%3D1&${BACKEND_QUERY_PARAM}=local-1`,
    );
  });
});

describe("readBackendSelectionFromUrl", () => {
  it("reads a registered backend id", () => {
    expect(
      readBackendSelectionFromUrl(backends, `?${BACKEND_QUERY_PARAM}=local-1`),
    ).toEqual({ backendId: "local-1" });
  });

  it("ignores a legacy org parameter next to the backend id", () => {
    expect(
      readBackendSelectionFromUrl(
        backends,
        `?${BACKEND_QUERY_PARAM}=prod&org=org-7`,
      ),
    ).toEqual({ backendId: "prod" });
  });

  it("ignores a backend id that is not registered", () => {
    expect(
      readBackendSelectionFromUrl(backends, `?${BACKEND_QUERY_PARAM}=gone`),
    ).toBeNull();
  });

  it("ignores an empty or absent parameter", () => {
    expect(readBackendSelectionFromUrl(backends, "")).toBeNull();
    expect(readBackendSelectionFromUrl(backends, "?tab=files")).toBeNull();
    expect(
      readBackendSelectionFromUrl(backends, `?${BACKEND_QUERY_PARAM}=`),
    ).toBeNull();
  });
});
