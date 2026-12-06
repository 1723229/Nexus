import { describe, expect, it } from "vitest";
import { screen } from "@testing-library/react";
import { renderWithProviders } from "test-utils";
import { ConversationCardPreview } from "#/components/features/conversation-panel/conversation-card/conversation-card-preview";
import { ExecutionStatus } from "#/types/agent-server/core/base/common";

const PREVIEW_TITLE = "Conversation 1";

describe("ConversationCardPreview", () => {
  it("renders free-form tags and skips reserved repo / branch / workspace keys", () => {
    renderWithProviders(
      <ConversationCardPreview
        title={PREVIEW_TITLE}
        tags={{
          git_provider: "github",
          repo_name: "org/repo",
          selected_branch: "main",
          archiveworkspacepath: "/workspace/project",
          owner: "alice",
          origin: "slack",
        }}
      />,
    );

    expect(
      screen.queryByTestId("conversation-card-tag-chip"),
    ).not.toBeInTheDocument();

    const rows = screen.getAllByTestId("conversation-card-preview-tag-row");
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveAttribute("data-tag-key", "origin");
    expect(rows[0]).toHaveTextContent("slack");
    expect(rows[1]).toHaveAttribute("data-tag-key", "owner");
    expect(rows[1]).toHaveTextContent("alice");
  });

  it("omits legacy profile identities from hover metadata", () => {
    renderWithProviders(
      <ConversationCardPreview
        title={PREVIEW_TITLE}
        tags={{
          agentprofileid: "private-profile",
          agentprofilerevision: "7",
          owner: "alice",
        }}
      />,
    );
    expect(screen.queryByText("private-profile")).not.toBeInTheDocument();
    expect(
      screen.getAllByTestId("conversation-card-preview-tag-row"),
    ).toHaveLength(1);
  });

  it("shows Directory from workspaceWorkingDir instead of a workspace tag", () => {
    renderWithProviders(
      <ConversationCardPreview
        title={PREVIEW_TITLE}
        workspaceWorkingDir="/workspace/project"
        tags={{ archiveworkspacepath: "/workspace/project", owner: "alice" }}
      />,
    );

    expect(screen.getByText("/workspace/project")).toBeInTheDocument();
    const rows = screen.getAllByTestId("conversation-card-preview-tag-row");
    expect(rows).toHaveLength(1);
    expect(rows[0]).toHaveAttribute("data-tag-key", "owner");
  });

  it("shows full tag values without truncation", () => {
    const longValue = "a-very-long-custom-tag-value-that-exceeds-chip-budget";
    renderWithProviders(
      <ConversationCardPreview
        title={PREVIEW_TITLE}
        tags={{ custom_token: longValue }}
      />,
    );

    expect(
      screen.getByTestId("conversation-card-preview-tag-row"),
    ).toHaveTextContent(longValue);
  });

  it("displays the configured model without an executor identity", () => {
    renderWithProviders(
      <ConversationCardPreview title={PREVIEW_TITLE} llmModel="team-model" />,
    );
    expect(
      screen.getByTestId("conversation-card-preview-model"),
    ).toHaveTextContent("team-model");
    expect(screen.queryByTestId(/agent-brand-icon/)).not.toBeInTheDocument();
  });

  it("infers the archive dot from a missing runtime when isArchived is omitted", () => {
    // A hovercard that only knows the sandbox status must match the card's
    // missing-runtime archive presentation.
    renderWithProviders(
      <ConversationCardPreview
        title={PREVIEW_TITLE}
        executionStatus={ExecutionStatus.FINISHED}
        sandboxStatus="MISSING"
      />,
    );

    expect(
      screen.getByTestId("conversation-status-archived"),
    ).toBeInTheDocument();
    expect(
      screen.queryByTestId("conversation-status-check"),
    ).not.toBeInTheDocument();
  });

  it("shows bare tags (empty value) with an em dash in the hovercard", () => {
    renderWithProviders(
      <ConversationCardPreview
        title={PREVIEW_TITLE}
        tags={{ appmode: "work", worktools: "", workwsid: "abc" }}
      />,
    );

    const rows = screen.getAllByTestId("conversation-card-preview-tag-row");
    expect(rows).toHaveLength(3);
    expect(rows[0]).toHaveAttribute("data-tag-key", "appmode");
    expect(rows[0]).toHaveTextContent("work");
    expect(rows[1]).toHaveAttribute("data-tag-key", "worktools");
    expect(rows[1]).toHaveTextContent("—");
    expect(rows[2]).toHaveAttribute("data-tag-key", "workwsid");
    expect(rows[2]).toHaveTextContent("abc");
  });
});
