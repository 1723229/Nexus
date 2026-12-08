import type { ReactNode } from "react";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderWithProviders } from "test-utils";
import useMetricsStore from "#/stores/metrics-store";

const navigateToTabMock = vi.fn();

vi.mock("#/hooks/use-select-conversation-tab", () => ({
  useSelectConversationTab: () => ({
    navigateToTab: navigateToTabMock,
    selectTab: vi.fn(),
    isTabActive: vi.fn(),
    onTabChange: vi.fn(),
    selectedTab: null,
    isRightPanelShown: false,
  }),
}));

vi.mock("#/hooks/query/use-active-conversation", () => ({
  useActiveConversation: () => ({ data: { id: "current-chat" } }),
}));

vi.mock("#/hooks/query/use-conversation-metrics", () => ({
  useConversationMetrics: () => ({ data: undefined }),
}));

vi.mock("#/hooks/use-compact-context-action", () => ({
  useCompactContextAction: () => ({
    handleCompact: vi.fn(),
    isCompacting: false,
    isDisabled: false,
    description: "CONVERSATION$COMPACT_CONTEXT_DESCRIPTION",
  }),
}));

vi.mock("#/hooks/use-agent-state", () => ({
  useAgentState: () => ({ curAgentState: "awaiting_user_input" }),
}));

// HeroUI Tooltip only mounts content on real-DOM hover; surface it eagerly.
vi.mock("#/components/shared/buttons/styled-tooltip", () => ({
  StyledTooltip: ({
    content,
    children,
  }: {
    content: ReactNode;
    children: ReactNode;
  }) => (
    <>
      {children}
      <span data-testid="styled-tooltip-content">{content}</span>
    </>
  ),
}));

// eslint-disable-next-line import/first
import { ContextWindowMeter } from "#/components/features/chat/components/context-window-meter";

describe("ContextWindowMeter", () => {
  afterEach(() => {
    navigateToTabMock.mockClear();
    useMetricsStore.setState({
      cost: null,
      max_budget_per_task: null,
      usage: null,
      sourceConversationId: null,
    });
  });

  it("does not render when context window metrics are unavailable", () => {
    renderWithProviders(<ContextWindowMeter />);

    expect(
      screen.queryByTestId("context-window-meter"),
    ).not.toBeInTheDocument();
  });

  it("shows a Show Context tooltip on the ring", () => {
    useMetricsStore.setState({
      cost: null,
      max_budget_per_task: null,
      sourceConversationId: "current-chat",
      usage: {
        prompt_tokens: 0,
        completion_tokens: 0,
        cache_read_tokens: 0,
        cache_write_tokens: 0,
        context_window: 1_000_000,
        per_turn_token: 198_500,
      },
    });

    renderWithProviders(<ContextWindowMeter />);

    expect(screen.getByTestId("styled-tooltip-content")).toHaveTextContent(
      "CHAT_INTERFACE$SHOW_CONTEXT",
    );
  });

  // The trigger must share the actions-row icon-button hover fill. Its own
  // `--nx-interactive-hover` fill was both wrong for this surface (that token
  // is for 800 backgrounds; the composer is `--nx-surface`) and identical in
  // value to `--nx-border`, which the ring track used, so hovering erased the
  // track. `context-window-ring.test.tsx` asserts the resulting contrast.
  it("uses the shared chat-input icon button styling for its hover fill", () => {
    useMetricsStore.setState({
      cost: null,
      max_budget_per_task: null,
      sourceConversationId: "current-chat",
      usage: {
        prompt_tokens: 0,
        completion_tokens: 0,
        cache_read_tokens: 0,
        cache_write_tokens: 0,
        context_window: 1_000_000,
        per_turn_token: 198_500,
      },
    });

    renderWithProviders(<ContextWindowMeter />);

    const trigger = screen.getByTestId("context-window-meter");
    expect(trigger).toHaveClass("hover:bg-contrast/10");
    expect(trigger.className).not.toContain("--nx-interactive-hover");
  });

  it("opens a popover with current occupancy and accumulated counts", async () => {
    const user = userEvent.setup();
    useMetricsStore.setState({
      cost: null,
      max_budget_per_task: null,
      sourceConversationId: "current-chat",
      usage: {
        prompt_tokens: 12_345,
        completion_tokens: 654,
        cache_read_tokens: 0,
        cache_write_tokens: 0,
        context_window: 1_000_000,
        per_turn_token: 198_500,
      },
    });

    renderWithProviders(<ContextWindowMeter />);

    await user.click(screen.getByTestId("context-window-meter"));

    expect(
      screen.getByTestId("context-window-meter-popover"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("20%"),
    ).toBeInTheDocument();
    expect(screen.getByText("198.5K / 1M")).toBeInTheDocument();
    expect(screen.getByText("12,345")).toBeInTheDocument();
    expect(screen.getByText("654")).toBeInTheDocument();
    expect(
      screen.getByTestId("context-window-compact-button"),
    ).toHaveTextContent("CONVERSATION$COMPACT_CONTEXT");
    expect(screen.getByText("CONVERSATION$CONTEXT_WINDOW")).toBeInTheDocument();
  });

  it("closes the popover with Escape and returns focus to the meter", async () => {
    const user = userEvent.setup();
    useMetricsStore.setState({
      cost: null,
      max_budget_per_task: null,
      sourceConversationId: "current-chat",
      usage: {
        prompt_tokens: 0,
        completion_tokens: 0,
        cache_read_tokens: 0,
        cache_write_tokens: 0,
        context_window: 1_000_000,
        per_turn_token: 198_500,
      },
    });
    renderWithProviders(<ContextWindowMeter />);
    const trigger = screen.getByTestId("context-window-meter");

    await user.click(trigger);
    const compactButton = screen.getByTestId("context-window-compact-button");
    compactButton.focus();
    await user.keyboard("{Escape}");

    expect(
      screen.queryByTestId("context-window-meter-popover"),
    ).not.toBeInTheDocument();
    await waitFor(() => expect(trigger).toHaveFocus());
  });

  it("opens the Usage drawer from the popover meter", async () => {
    const user = userEvent.setup();
    useMetricsStore.setState({
      cost: 1.25,
      max_budget_per_task: null,
      sourceConversationId: "current-chat",
      usage: {
        prompt_tokens: 0,
        completion_tokens: 0,
        cache_read_tokens: 0,
        cache_write_tokens: 0,
        context_window: 1_000_000,
        per_turn_token: 198_500,
      },
    });

    renderWithProviders(<ContextWindowMeter />);

    await user.click(screen.getByTestId("context-window-meter"));
    await user.click(screen.getByTestId("context-window-meter-bar-button"));

    expect(navigateToTabMock).toHaveBeenCalledWith("usage");
  });
});
