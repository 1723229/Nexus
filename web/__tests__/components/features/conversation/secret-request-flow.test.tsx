import { beforeEach, expect, it, vi } from "vitest";
import { screen } from "@testing-library/react";
import { renderWithProviders, createUserMessageEvent } from "test-utils";
import { Messages } from "#/components/conversation-events/chat/messages";

vi.mock("#/hooks/query/use-active-conversation", () => ({
  useActiveConversation: () => ({ data: { id: "test-chat" } }),
}));
beforeEach(() => {
  localStorage.clear();
});
it("opens a transcript without restoring a retired credential collection form", async () => {
  localStorage.setItem(
    "nexus-pending-secret-requests",
    JSON.stringify({
      state: {
        requests: [
          { conversationId: "test-chat", toolCallId: "prior", name: "OLD_KEY" },
        ],
      },
      version: 0,
    }),
  );
  const event = createUserMessageEvent("hello");
  renderWithProviders(
    <Messages messages={[event]} allEvents={[event]} scrollParent={null} />,
  );
  expect(await screen.findByText("User message")).toBeInTheDocument();
  expect(screen.queryByTestId("secret-request-card")).not.toBeInTheDocument();
  expect(document.querySelector('input[type="password"]')).toBeNull();
});
