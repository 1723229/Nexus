import { useUpdateConversation } from "#/hooks/mutation/use-update-conversation";
import AgentServerConversationService from "#/api/conversation-service/agent-server-conversation-service.api";
import React from "react";
import { act, renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ActiveBackendProvider } from "#/contexts/active-backend-context";
import {
  setActiveSelection,
  setRegisteredBackends,
} from "#/api/backend-registry/active-store";
import { NavigationProvider } from "#/context/navigation-context";
import { useConversationDisplayTitleState } from "#/hooks/use-conversation-display-title";
import { CONVERSATION_QUERY_KEYS } from "#/hooks/query/query-keys";

let client: QueryClient;
let routeId: string;
const prompt = "Explain the startup flow";
const id = "12345-real";
const listKey = CONVERSATION_QUERY_KEYS.paginated(20, "local-1");
const detailKey = CONVERSATION_QUERY_KEYS.detail(id, "local-1");
const metadata = (title: string, updated_at = "2026-11-01T10:00:00Z") => ({
  id,
  title,
  updated_at,
});
function wrapper({ children }: { children: React.ReactNode }) {
  return (
    <QueryClientProvider client={client}>
      <ActiveBackendProvider>
        <NavigationProvider
          value={{
            conversationId: routeId,
            currentPath: `/conversations/${routeId}`,
            isNavigating: false,
            navigate: vi.fn(),
          }}
        >
          {children}
        </NavigationProvider>
      </ActiveBackendProvider>
    </QueryClientProvider>
  );
}
beforeEach(() => {
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  setRegisteredBackends([
    {
      id: "local-1",
      name: "Local",
      host: "https://example.test",
      apiKey: "",
      kind: "local",
    },
  ]);
  setActiveSelection({ backendId: "local-1" });
  routeId = id;
});
afterEach(() => {
  client.clear();
  setRegisteredBackends([]);
});

it("keeps a generated title in the sidebar after leaving the conversation and isolates backends", () => {
  client.setQueryData(detailKey, metadata("Startup explained"));
  routeId = "another-chat";
  const { result } = renderHook(
    () => useConversationDisplayTitleState()(id).title,
    {
      wrapper,
    },
  );
  expect(result.current).toBe("Startup explained");
  act(() => {
    setRegisteredBackends([
      {
        id: "local-1",
        name: "Local",
        host: "https://example.test",
        apiKey: "",
        kind: "local",
      },
      {
        id: "local-2",
        name: "Local 2",
        host: "https://example2.test",
        apiKey: "",
        kind: "local",
      },
    ]);
    setActiveSelection({ backendId: "local-2" });
  });
  expect(result.current).not.toBe("Startup explained");
  expect(result.current).not.toBe(prompt);
});

it("ends the shimmer at the shared deadline even if the server stops responding", () => {
  vi.useFakeTimers();
  routeId = id;
  client.setQueryData(detailKey, {
    ...metadata(prompt),
    title_generation: {
      status: "pending",
      title: prompt,
      deadline_at: new Date(Date.now() + 1000).toISOString(),
    },
  });
  const { result } = renderHook(() => useConversationDisplayTitleState()(id), {
    wrapper,
  });
  expect(result.current).toEqual({ title: "SIDEBAR$NEW_CHAT", pending: true });
  act(() => vi.advanceTimersByTime(1001));
  expect(result.current).toEqual({ title: prompt, pending: false });
  vi.useRealTimers();
});

it("shows a manual rename immediately and restores both titles if saving fails", async () => {
  routeId = id;
  const pending = {
    ...metadata(prompt),
    title_generation: {
      status: "pending",
      title: prompt,
      deadline_at: new Date(Date.now() + 8000).toISOString(),
    },
  };
  client.setQueryData(detailKey, pending);
  client.setQueryData(listKey, {
    pages: [{ items: [pending] }],
    pageParams: [undefined],
  });
  let rejectSave!: (error: Error) => void;
  const save = vi
    .spyOn(AgentServerConversationService, "updateConversationTitle")
    .mockImplementation(
      () =>
        new Promise((_resolve, reject) => {
          rejectSave = reject;
        }),
    );
  const { result } = renderHook(
    () => {
      const getTitle = useConversationDisplayTitleState();
      return { title: getTitle(id), rename: useUpdateConversation() };
    },
    { wrapper },
  );
  act(() =>
    result.current.rename.mutate({
      conversationId: id,
      newTitle: "My custom name",
    }),
  );
  await waitFor(() =>
    expect(result.current.title).toEqual({
      title: "My custom name",
      pending: false,
    }),
  );
  act(() => rejectSave(new Error("Save failed")));
  await waitFor(() => expect(result.current.title.pending).toBe(true));
  save.mockRestore();
});
