import React from "react";
import { act, fireEvent, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithProviders } from "test-utils";
import { __resetActiveStoreForTests } from "#/api/backend-registry/active-store";
import { I18nKey } from "#/i18n/declaration";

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

  it("renders the model switcher inside a local ACP conversation", () => {
    useActiveConversationMock.mockReturnValue({
      data: {
        conversation_id: "test-conversation-id",
        agent_kind: "acp",
        llm_model: "claude-sonnet-4-6",
      },
    });

    renderWithProviders(
      <ChatInputActions disabled={false} hasStartedConversation />,
      {
        navigation: { conversationId: "test-conversation-id" },
      },
    );

    // ACP in a conversation live-switches the running model via ChatInputModel.
    expect(screen.getByTestId("chat-input-llm-model")).toBeInTheDocument();
  });

  it("gives the icon-only send button an accessible name", () => {
    renderWithProviders(<ChatInputActions disabled={false} />);

    expect(
      screen.getByRole("button", {
        name: I18nKey.CHAT_INTERFACE$TOOLTIP_SEND_MESSAGE,
      }),
    ).toHaveAttribute("data-testid", "submit-button");
  });
});

describe("ChatInputActions — More input actions overflow menu (#17925)", () => {
  // Nexus hydrates on `document`, so the trigger's stopPropagation()
  // cannot keep a real click away from document-level listeners, and the
  // browser drains React's microtask flush between listeners: the outside-click
  // listener sees the opening click only after the menu has mounted. RTL roots
  // React below `document` and dispatches synchronously, so capture the
  // document click listeners and deliver the trigger click to them afterwards,
  // as they would see it mid-dispatch: with its target and its composedPath().
  let documentClickListeners: EventListener[] = [];

  beforeEach(() => {
    documentClickListeners = [];
    const addEventListener = document.addEventListener.bind(document);
    vi.spyOn(document, "addEventListener").mockImplementation(
      (type, listener, options) => {
        if (type === "click" && typeof listener === "function") {
          documentClickListeners.push(listener);
        }
        addEventListener(type, listener, options);
      },
    );
    // Every measured element is wider than the row leaves room for, so the
    // model pill collapses into the overflow menu as it does at 320 px.
    vi.stubGlobal(
      "ResizeObserver",
      class {
        observe() {}

        unobserve() {}

        disconnect() {}
      },
    );
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue(
      DOMRect.fromRect({ x: 0, y: 600, width: 100, height: 24 }),
    );
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    window.localStorage.clear();
    __resetActiveStoreForTests();
  });

  const getTrigger = () =>
    screen.getByRole("button", { name: "CHAT_INTERFACE$MORE_INPUT_ACTIONS" });

  const clickTrigger = () => {
    const icon = getTrigger().querySelector("svg") ?? getTrigger();
    // An event has a path only while it is being dispatched, and a click that
    // is never dispatched has none, so record the path of the real click.
    let path: EventTarget[] = [];
    window.addEventListener(
      "click",
      (event) => {
        path = event.composedPath();
      },
      { capture: true, once: true },
    );
    fireEvent.click(icon);
    act(() => {
      const click = new MouseEvent("click", { bubbles: true });
      Object.defineProperty(click, "target", { value: icon });
      Object.defineProperty(click, "composedPath", { value: () => path });
      documentClickListeners.forEach((listener) => listener(click));
    });
  };

  it("stays open after the opening click reaches document listeners", () => {
    renderWithProviders(<ChatInputActions disabled={false} />);

    clickTrigger();

    expect(getTrigger()).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByTestId("chat-input-overflow-menu")).toBeInTheDocument();
    expect(screen.getByTestId("overflow-model-button")).toBeInTheDocument();
  });

  it("closes on a second trigger click and on a click outside", () => {
    renderWithProviders(<ChatInputActions disabled={false} />);

    clickTrigger();
    clickTrigger();

    expect(getTrigger()).toHaveAttribute("aria-expanded", "false");
    expect(
      screen.queryByTestId("chat-input-overflow-menu"),
    ).not.toBeInTheDocument();

    clickTrigger();
    fireEvent.click(document.body);

    expect(getTrigger()).toHaveAttribute("aria-expanded", "false");
    expect(
      screen.queryByTestId("chat-input-overflow-menu"),
    ).not.toBeInTheDocument();
  });

  it("closes on Escape and returns focus to the trigger", () => {
    renderWithProviders(<ChatInputActions disabled={false} />);

    clickTrigger();
    fireEvent.click(screen.getByTestId("overflow-model-button"));
    fireEvent.keyDown(document, { key: "Escape" });

    expect(getTrigger()).toHaveAttribute("aria-expanded", "false");
    expect(
      screen.queryByTestId("chat-input-overflow-menu"),
    ).not.toBeInTheDocument();
    expect(getTrigger()).toHaveFocus();

    clickTrigger();
    expect(
      screen.getByTestId("overflow-model-submenu").parentElement,
    ).not.toHaveClass("visible");
  });

  it("keeps the agent status control in a narrow conversation row", () => {
    renderWithProviders(<ChatInputActions disabled={false} />, {
      navigation: { conversationId: "test-conversation-id" },
    });

    expect(screen.getByTestId("agent-status-stub")).toHaveAttribute(
      "data-compact",
      "true",
    );
  });

  it("opens the Model submenu", () => {
    renderWithProviders(<ChatInputActions disabled={false} />);

    clickTrigger();
    fireEvent.click(screen.getByTestId("overflow-model-button"));

    const submenu = screen.getByTestId("overflow-model-submenu");
    expect(submenu.parentElement).toHaveClass("visible");
  });
});
