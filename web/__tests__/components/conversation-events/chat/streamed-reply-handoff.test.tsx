import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithProviders } from "test-utils";
import { Messages } from "#/components/conversation-events/chat/messages";
import {
  ActionEvent,
  AgentEvent,
  MessageEvent,
} from "#/types/agent-server/core";
import type { FinishAction } from "#/types/agent-server/core/base/action";
import {
  ExecutionStatus,
  SecurityRisk,
} from "#/types/agent-server/core/base/common";
import {
  ReadAloudContext,
  VoiceCapabilitiesContext,
} from "#/components/features/chat/voice-provider";
import { StreamingDeltaEvent } from "#/types/agent-server/core/events/streaming-delta-event";
import { useConversationStateStore } from "#/stores/conversation-state-store";

const slot = (content: string, id = "item-1"): StreamingDeltaEvent => ({
  id,
  timestamp: "2026-06-12T12:00:00Z",
  source: "agent",
  kind: "StreamingDeltaEvent",
  content,
  reasoning_content: null,
});

// The durable message carries the slot's id and replaces it in place.
const finished = (text: string, id = "item-1"): MessageEvent => ({
  id,
  timestamp: "2026-06-12T12:00:00Z",
  source: "agent",
  llm_message: { role: "assistant", content: [{ type: "text", text }] },
  activated_skills: [],
  extended_content: [],
});

const finish = (
  message: string,
  id = "finish-2",
): ActionEvent<FinishAction> => ({
  id,
  timestamp: "2026-06-12T12:01:00Z",
  source: "agent",
  tool_name: "finish",
  tool_call_id: `call-${id}`,
  thought: [],
  thinking_blocks: [],
  tool_call: {
    id: `call-${id}`,
    type: "function",
    function: { name: "finish", arguments: "{}" },
  },
  llm_response_id: `response-${id}`,
  security_risk: SecurityRisk.UNKNOWN,
  action: { kind: "FinishAction", message },
});

const userMessage = (id: string): MessageEvent => ({
  ...finished("Please continue", id),
  source: "user",
  llm_message: {
    role: "user",
    content: [{ type: "text", text: "Please continue" }],
  },
});

const withVoice = (start = vi.fn()) => {
  const player = {
    playback: null,
    start,
    stop: vi.fn(),
    pause: vi.fn(),
    resume: vi.fn(),
  };
  return function renderTurn(events: AgentEvent[], hasOlderEvents = false) {
    return (
      <VoiceCapabilitiesContext.Provider value={{ tts: true }}>
        <ReadAloudContext.Provider value={player}>
          <Messages
            messages={events}
            allEvents={events}
            hasOlderEvents={hasOlderEvents}
          />
        </ReadAloudContext.Provider>
      </VoiceCapabilitiesContext.Provider>
    );
  };
};

