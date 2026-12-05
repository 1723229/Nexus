import { act, fireEvent, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithProviders } from "test-utils";
import { Messages } from "#/components/conversation-events/chat/messages";
import {
  ActionEvent,
  AgentEvent,
  MessageEvent,
} from "#/types/agent-server/core";
import type { FinishAction } from "#/types/agent-server/core/base/action";
import { SecurityRisk } from "#/types/agent-server/core/base/common";
import {
  ReadAloudContext,
  VoiceCapabilitiesContext,
} from "#/components/features/chat/voice-provider";
import { StreamingDeltaEvent } from "#/types/agent-server/core/events/streaming-delta-event";

const slot = (content: string): StreamingDeltaEvent => ({
  id: "item-1",
  timestamp: "2026-06-12T12:00:00Z",
  source: "agent",
  kind: "StreamingDeltaEvent",
  content,
  reasoning_content: null,
});

// The durable message carries the slot's id and replaces it in place.
const finished = (text: string): MessageEvent => ({
  id: "item-1",
  timestamp: "2026-06-12T12:00:00Z",
  source: "agent",
  llm_message: { role: "assistant", content: [{ type: "text", text }] },
  activated_skills: [],
  extended_content: [],
});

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
    vi.spyOn(performance, "now").mockImplementation(() => now);
  });

  afterEach(() => {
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

  it("offers playback below completed message and finish events without hovering", () => {
    const player = {
      playback: null,
      start: vi.fn(),
      stop: vi.fn(),
      pause: vi.fn(),
      resume: vi.fn(),
    };
    const show = (events: AgentEvent[]) => (
      <VoiceCapabilitiesContext.Provider value={{ tts: true }}>
        <ReadAloudContext.Provider value={player}>
          <Messages messages={events} allEvents={events} />
        </ReadAloudContext.Provider>
      </VoiceCapabilitiesContext.Provider>
    );
    const ui = renderWithProviders(show([slot("Partial reply")]));
    expect(screen.queryByTestId("read-aloud")).toBeNull();

    const finish: ActionEvent<FinishAction> = {
      id: "finish-2",
      timestamp: "2026-06-12T12:01:00Z",
      source: "agent",
      tool_name: "finish",
      tool_call_id: "call-2",
      thought: [],
      thinking_blocks: [],
      tool_call: {
        id: "call-2",
        type: "function",
        function: { name: "finish", arguments: "{}" },
      },
      llm_response_id: "response-2",
      security_risk: SecurityRisk.UNKNOWN,
      action: { kind: "FinishAction", message: "Finish reply" },
    };
    ui.rerender(show([finished("Completed reply"), finish]));
    const buttons = screen.getAllByTestId("read-aloud");
    expect(buttons).toHaveLength(2);
    for (const button of buttons) {
      const body = button.closest("article")!.querySelector("p")!;
      expect(
        body.compareDocumentPosition(button) & Node.DOCUMENT_POSITION_FOLLOWING,
      ).toBeTruthy();
      fireEvent.click(button);
    }
    expect(player.start.mock.calls).toEqual([
      ["item-1", "Completed reply"],
      ["finish-2", "Finish reply"],
    ]);
  });
});
