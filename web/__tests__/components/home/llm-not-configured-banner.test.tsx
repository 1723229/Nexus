import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { LlmNotConfiguredBanner } from "#/components/features/home/llm-not-configured-banner";
import { NavigationProvider } from "#/context/navigation-context";

const configured = vi.hoisted(() => ({
  value: { isConfigured: false, isLoading: false },
}));

vi.mock("#/hooks/use-llm-configured", () => ({
  useLlmConfigured: () => configured.value,
}));

function renderBanner() {
  const navigate = vi.fn();
  render(
    <NavigationProvider
      value={{
        currentPath: "/",
        conversationId: null,
        isNavigating: false,
        navigate,
      }}
    >
      <LlmNotConfiguredBanner />
    </NavigationProvider>,
  );
  return { navigate };
}

describe("LlmNotConfiguredBanner", () => {
  beforeEach(() => {
    configured.value = { isConfigured: false, isLoading: false };
  });

  it("shows nothing until it is known whether a key exists", () => {
    configured.value = { isConfigured: false, isLoading: true };
    renderBanner();

    expect(screen.queryByTestId("home-llm-not-configured-banner")).toBeNull();
  });

  it("shows nothing once some agent has a key", () => {
    configured.value = { isConfigured: true, isLoading: false };
    renderBanner();

    expect(screen.queryByTestId("home-llm-not-configured-banner")).toBeNull();
  });

  it("points to the model settings when no agent has a key", async () => {
    const { navigate } = renderBanner();

    const banner = screen.getByTestId("home-llm-not-configured-banner");
    expect(banner).toBeInTheDocument();
    await userEvent.click(screen.getByTestId("home-llm-not-configured-action"));
    expect(navigate).toHaveBeenCalledWith("/settings/llm");
  });
});
