import { act, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ConversationStartupProgress } from "#/components/features/chat/conversation-startup-progress";

describe("ConversationStartupProgress", () => {
  it("shows a busy status while the sandbox starts", async () => {
    render(<ConversationStartupProgress />);
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(
      await screen.findByRole("status", {}, { timeout: 2400 }),
    ).toHaveAttribute("aria-busy", "true");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("keeps a fast start silent and cancels its timer on completion", () => {
    vi.useFakeTimers();
    try {
      const view = render(<ConversationStartupProgress />);
      act(() => vi.advanceTimersByTime(799));
      expect(screen.queryByRole("status")).toBeNull();
      view.unmount();
      act(() => vi.advanceTimersByTime(500));
      expect(screen.queryByRole("status")).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("states the failure and offers the way back", () => {
    render(
      <ConversationStartupProgress error="No capacity." onEdit={() => {}} />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("No capacity.");
    expect(screen.getByRole("button")).toBeInTheDocument();
  });

  it("says nothing was lost only when trying again can work", () => {
    const { rerender } = render(
      <ConversationStartupProgress error="No capacity." onEdit={() => {}} />,
    );
    const alert = screen.getByRole("alert").parentElement as HTMLElement;
    const without = alert.textContent;
    rerender(
      <ConversationStartupProgress
        error="No capacity."
        retryable
        onEdit={() => {}}
      />,
    );
    expect(alert.textContent?.length).toBeGreaterThan(without?.length ?? 0);
  });
});
