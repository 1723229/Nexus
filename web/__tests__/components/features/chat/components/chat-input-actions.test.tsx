import { fireEvent, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderWithProviders } from "test-utils";
import { __resetActiveStoreForTests } from "#/api/backend-registry/active-store";
import { I18nKey } from "#/i18n/declaration";
import { useConversationStateStore } from "#/stores/conversation-state-store";
import { ExecutionStatus } from "#/types/agent-server/core/base/common";
import { waitFor } from "@testing-library/react";
import { interruptConversation } from "#/hooks/mutation/conversation-mutation-utils";

const useActiveConversationMock = vi.fn<
  () => {
    data:
      | {
          conversation_id: string;
          agent_kind?: "nexus" | "acp";
          llm_model: string | null;
        }
      | undefined;
  }
>(() => ({ data: undefined }));

vi.mock("#/components/features/controls/agent-status", () => ({
  AgentStatus: ({ compact }: { compact?: boolean }) => (
    <div data-testid="agent-status-stub" data-compact={String(!!compact)} />
  ),
}));

vi.mock("#/hooks/query/use-active-conversation", () => ({
  useActiveConversation: () => useActiveConversationMock(),
}));

vi.mock("#/hooks/mutation/conversation-mutation-utils", () => ({
  interruptConversation: vi.fn().mockResolvedValue(undefined),
  pauseConversation: vi.fn(),
  resumeConversation: vi.fn(),
  updateConversationExecutionStatusInCache: vi.fn(),
  invalidateConversationQueries: vi.fn(),
}));

import { ChatInputActions } from "#/components/features/chat/components/chat-input-actions";

describe("ChatInputActions", () => {
  afterEach(() => {
    window.localStorage.clear();
    __resetActiveStoreForTests();
    useActiveConversationMock.mockReset();
    useActiveConversationMock.mockReturnValue({ data: undefined });
    useConversationStateStore.getState().reset();
  });

  it("offers no agent profile switch in the + menu", () => {
    renderWithProviders(<ChatInputActions disabled={false} />, {
      navigation: { conversationId: null },
    });

    fireEvent.click(screen.getByTestId("chat-plus-button"));

    expect(screen.getByTestId("tools-context-menu")).toBeInTheDocument();
    expect(
      screen.queryByTestId("switch-agent-profile-button"),
    ).not.toBeInTheDocument();
  });

  it("keeps executor and model configuration out of a conversation composer", () => {
    useActiveConversationMock.mockReturnValue({
      data: {
        conversation_id: "test-conversation-id",
        agent_kind: "acp",
        llm_model: "claude-sonnet-4-6",
      },
    });

    renderWithProviders(<ChatInputActions disabled={false} />, {
      navigation: { conversationId: "test-conversation-id" },
    });

    expect(
      screen.queryByTestId("chat-input-llm-model"),
    ).not.toBeInTheDocument();
    expect(screen.queryByText("claude-sonnet-4-6")).not.toBeInTheDocument();
  });

  it("gives the icon-only send button an accessible name", () => {
    renderWithProviders(<ChatInputActions disabled={false} />);

    expect(
      screen.getByRole("button", {
        name: I18nKey.CHAT_INTERFACE$TOOLTIP_SEND_MESSAGE,
      }),
    ).toHaveAttribute("data-testid", "submit-button");
  });

  it("interrupts the current run from the empty composer primary button", async () => {
    const conversationId = "running-conversation";
    useConversationStateStore
      .getState()
      .setExecutionStatus(conversationId, ExecutionStatus.RUNNING);
    renderWithProviders(
      <ChatInputActions disabled={false} canSubmit={false} />,
      { navigation: { conversationId } },
    );
    expect(screen.queryByTestId("submit-button")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: I18nKey.BUTTON$STOP }));
    await waitFor(() =>
      expect(interruptConversation).toHaveBeenCalledWith(conversationId),
    );
  });

  it("retains the same primary stop control while a follow-up is ready", async () => {
    const conversationId = "running-conversation";
    useConversationStateStore
      .getState()
      .setExecutionStatus(conversationId, ExecutionStatus.RUNNING);
    const send = vi.fn();
    const { rerender } = renderWithProviders(
      <ChatInputActions
        disabled={false}
        canSubmit={false}
        handleSubmit={send}
      />,
      { navigation: { conversationId } },
    );
    const stop = screen.getByTestId("stop-button");
    expect(screen.getByTestId("stop-glyph")).toBeVisible();
    rerender(
      <ChatInputActions disabled={false} canSubmit handleSubmit={send} />,
    );
    expect(screen.getByTestId("stop-button")).toBe(stop);
    fireEvent.click(screen.getByTestId("submit-button"));
    expect(send).toHaveBeenCalledOnce();
    fireEvent.click(stop);
    await waitFor(() =>
      expect(interruptConversation).toHaveBeenCalledWith(conversationId),
    );
  });
});
