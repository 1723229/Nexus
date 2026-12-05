import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  ConversationOpening,
  OPENING_SLOW_AFTER_MS,
} from "#/components/features/conversation/conversation-opening";

describe("ConversationOpening", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("is a busy status that says what is happening and reassures", () => {
    render(<ConversationOpening />);
    const status = screen.getByRole("status");
    expect(status).toHaveAttribute("aria-busy", "true");
    expect(status.querySelectorAll("p")).toHaveLength(1);
  });

  it("changes its note only once the wait runs long", () => {
    render(<ConversationOpening />);
    const note = () =>
      screen.getByRole("status").querySelector("p")?.textContent;
    const first = note();

    act(() => {
      vi.advanceTimersByTime(OPENING_SLOW_AFTER_MS - 1);
    });
    expect(note()).toBe(first);

    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(note()).not.toBe(first);
  });

  it("stops its timer when it goes away", () => {
    const { unmount } = render(<ConversationOpening />);
    unmount();
    expect(vi.getTimerCount()).toBe(0);
  });
});
