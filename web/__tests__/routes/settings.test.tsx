import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { createRoutesStub } from "react-router";
import SettingsScreen from "#/routes/settings";
import { ActiveBackendProvider } from "#/contexts/active-backend-context";

function renderAt(path: string) {
  const Stub = createRoutesStub([
    {
      path: "/settings",
      Component: SettingsScreen,
      children: [
        { path: "llm", Component: () => <div data-testid="llm-page" /> },
        {
          path: "agent-context",
          Component: () => <div data-testid="agent-context-page" />,
        },
      ],
    },
  ]);
  return render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <ActiveBackendProvider>
        <Stub initialEntries={[path]} />
      </ActiveBackendProvider>
    </QueryClientProvider>,
  );
}

describe("settings route", () => {
  it("titles the model page with its name and subline", async () => {
    renderAt("/settings/llm");

    expect(await screen.findByTestId("llm-page")).toBeInTheDocument();
    expect(screen.getAllByText("SETTINGS$NAV_LLM").length).toBeGreaterThan(0);
    expect(screen.getByTestId("settings-page-subtitle")).toHaveTextContent(
      "SETTINGS$PAGE_LLM_SUBLINE",
    );
  });

  it("titles the agent context page with its own name", async () => {
    renderAt("/settings/agent-context");

    expect(await screen.findByTestId("agent-context-page")).toBeInTheDocument();
    expect(screen.getByTestId("settings-page-subtitle")).toHaveTextContent(
      "SETTINGS$PAGE_AGENT_CONTEXT_SUBLINE",
    );
  });

  it("lists only the pages that exist", async () => {
    renderAt("/settings/llm");

    await screen.findByTestId("llm-page");
    const links = screen
      .getAllByRole("link")
      .map((link) => link.getAttribute("href"));
    expect(links).toContain("/settings/llm");
    expect(links).toContain("/settings/agent-context");
    expect(links.filter((href) => href?.startsWith("/settings"))).toEqual(
      expect.not.arrayContaining(["/settings/app", "/settings/secrets"]),
    );
  });
});
