import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ConversationStartupProgress } from "#/components/features/chat/conversation-startup-progress";

describe("ConversationStartupProgress", () => {
  it("immediately shows a busy status while the sandbox starts", () => {
    render(<ConversationStartupProgress />);
    expect(screen.getByRole("status")).toHaveAttribute("aria-busy", "true");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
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
