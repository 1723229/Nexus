import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { ConversationClient } from "@nexus/client/clients";
import { __resetActiveStoreForTests } from "#/api/backend-registry/active-store";
import { buildHttpBaseUrl } from "#/utils/websocket-url";
import AgentServerConversationService from "#/api/conversation-service/agent-server-conversation-service.api";

const { mockCondenseConversation } = vi.hoisted(() => ({
  mockCondenseConversation: vi.fn(),
}));

vi.mock("@nexus/client/clients", async () => {
  const actual = await vi.importActual<typeof import("@nexus/client/clients")>(
    "@nexus/client/clients",
  );
  return {
    ...actual,
    ConversationClient: vi.fn(function ConversationClientMock() {
      return { condenseConversation: mockCondenseConversation };
    }),
  };
});

const RUNTIME_URL = "http://localhost:54928/api/conversations/conv-1";

describe("AgentServerConversationService.condenseConversation", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockCondenseConversation.mockReset().mockResolvedValue(undefined);
    window.localStorage.clear();
    __resetActiveStoreForTests();
  });

  afterEach(() => {
    window.localStorage.clear();
    __resetActiveStoreForTests();
  });

  it("uses the ConversationClient directly on the runtime URL", async () => {
    await AgentServerConversationService.condenseConversation(
      "conv-1",
      RUNTIME_URL,
      "sess-key",
    );

    expect(mockCondenseConversation).toHaveBeenCalledWith("conv-1");
    expect(ConversationClient).toHaveBeenCalledWith(
      expect.objectContaining({
        host: buildHttpBaseUrl(RUNTIME_URL),
        apiKey: "sess-key",
      }),
    );
  });
});
