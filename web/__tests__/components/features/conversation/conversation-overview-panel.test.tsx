import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { ConversationOverviewPanel } from "#/components/features/conversation/conversation-overview-panel";
import { NavigationProvider } from "#/context/navigation-context";

vi.mock("#/hooks/use-conversation-id", () => ({
  useConversationId: () => ({ conversationId: "conv-1" }),
}));

vi.mock("#/hooks/query/use-active-conversation", () => ({
  useActiveConversation: () => ({
    data: {
      id: "conv-1",
      selected_workspace: "/workspace/project/demo",
      llm_model: "nexus/test-model",
    },
  }),
}));

vi.mock("#/api/conversation-metadata-store", () => ({
  getStoredConversationMetadata: () => ({
    selected_workspace: "/workspace/project/demo",
  }),
}));

function renderPanel() {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <NavigationProvider
        value={{
          currentPath: "/conversations/conv-1",
          conversationId: "conv-1",
          isNavigating: false,
          navigate: vi.fn(),
        }}
      >
        <ConversationOverviewPanel />
      </NavigationProvider>
    </QueryClientProvider>,
  );
}

describe("ConversationOverviewPanel", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  it("renders the workspace row and nothing about git", () => {
    renderPanel();

    expect(
      screen.getByTestId("conversation-overview-panel"),
    ).toBeInTheDocument();
    expect(
      screen.getByTestId("conversation-overview-workspace"),
    ).toBeInTheDocument();
    expect(
      screen.queryByTestId("conversation-overview-diffs"),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByTestId("conversation-overview-git-block"),
    ).not.toBeInTheDocument();
  });

  it("closes the overflow menu with Escape and returns focus to its trigger", async () => {
    const user = userEvent.setup();
    renderPanel();
    const trigger = screen.getByTestId("conversation-overview-ellipsis");

    await user.click(trigger);
    screen.getByTestId("conversation-overview-menu-pin-workspace").focus();
    await user.keyboard("{Escape}");

    expect(
      screen.queryByTestId("conversation-overview-context-menu"),
    ).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });

  it("offers only the workspace row and lets users unpin it", async () => {
    const user = userEvent.setup();
    renderPanel();

    await user.click(screen.getByTestId("conversation-overview-ellipsis"));
    expect(
      screen.getByTestId("conversation-overview-menu-pin-workspace"),
    ).toHaveAttribute("aria-pressed", "true");
    expect(
      screen.queryByTestId("conversation-overview-menu-pin-git"),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByTestId("conversation-overview-menu-pin-git-changes"),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByTestId("conversation-overview-menu-pin-git-commits"),
    ).not.toBeInTheDocument();

    await user.click(
      screen.getByTestId("conversation-overview-menu-pin-workspace"),
    );
    expect(
      screen.queryByTestId("conversation-overview-workspace"),
    ).not.toBeInTheDocument();
    expect(
      screen.getByTestId("conversation-overview-menu-pin-workspace"),
    ).toHaveAttribute("aria-pressed", "false");
  });
});
