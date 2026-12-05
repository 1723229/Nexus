import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  AgentOptionIcon,
  ChooseAgentStep,
  type OnboardingAgentId,
} from "#/components/features/onboarding/steps/choose-agent-step";
import SettingsService from "#/api/settings-service/settings-service.api";

import { ACP_PROVIDERS } from "#/constants/acp-providers";
import { I18nKey } from "#/i18n/declaration";

function renderStep(initial: OnboardingAgentId = "nexus") {
  const onSelect = vi.fn();
  const onNext = vi.fn();
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <ChooseAgentStep
        selectedAgentId={initial}
        onSelect={onSelect}
        onNext={onNext}
      />
    </QueryClientProvider>,
  );
  return { onSelect, onNext };
}

describe("ChooseAgentStep", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(SettingsService, "saveSettings").mockResolvedValue(true);
  });

  it("renders Nexus and every ACP preset with Nexus selected by default", () => {
    renderStep();

    const nexus = screen.getByTestId("onboarding-agent-option-nexus");
    const claude = screen.getByTestId("onboarding-agent-option-claude-code");
    const codex = screen.getByTestId("onboarding-agent-option-codex");
    const gemini = screen.getByTestId("onboarding-agent-option-gemini-cli");
    const pi = screen.getByTestId("onboarding-agent-option-pi");
    const opencode = screen.getByTestId("onboarding-agent-option-opencode");

    expect(nexus).toHaveAttribute("aria-checked", "true");
    // All ACP options are clickable — ACP is no longer "coming soon".
    expect(nexus).not.toBeDisabled();
    expect(claude).not.toBeDisabled();
    expect(codex).not.toBeDisabled();
    expect(gemini).not.toBeDisabled();
    expect(pi).not.toBeDisabled();
    expect(opencode).not.toBeDisabled();

    // Neither the legacy "coming soon" banner nor the per-option badges
    // should render now that all surfaced agent kinds work end-to-end.
    expect(
      screen.queryByTestId("onboarding-agent-coming-soon"),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByTestId("onboarding-agent-badge-claude-code"),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByTestId("onboarding-agent-badge-codex"),
    ).not.toBeInTheDocument();
  });

  it("renders the registry-selected Gemini icon on the Gemini CLI tile", () => {
    renderStep();

    const gemini = screen.getByTestId("onboarding-agent-option-gemini-cli");

    expect(
      within(gemini).getByTestId("onboarding-agent-icon-gemini"),
    ).toBeInTheDocument();
    expect(
      within(gemini).queryByTestId("onboarding-agent-icon-codex"),
    ).not.toBeInTheDocument();
  });

  it.each([
    ["pi", "pi"],
    ["opencode", "opencode"],
  ])(
    "offers the %s tile with its brand mark on a local backend",
    async (id, icon) => {
      const { onSelect } = renderStep();
      const tile = screen.getByTestId(`onboarding-agent-option-${id}`);

      expect(
        within(tile).getByTestId(`onboarding-agent-icon-${icon}`),
      ).toBeInTheDocument();
      expect(
        within(tile).queryByTestId("onboarding-agent-icon-cli-generic"),
      ).not.toBeInTheDocument();
      await userEvent.setup().click(tile);
      expect(onSelect).toHaveBeenLastCalledWith(id);
    },
  );

  it("falls back to the generic CLI icon for a registry provider without an icon", () => {
    ACP_PROVIDERS.push({
      key: "future-cli",
      display_name: "Future CLI",
      default_command: ["future-cli", "--acp"],
      description_key: I18nKey.ONBOARDING$AGENT_CODEX_DESCRIPTION,
    });

    try {
      renderStep();

      const future = screen.getByTestId("onboarding-agent-option-future-cli");

      expect(
        within(future).getByTestId("onboarding-agent-icon-cli-generic"),
      ).toBeInTheDocument();
      expect(
        within(future).queryByTestId("onboarding-agent-icon-codex"),
      ).not.toBeInTheDocument();
    } finally {
      ACP_PROVIDERS.pop();
    }
  });

  it("falls back to the generic CLI icon for an unknown provider key", () => {
    render(<AgentOptionIcon id="unknown-cli" muted={false} />);

    expect(
      screen.getByTestId("onboarding-agent-icon-cli-generic"),
    ).toBeInTheDocument();
  });

  it("propagates click selections through onSelect for every option", async () => {
    const { onSelect } = renderStep();
    const user = userEvent.setup();

    await user.click(screen.getByTestId("onboarding-agent-option-claude-code"));
    expect(onSelect).toHaveBeenLastCalledWith("claude-code");

    await user.click(screen.getByTestId("onboarding-agent-option-codex"));
    expect(onSelect).toHaveBeenLastCalledWith("codex");

    await user.click(screen.getByTestId("onboarding-agent-option-gemini-cli"));
    expect(onSelect).toHaveBeenLastCalledWith("gemini-cli");

    await user.click(screen.getByTestId("onboarding-agent-option-opencode"));
    expect(onSelect).toHaveBeenLastCalledWith("opencode");

    await user.click(screen.getByTestId("onboarding-agent-option-nexus"));
    expect(onSelect).toHaveBeenLastCalledWith("nexus");
  });

  it("persists agent_kind:'nexus' and advances on Next when Nexus is selected", async () => {
    const save = vi.spyOn(SettingsService, "saveSettings");
    const { onNext } = renderStep("nexus");
    const user = userEvent.setup();

    await user.click(screen.getByTestId("onboarding-agent-next"));

    await waitFor(() => {
      expect(save).toHaveBeenCalledTimes(1);
      expect(onNext).toHaveBeenCalledTimes(1);
    });
    const call = save.mock.calls[0]?.[0] as {
      agent_settings_diff?: Record<string, unknown>;
    };
    expect(call.agent_settings_diff).toEqual({ agent_kind: "nexus" });
  });

  it.each(["claude-code", "codex", "gemini-cli", "pi", "opencode"])(
    "advances without writing agent settings when %s is selected",
    async (id) => {
      const save = vi.spyOn(SettingsService, "saveSettings");
      const { onNext } = renderStep(id as OnboardingAgentId);
      const user = userEvent.setup();

      await user.click(screen.getByTestId("onboarding-agent-next"));

      expect(onNext).toHaveBeenCalledTimes(1);
      expect(save).not.toHaveBeenCalled();
    },
  );

  it("does not advance when restoring Nexus settings fails", async () => {
    vi.spyOn(SettingsService, "saveSettings").mockRejectedValueOnce(
      new Error("boom"),
    );
    const { onNext } = renderStep("nexus");
    const user = userEvent.setup();

    await user.click(screen.getByTestId("onboarding-agent-next"));

    await waitFor(() => {
      expect(SettingsService.saveSettings).toHaveBeenCalledTimes(1);
    });
    expect(onNext).not.toHaveBeenCalled();
  });
});
