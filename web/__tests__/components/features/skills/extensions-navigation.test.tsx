import type { ReactNode } from "react";
import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { NavigationProvider } from "#/context/navigation-context";
import { MemoryRouter } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ActiveBackendProvider } from "#/contexts/active-backend-context";
import { __resetActiveStoreForTests } from "#/api/backend-registry/active-store";

import { ExtensionsNavigationLinks } from "#/components/features/skills/extensions-navigation";

vi.mock("react-i18next", async (importOriginal) => ({
  ...(await importOriginal<typeof import("react-i18next")>()),
  useTranslation: () => ({
    t: (key: string) => key,
    i18n: { language: "en", exists: () => false },
  }),
}));

function renderExtensionsNavigation(
  ui: ReactNode,
  currentPath = "/mcp",
  navigate = vi.fn(),
) {
  return render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <ActiveBackendProvider>
        <MemoryRouter>
          <NavigationProvider
            value={{
              currentPath,
              navigate,
              isNavigating: false,
              conversationId: null,
            }}
          >
            {ui}
          </NavigationProvider>
        </MemoryRouter>
      </ActiveBackendProvider>
    </QueryClientProvider>,
  );
}

describe("ExtensionsNavigation", () => {
  beforeEach(() => {
    window.localStorage.clear();
    __resetActiveStoreForTests();
  });

  afterEach(() => {
    window.localStorage.clear();
    __resetActiveStoreForTests();
  });

  it("exposes both tabs and only the active tab is a tab stop", () => {
    renderExtensionsNavigation(<ExtensionsNavigationLinks />);
    expect(
      screen.getAllByRole("tab").map((link) => link.getAttribute("href")),
    ).toEqual(["/customize", "/mcp"]);
    expect(screen.getByRole("tab", { name: "SKILLREG$TITLE" })).toHaveAttribute(
      "tabindex",
      "-1",
    );
    expect(
      screen.getByRole("tab", { name: "SETTINGS$MCP_TITLE" }),
    ).toHaveAttribute("aria-selected", "true");
  });
});
