import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import React from "react";
import { act, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import AgentServerConversationService from "#/api/conversation-service/agent-server-conversation-service.api";
import {
  __resetActiveStoreForTests,
  setActiveSelection,
  setRegisteredBackends,
} from "#/api/backend-registry/active-store";
import { ActiveBackendProvider } from "#/contexts/active-backend-context";
import { NavigationProvider } from "#/context/navigation-context";
import ConversationView from "#/routes/conversation";
import type { Backend } from "#/api/backend-registry/types";
import type { AppConversation } from "#/api/conversation-service/agent-server-conversation-service.types";
import { useOptimisticUserMessageStore } from "#/stores/optimistic-user-message-store";
import { useConversationStore } from "#/stores/conversation-store";
import { useErrorMessageStore } from "#/stores/error-message-store";
import { displayErrorToast } from "#/utils/custom-toast-handlers";

// Mock the underlying service the conversation queries depend on.
vi.mock(
  "#/api/conversation-service/agent-server-conversation-service.api",
  () => ({
    default: { batchGetAppConversations: vi.fn(), ensureRuntime: vi.fn() },
  }),
);

// Stub the heavy presentational subtree so the test focuses on the route's
// own behaviour, not the conversation UI.
vi.mock(
  "#/components/features/conversation/conversation-main/conversation-main",
  () => ({
    ConversationMain: () => <div data-testid="conversation-main" />,
  }),
);
vi.mock(
  "#/components/features/conversation/conversation-main/conversation-mobile-panel-page",
  () => ({
    ConversationMobilePanelPage: () => <div data-testid="conversation-panel" />,
  }),
);
vi.mock("#/wrapper/event-handler", () => ({
  EventHandler: ({ children }: { children: React.ReactNode }) => (
    <>{children}</>
  ),
}));
vi.mock("#/contexts/websocket-provider-wrapper", () => ({
  WebSocketProviderWrapper: ({ children }: { children: React.ReactNode }) => (
    <>{children}</>
  ),
}));
vi.mock("#/hooks/query/use-is-authed", () => ({
  useIsAuthed: () => ({ data: true }),
}));
vi.mock("#/utils/custom-toast-handlers", async (importOriginal) => ({
  ...(await importOriginal<typeof import("#/utils/custom-toast-handlers")>()),
  displayErrorToast: vi.fn(),
}));

const localBackend: Backend = {
  id: "local-1",
  name: "Local 1",
  host: "http://localhost:8000",
  apiKey: "",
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
    conversation_url: "http://localhost:8000/api/conversations/conv-1",
    session_api_key: null,
    sandbox_id: null,
    sub_conversation_ids: [],
  };
}

// Shared by `conversationTree` so a `rerender` keeps the same cache; each
// `renderConversation` starts a fresh one, like a real remount.
let queryClient: QueryClient;

function newQueryClient() {
  return new QueryClient({
    defaultOptions: { queries: { retry: false, retryDelay: 1 } },
  });
}

function conversationTree(conversationId: string) {
  return (
    <MemoryRouter initialEntries={[`/conversations/${conversationId}`]}>
      <QueryClientProvider client={queryClient}>
        <ActiveBackendProvider>
          <NavigationProvider
            value={{
              currentPath: `/conversations/${conversationId}`,
              conversationId,
              isNavigating: false,
              navigate: vi.fn(),
            }}
          >
            <ConversationView />
          </NavigationProvider>
        </ActiveBackendProvider>
      </QueryClientProvider>
    </MemoryRouter>
  );
}

function renderConversation() {
  queryClient = newQueryClient();
  return render(conversationTree(CONVERSATION_ID));
}

// Render the route inside a router so the redirect lands on an observable
// destination.
function renderConversationRoute(conversationId: string) {
  return render(
    <MemoryRouter initialEntries={[`/conversations/${conversationId}`]}>
      <QueryClientProvider client={newQueryClient()}>
        <ActiveBackendProvider>
          <NavigationProvider
            value={{
              currentPath: `/conversations/${conversationId}`,
              conversationId,
              isNavigating: false,
              navigate: vi.fn(),
            }}
          >
            <Routes>
              <Route
                path="/conversations/:conversationId"
                element={<ConversationView />}
              />
              <Route
                path="/conversations"
                element={<div data-testid="conversations-home" />}
              />
            </Routes>
          </NavigationProvider>
        </ActiveBackendProvider>
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  useOptimisticUserMessageStore.getState().clearPendingMessages();
  window.localStorage.clear();
  __resetActiveStoreForTests();
  vi.mocked(displayErrorToast).mockReset();
  vi.mocked(
    AgentServerConversationService.batchGetAppConversations,
  ).mockReset();
  vi.mocked(
    AgentServerConversationService.batchGetAppConversations,
  ).mockResolvedValue([makeConversation(CONVERSATION_ID)]);
  setRegisteredBackends([localBackend]);
  setActiveSelection({ backendId: localBackend.id });
});

afterEach(() => {
  vi.useRealTimers();
  window.localStorage.clear();
  __resetActiveStoreForTests();
});

describe("managed conversation workspace", () => {
  it("waits for the platform and retries a failed open before mounting the conversation", async () => {
    const open = vi.mocked(AgentServerConversationService.ensureRuntime);
    try {
      open.mockRejectedValueOnce(new Error("engine unavailable"));
      vi.mocked(
        AgentServerConversationService.batchGetAppConversations,
      ).mockResolvedValue([
        { ...makeConversation(CONVERSATION_ID), runtime_managed: true },
      ]);
      renderConversation();
      await screen.findByRole("alert");
      expect(screen.queryByTestId("conversation-main")).toBeNull();
      open.mockResolvedValueOnce(undefined);
      await act(async () => screen.getByRole("button").click());
      await screen.findByTestId("conversation-main");
      expect(open).toHaveBeenCalledTimes(2);
      expect(open).toHaveBeenCalledWith(CONVERSATION_ID);
    } finally {
      open.mockReset();
    }
  });
});

describe("conversation route — a conversation that cannot be found", () => {
  it("reports it as missing and returns to the conversation list", async () => {
    vi.mocked(
      AgentServerConversationService.batchGetAppConversations,
    ).mockResolvedValue([null]);

    renderConversationRoute(CONVERSATION_ID);

    expect(await screen.findByTestId("conversations-home")).toBeInTheDocument();
    expect(displayErrorToast).toHaveBeenCalledTimes(1);
  });

  it("reports a missing conversation once even if the route re-renders before the redirect lands", async () => {
    // The route stays mounted after it navigates away, as it does when
    // something it reads (the router, the translation function) changes
    // identity between the toast and the redirect. A second toast throws so a
    // regression fails here instead of looping toast -> redirect -> toast.
    vi.mocked(
      AgentServerConversationService.batchGetAppConversations,
    ).mockResolvedValue([null]);
    vi.mocked(displayErrorToast)
      .mockImplementationOnce(() => {})
      .mockImplementation(() => {
        throw new Error("the missing conversation was reported twice");
      });

    const { rerender } = renderConversation();
    await waitFor(() => expect(displayErrorToast).toHaveBeenCalledTimes(1));
    rerender(conversationTree(CONVERSATION_ID));
    await new Promise((resolve) => setTimeout(resolve, 50));

    expect(displayErrorToast).toHaveBeenCalledTimes(1);
  });
});
