import { beforeEach, describe, expect, it } from "vitest";
import { screen } from "@testing-library/react";
import i18n from "i18next";
import { renderWithProviders } from "test-utils";
import { ModelMessages } from "#/components/features/chat/model-messages";
import { useModelStore } from "#/stores/model-store";

const CONVERSATION_ID = "conv-1";

describe("ModelMessages", () => {
  beforeEach(() => {
    const resources = {
      MODEL$USER_SWITCHED: "You switched models to <cmd>{{name}}</cmd>",
      MODEL$AGENT_SWITCHED: "Agent switched models to <cmd>{{name}}</cmd>",
      MODEL$ROUTER_SWITCHED:
        "Model router switched models to <cmd>{{name}}</cmd>",
      MODEL$AGENT_SWITCH_REASON: "Agent’s reason:",
      MODEL$ROUTER_SWITCH_REASON: "Model router’s reason:",
      MODEL$SWITCHED_TO_PROFILE: "ℹ️ Switched to profile <cmd>{{name}}</cmd>",
    };
    i18n.addResourceBundle("en", "translation", resources, true, true);
    i18n.addResourceBundle("en", "nexus", resources, true, true);
    useModelStore.setState({ entriesByConversation: {} });
  });

  it("renders switch confirmations for the matching anchor", () => {
    useModelStore.getState().recordSwitch(CONVERSATION_ID, "event-1", "haiku");
    useModelStore.getState().recordSwitch(CONVERSATION_ID, "event-2", "gpt");

    renderWithProviders(
      <ModelMessages
        conversationId={CONVERSATION_ID}
        anchorEventId="event-1"
      />,
    );

    expect(screen.getByTestId("model-messages")).toHaveTextContent(
      "You switched models to haiku",
    );
    expect(screen.queryByText("gpt")).not.toBeInTheDocument();
  });

  it("shows an agent's rationale immediately as plain text", () => {
    useModelStore.getState().recordSwitch(CONVERSATION_ID, null, "astra", {
      initiator: "agent",
      reason: "Careful audit <script>alert(1)</script>",
    });
    renderWithProviders(
      <ModelMessages conversationId={CONVERSATION_ID} anchorEventId={null} />,
    );
    expect(screen.getByTestId("model-messages")).toHaveTextContent(
      "Agent switched models to astra",
    );
    expect(screen.getByText("Agent’s reason:")).toBeVisible();
    expect(
      screen.getByText("Careful audit <script>alert(1)</script>"),
    ).toBeVisible();
    expect(document.querySelector("script")).toBeNull();
  });

  it("distinguishes router switches and omits unavailable reasons", () => {
    useModelStore.getState().recordSwitch(CONVERSATION_ID, null, "fast", {
      initiator: "router",
    });
    renderWithProviders(
      <ModelMessages conversationId={CONVERSATION_ID} anchorEventId={null} />,
    );
    expect(screen.getByTestId("model-messages")).toHaveTextContent(
      "Model router switched models to fast",
    );
    expect(screen.queryByText("Agent’s reason:")).not.toBeInTheDocument();
    expect(
      screen.queryByText("Model router’s reason:"),
    ).not.toBeInTheDocument();
  });

  it("shows the router's chosen class as its reason when present", () => {
    useModelStore.getState().recordSwitch(CONVERSATION_ID, null, "fast", {
      initiator: "router",
      reason: "model: fast",
    });
    renderWithProviders(
      <ModelMessages conversationId={CONVERSATION_ID} anchorEventId={null} />,
    );
    expect(screen.getByTestId("model-messages")).toHaveTextContent(
      "Model router switched models to fast",
    );
    expect(screen.getByText("Model router’s reason:")).toBeVisible();
    expect(screen.getByText("model: fast")).toBeVisible();
    expect(screen.queryByText("Agent’s reason:")).not.toBeInTheDocument();
  });
});
