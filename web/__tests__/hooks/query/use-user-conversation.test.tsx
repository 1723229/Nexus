import EventService from "#/api/event-service/event-service.api";
import { useConversationDisplayTitleState } from "#/hooks/use-conversation-display-title";
import { NavigationProvider } from "#/context/navigation-context";
import { useActiveConversation } from "#/hooks/query/use-active-conversation";
import { ExecutionStatus } from "#/types/agent-server/core/base/common";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import React from "react";
import { act, renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import AgentServerConversationService from "#/api/conversation-service/agent-server-conversation-service.api";
import {
  __resetActiveStoreForTests,
  setActiveSelection,
  setRegisteredBackends,
} from "#/api/backend-registry/active-store";
import { ActiveBackendProvider } from "#/contexts/active-backend-context";
import { useUserConversation } from "#/hooks/query/use-user-conversation";
import type { Backend } from "#/api/backend-registry/types";
import type { AppConversation } from "#/api/conversation-service/agent-server-conversation-service.types";

// Mock the underlying service the hook depends on (not the hook itself).
vi.mock(
  "#/api/conversation-service/agent-server-conversation-service.api",
  () => ({
    default: { batchGetAppConversations: vi.fn() },
  }),
);

vi.mock("#/api/event-service/event-service.api", () => ({
  default: { searchEvents: vi.fn(), getEventCount: vi.fn() },
}));

const localBackend: Backend = {
  id: "local-1",
  name: "Local 1",
  host: "http://localhost:8000",
  apiKey: "session-key",
  kind: "local",
};

const otherBackend: Backend = {
  id: "other-1",
  name: "Other",
  host: "http://localhost:9000",
  apiKey: "other-key",
  kind: "local",
};

const CONVERSATION_ID = "conv-1";

function makeConversation(id: string): AppConversation {
  return {
    id,
    created_by_user_id: null,
    selected_repository: null,
    selected_branch: null,
    git_provider: null,
    title: "Test",
    trigger: null,
    pr_number: [],
    llm_model: null,
    metrics: null,
    created_at: "2024-01-01T00:00:00Z",
    updated_at: "2024-01-01T00:00:00Z",
    execution_status: null,
    sandbox_status: null,
    conversation_url: "https://sandbox.example.com/api",
    session_api_key: null,
    sandbox_id: null,
    sub_conversation_ids: [],
  };
}

function makeWrapper(conversationId?: string) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return function Wrapper({ children }: { children: React.ReactNode }) {
    return (
      <QueryClientProvider client={queryClient}>
        <ActiveBackendProvider>
          <NavigationProvider
            value={{
              conversationId: conversationId ?? null,
              currentPath: `/conversations/${conversationId ?? ""}`,
              navigate: vi.fn(),
              isNavigating: false,
            }}
          >
            {children}
          </NavigationProvider>
        </ActiveBackendProvider>
      </QueryClientProvider>
    );
  };
}

beforeEach(() => {
  vi.mocked(EventService.getEventCount).mockReset().mockResolvedValue(120);
  vi.mocked(EventService.searchEvents)
    .mockReset()
    .mockResolvedValue({ items: [], next_page_id: null });
  window.localStorage.clear();
  __resetActiveStoreForTests();
  vi.mocked(
    AgentServerConversationService.batchGetAppConversations,
  ).mockReset();
  vi.mocked(
    AgentServerConversationService.batchGetAppConversations,
  ).mockResolvedValue([makeConversation(CONVERSATION_ID)]);
  setRegisteredBackends([localBackend, otherBackend]);
});

afterEach(() => {
  vi.useRealTimers();
  window.localStorage.clear();
  __resetActiveStoreForTests();
});

describe("useUserConversation — backend switch", () => {
  it("does not load the conversation id against a different backend after switching", async () => {
    // Arrange — the conversation is opened while one backend is active.
    setActiveSelection({ backendId: otherBackend.id });
    const { result } = renderHook(() => useUserConversation(CONVERSATION_ID), {
      wrapper: makeWrapper(),
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(
      AgentServerConversationService.batchGetAppConversations,
    ).toHaveBeenCalledTimes(1);

    // Act — switch to the other backend without leaving the conversation.
    setActiveSelection({ backendId: localBackend.id });

    // Assert — the id is foreign to the new backend, so the query is
    // disabled and never fetched against it (no second service call).
    await waitFor(() => expect(result.current.data).toBeUndefined());
    expect(
      AgentServerConversationService.batchGetAppConversations,
    ).toHaveBeenCalledTimes(1);
  });
});

describe("active conversation title freshness", () => {
  it("shares generated titles after completion", async () => {
    vi.useFakeTimers();
    setActiveSelection({ backendId: localBackend.id });
    const conversation = {
      ...makeConversation(CONVERSATION_ID),
      created_at: new Date().toISOString(),
      title: "Explain the startup flow",
      fallback_title: "Explain the startup flow",
      execution_status: ExecutionStatus.FINISHED,
    };
    const fetchConversation = vi.mocked(
      AgentServerConversationService.batchGetAppConversations,
    );
    fetchConversation
      .mockResolvedValueOnce([conversation])
      .mockResolvedValue([
        { ...conversation, title: "Startup explained", fallback_title: null },
      ]);
    const { result } = renderHook(
      () => ({
        conversation: useActiveConversation(),
        getTitle: useConversationDisplayTitleState(),
      }),
      { wrapper: makeWrapper(CONVERSATION_ID) },
    );
    await act(async () => vi.advanceTimersByTimeAsync(10));
    expect(result.current.conversation.data?.title).toBe(
      "Explain the startup flow",
    );
    expect(fetchConversation).toHaveBeenCalledTimes(1);
    await act(async () => vi.advanceTimersByTimeAsync(3100));
    expect(result.current.conversation.data?.title).toBe("Startup explained");
    expect(result.current.getTitle(CONVERSATION_ID).title).toBe(
      "Startup explained",
    );
    expect(fetchConversation).toHaveBeenCalledTimes(2);
    await act(async () => vi.advanceTimersByTimeAsync(10000));
    expect(fetchConversation).toHaveBeenCalledTimes(2);
  });

  it("returns to slow polling when title generation stays unavailable", async () => {
    vi.useFakeTimers();
    setActiveSelection({ backendId: localBackend.id });
    const conversation = {
      ...makeConversation(CONVERSATION_ID),
      created_at: new Date(Date.now() - 55000).toISOString(),
      title: null,
      execution_status: ExecutionStatus.FINISHED,
    };
    const fetchConversation = vi.mocked(
      AgentServerConversationService.batchGetAppConversations,
    );
    fetchConversation.mockResolvedValue([conversation]);
    renderHook(() => useActiveConversation(), {
      wrapper: makeWrapper(CONVERSATION_ID),
    });
    await act(async () => vi.advanceTimersByTimeAsync(10000));
    expect(fetchConversation).toHaveBeenCalledTimes(3);
    await act(async () => vi.advanceTimersByTimeAsync(10000));
    expect(fetchConversation).toHaveBeenCalledTimes(3);
  });
});
