import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useAcpAuthStatus } from "#/hooks/query/use-acp-auth-status";

const status = vi.hoisted(() => vi.fn());
vi.mock("#/api/model-service/model-service.api", () => ({
  default: { status: (...args: unknown[]) => status(...args) },
  ADAPTER_SECRETS: {},
}));

function adapter(agentKind: string, source: "personal" | "default" | "none") {
  return {
    agent_kind: agentKind,
    source,
    base_url: null,
    model: null,
    models: [],
    subscription: false,
    unreadable: false,
  };
}

function renderStatus(
  providerKey: string | null,
  options?: { enabled?: boolean },
) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return renderHook(() => useAcpAuthStatus(providerKey, options), {
    wrapper: ({ children }: { children: React.ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  });
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("useAcpAuthStatus", () => {
  it("reports authenticated when the account has its own key", async () => {
    status.mockResolvedValue([
      adapter("claude-code", "personal"),
      adapter("codex", "none"),
    ]);

    const { result } = renderStatus("claude-code");

    await waitFor(() => expect(result.current.status).toBe("authenticated"));
    expect(status).toHaveBeenCalledTimes(1);
  });

  it("reports authenticated when the platform default covers the adapter", async () => {
    status.mockResolvedValue([adapter("codex", "default")]);

    const { result } = renderStatus("codex");

    await waitFor(() => expect(result.current.status).toBe("authenticated"));
  });

  it("reports unauthenticated when neither a personal key nor a default exists", async () => {
    status.mockResolvedValue([
      adapter("claude-code", "personal"),
      adapter("codex", "none"),
    ]);

    const { result } = renderStatus("codex");

    await waitFor(() => expect(result.current.status).toBe("unauthenticated"));
  });

  it("stays unknown for an adapter the API does not list", async () => {
    status.mockResolvedValue([adapter("claude-code", "personal")]);

    const { result } = renderStatus("gemini-cli");

    await waitFor(() => expect(result.current.isChecking).toBe(false));
    expect(result.current.status).toBe("unknown");
  });

  it("stays unknown when the status call fails", async () => {
    status.mockRejectedValue(new Error("network down"));

    const { result } = renderStatus("claude-code");

    await waitFor(() => expect(status).toHaveBeenCalled());
    await waitFor(() => expect(result.current.isChecking).toBe(false));
    expect(result.current.status).toBe("unknown");
  });

  it("reports checking only while the first lookup is in flight", async () => {
    let resolveStatus!: (value: unknown) => void;
    status.mockReturnValue(
      new Promise((resolve) => {
        resolveStatus = resolve;
      }),
    );

    const { result } = renderStatus("claude-code");

    expect(result.current.isChecking).toBe(true);
    expect(result.current.status).toBe("unknown");

    resolveStatus([adapter("claude-code", "personal")]);
    await waitFor(() => expect(result.current.status).toBe("authenticated"));
    expect(result.current.isChecking).toBe(false);
  });

  it("reports nothing while disabled or without a provider", async () => {
    status.mockResolvedValue([adapter("claude-code", "personal")]);

    const disabled = renderStatus("claude-code", { enabled: false });
    const noProvider = renderStatus(null);

    await Promise.resolve();
    expect(disabled.result.current).toEqual({
      status: "unknown",
      isChecking: false,
    });
    expect(noProvider.result.current).toEqual({
      status: "unknown",
      isChecking: false,
    });
  });
});
