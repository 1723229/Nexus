import { act, renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useCreateConversation } from "#/hooks/mutation/use-create-conversation";
import { useSessionActivityStore } from "#/stores/session-activity-store";

const { create, send } = vi.hoisted(() => ({
  create: vi.fn(),
  send: vi.fn(),
}));

vi.mock("#/api/nexus-conversation/nexus-conversation.api", () => ({
  default: { create, send },
  getPreferredAgent: () => "claude-code",
  setPreferredAgent: vi.fn(),
}));

const wrapper = ({ children }: { children: React.ReactNode }) => {
  const client = new QueryClient({
    defaultOptions: { mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
};

const conversationIdOfKey = (key: string): string => {
  const parts = JSON.parse(key) as unknown[];
  return parts[1] as string;
};

describe("useCreateConversation session activity", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useSessionActivityStore.setState({ entries: {} });
  });

  it("tracks the start-up under the id it sends to the server", async () => {
    create.mockImplementation(async (input: { conversationId: string }) => ({
      id: input.conversationId,
      title: null,
      project_id: null,
    }));
    send.mockResolvedValue(undefined);

    const { result } = renderHook(
      () => useCreateConversation({ disableToast: true }),
      { wrapper },
    );
    await act(async () => {
      await result.current.mutateAsync({ query: "hello" });
    });

    expect(create).toHaveBeenCalledTimes(1);
    const sentId = create.mock.calls[0][0].conversationId as string;
    expect(sentId).toMatch(/^[0-9a-f-]{36}$/);
    expect(send).toHaveBeenCalledWith(sentId, "hello");

    const entries = useSessionActivityStore.getState().entries;
    const keys = Object.keys(entries);
    expect(keys).toHaveLength(1);
    expect(conversationIdOfKey(keys[0])).toBe(sentId);
    expect(entries[keys[0]]).toHaveLength(1);
    expect(entries[keys[0]][0]).toMatchObject({
      kind: "initialize",
      phase: "connecting",
      steps: ["READY"],
    });
  });

  it("shows the entry as pending while the server is still starting the sandbox", async () => {
    let release: (value: unknown) => void = () => {};
    create.mockImplementation(
      (input: { conversationId: string }) =>
        new Promise((resolve) => {
          release = () =>
            resolve({
              id: input.conversationId,
              title: null,
              project_id: null,
            });
        }),
    );

    const { result } = renderHook(
      () => useCreateConversation({ disableToast: true }),
      { wrapper },
    );
    act(() => {
      result.current.mutate({});
    });

    await waitFor(() => {
      const entries = Object.values(useSessionActivityStore.getState().entries);
      expect(entries).toHaveLength(1);
      expect(entries[0][0].phase).toBe("pending");
    });

    await act(async () => {
      release(undefined);
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    const [entry] = Object.values(
      useSessionActivityStore.getState().entries,
    )[0];
    expect(entry.phase).toBe("connecting");
  });

  it("drops the entry when the server refuses to start the conversation", async () => {
    create.mockRejectedValue(new Error("no capacity"));

    const { result } = renderHook(
      () => useCreateConversation({ disableToast: true }),
      { wrapper },
    );
    await act(async () => {
      await expect(
        result.current.mutateAsync({ query: "hello" }),
      ).rejects.toThrow("no capacity");
    });

    expect(send).not.toHaveBeenCalled();
    expect(useSessionActivityStore.getState().entries).toEqual({});
  });
});
