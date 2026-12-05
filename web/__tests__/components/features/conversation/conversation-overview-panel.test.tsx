import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { ConversationOverviewPanel } from "#/components/features/conversation/conversation-overview-panel";
import { NavigationProvider } from "#/context/navigation-context";

const navigateToCommits = vi.fn();

vi.mock("#/hooks/use-conversation-id", () => ({
  useConversationId: () => ({ conversationId: "conv-1" }),
}));

vi.mock("#/hooks/use-conversation-overview-git-diff-stats", () => ({
  useConversationOverviewGitDiffStats: () => ({
    additions: 4161,
    deletions: 1824,
    changeCount: 3,
    isLoading: false,
    isError: false,
  }),
}));

vi.mock("#/hooks/use-select-conversation-tab", () => ({
  useSelectConversationTab: () => ({
    navigateToTab: vi.fn(),
    navigateToChanges: vi.fn(),
    navigateToCommits,
  }),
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
    <NavigationProvider
      value={{
        currentPath: "/conversations/conv-1",
        conversationId: "conv-1",
        isNavigating: false,
        navigate: vi.fn(),
      }}
    >
      <ConversationOverviewPanel />
    </NavigationProvider>,
  );
}

describe("ConversationOverviewPanel", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  it("renders workspace and git changes but no Issues row", () => {
    renderPanel();

    expect(
      screen.getByTestId("conversation-overview-panel"),
    ).toBeInTheDocument();
    expect(
      screen.getByTestId("conversation-overview-workspace"),
    ).toBeInTheDocument();
    expect(
      screen.queryByTestId("conversation-overview-git-title"),
    ).not.toBeInTheDocument();
    expect(
      screen.getByTestId("conversation-overview-diffs"),
    ).toBeInTheDocument();
    expect(
      screen.queryByTestId("conversation-overview-issues"),
    ).not.toBeInTheDocument();
  });

  it("closes the overflow menu with Escape and returns focus to its trigger", async () => {
    const user = userEvent.setup();
    renderPanel();
    const trigger = screen.getByTestId("conversation-overview-ellipsis");

    await user.click(trigger);
    screen.getByTestId("conversation-overview-menu-pin-git").focus();
    await user.keyboard("{Escape}");

    expect(
      screen.queryByTestId("conversation-overview-context-menu"),
    ).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });

  it("lets users pin and unpin git changes from the overflow menu", async () => {
    const user = userEvent.setup();
    renderPanel();

    expect(
      screen.getByTestId("conversation-overview-diffs"),
    ).toBeInTheDocument();

    await user.click(screen.getByTestId("conversation-overview-ellipsis"));
    expect(
      screen.getByTestId("conversation-overview-context-menu"),
    ).toBeInTheDocument();
    expect(
      screen.getByTestId("conversation-overview-menu-divider-git"),
    ).toBeInTheDocument();
    expect(
      screen.getByTestId("conversation-overview-menu-pin-git-changes"),
    ).toHaveAttribute("aria-pressed", "true");

    await user.click(
      screen.getByTestId("conversation-overview-menu-pin-git-changes"),
    );

    expect(
      screen.queryByTestId("conversation-overview-diffs"),
    ).not.toBeInTheDocument();
    expect(
      screen.getByTestId("conversation-overview-menu-pin-git-changes"),
    ).toHaveAttribute("aria-pressed", "false");

    await user.click(
      screen.getByTestId("conversation-overview-menu-pin-git-changes"),
    );

    expect(
      screen.getByTestId("conversation-overview-diffs"),
    ).toBeInTheDocument();
    expect(
      screen.getByTestId("conversation-overview-menu-pin-git-changes"),
    ).toHaveAttribute("aria-pressed", "true");
  });

  it("offers only Changes and Commits as git parts and lets users unpin the git section", async () => {
    const user = userEvent.setup();
    renderPanel();

    expect(
      screen.getByTestId("conversation-overview-git-block"),
    ).toBeInTheDocument();

    await user.click(screen.getByTestId("conversation-overview-ellipsis"));
    expect(
      screen.getByTestId("conversation-overview-menu-pin-git"),
    ).toHaveAttribute("aria-pressed", "true");
    expect(
      screen.getByTestId("conversation-overview-menu-pin-git-commits"),
    ).toBeInTheDocument();
    expect(
      screen.queryByTestId("conversation-overview-menu-pin-git-repository"),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByTestId("conversation-overview-menu-pin-git-branch"),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByTestId("conversation-overview-menu-pin-git-pull_requests"),
    ).not.toBeInTheDocument();

    await user.click(screen.getByTestId("conversation-overview-menu-pin-git"));
    expect(
      screen.queryByTestId("conversation-overview-git-block"),
    ).not.toBeInTheDocument();
    expect(
      screen.getByTestId("conversation-overview-menu-pin-git"),
    ).toHaveAttribute("aria-pressed", "false");
  });
});