describe("a streamed reply finishing", () => {
  let now = 0;
  let callbacks: Map<number, FrameRequestCallback>;
  const tick = (count: number) => {
    for (let i = 0; i < count; i += 1) {
      now += 16;
      const scheduled = [...callbacks.values()];
      callbacks.clear();
      act(() => scheduled.forEach((callback) => callback(now)));
    }
  };

  beforeEach(() => {
    now = 0;
    callbacks = new Map();
    let nextHandle = 1;
    vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
      const handle = nextHandle;
      nextHandle += 1;
      callbacks.set(handle, callback);
      return handle;
    });
    vi.stubGlobal("cancelAnimationFrame", (handle: number) => {
      callbacks.delete(handle);
    });
    vi.stubGlobal(
      "ResizeObserver",
      class {
        observe() {}
        disconnect() {}
      },
    );
    vi.spyOn(performance, "now").mockImplementation(() => now);
  });

  afterEach(() => {
    useConversationStateStore.getState().reset();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("shows the completed reply immediately while a live reveal is pending", () => {
    const text = `Hello${" world".repeat(30)}`;
    const { rerender } = renderWithProviders(
      <Messages messages={[slot("Hello")]} allEvents={[slot("Hello")]} />,
    );

    rerender(<Messages messages={[slot(text)]} allEvents={[slot(text)]} />);
    tick(2);
    const bubble = () => screen.getByTestId("agent-message");
    expect(bubble().textContent).not.toContain(text);

    rerender(
      <Messages messages={[finished(text)]} allEvents={[finished(text)]} />,
    );
    expect(bubble()).toHaveTextContent(text);
    expect(bubble().querySelector("[data-stream-word]")).toBeNull();
  });

  it("shows a message that was never streamed at once", () => {
    const text = `Hello${" world".repeat(30)}`;
    renderWithProviders(
      <Messages messages={[finished(text)]} allEvents={[finished(text)]} />,
    );
    expect(screen.getByTestId("agent-message")).toHaveTextContent(text);
  });

  it("shares one visible play and copy row for all text in a completed turn", async () => {
    const user = userEvent.setup();
    const start = vi.fn();
    const show = withVoice(start);
    renderWithProviders(
      show([
        userMessage("user-1"),
        finished("<think>Private reasoning</think>First part."),
        finish("<think>Final check</think>Final part."),
      ]),
    );

    const buttons = screen.getAllByTestId("read-aloud");
    expect(buttons).toHaveLength(1);
    const answer = buttons[0].closest("article")!;
    expect(answer).toHaveTextContent("Final part.");
    expect(answer).not.toHaveTextContent("Final check");
    const copy = within(answer).getByTestId("copy-to-clipboard");
    expect(copy).toBeVisible();
    expect(copy.parentElement).toContainElement(buttons[0]);
    await user.click(buttons[0]);
    expect(start).toHaveBeenCalledExactlyOnceWith(
      "finish-2",
      "First part.\n\nFinal part.",
    );
    await user.click(copy);
    expect(await navigator.clipboard.readText()).toBe(
      "First part.\n\nFinal part.",
    );
  });

  it("keeps the executor's final reasoning available after the stream is retired", async () => {
    const user = userEvent.setup();
    const show = withVoice();
    const last = {
      ...finish("I verified the result."),
      reasoning_content: "Checking the final result",
    };
    renderWithProviders(show([userMessage("user-1"), last]));
    await user.click(screen.getByTestId("event-group-toggle"));
    expect(screen.getByTestId("thinking-content")).toHaveTextContent(
      "Checking the final result",
    );
  });

  it("waits for the current turn to finish after an intermediate message becomes durable", () => {
    useConversationStateStore
      .getState()
      .setExecutionStatus("test-conversation-id", ExecutionStatus.RUNNING);
    const show = withVoice();
    const question = userMessage("user-1");
    const introduction = finished("I will check the result.");
    const ui = renderWithProviders(show([question, introduction]));
    expect(screen.queryByTestId("read-aloud")).toBeNull();
    ui.rerender(
      show([question, introduction, slot("Partial reply", "finish-2")]),
    );
    expect(screen.queryByTestId("read-aloud")).toBeNull();
    ui.rerender(show([question, introduction, finish("Final reply.")]));
    expect(screen.getAllByTestId("read-aloud")).toHaveLength(1);
  });

  it("keeps replies separate when history starts with the tail of an older turn", async () => {
    const user = userEvent.setup();
    const start = vi.fn();
    const show = withVoice(start);
    const secondTurn = [
      userMessage("user-2"),
      finished("Next reply.", "next-reply"),
      finish("", "next-finish"),
    ];
    const tail = finish("Tail of the first reply.");
    const ui = renderWithProviders(show([tail, ...secondTurn], true));
    const play = screen.getByTestId("read-aloud");
    await user.click(play);
    expect(start).toHaveBeenCalledExactlyOnceWith("next-reply", "Next reply.");

    ui.rerender(
      show([
        userMessage("user-1"),
        finished("Start of the first reply."),
        tail,
        ...secondTurn,
      ]),
    );
    const [firstReply] = screen.getAllByTestId("read-aloud");
    expect(screen.getAllByTestId("read-aloud")).toHaveLength(2);
    await user.click(firstReply);
    expect(start).toHaveBeenLastCalledWith(
      "finish-2",
      "Start of the first reply.\n\nTail of the first reply.",
    );
  });
});
