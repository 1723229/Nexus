import { render, screen } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Children, type ReactElement, type ReactNode } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import App, { Layout, links } from "#/root";
import { AgentServerUIRoot } from "#/components/providers/agent-server-ui-root";

const currentUser = vi.hoisted(() => ({
  state: { isPending: false, isError: false, data: null as unknown },
  refetch: vi.fn(),
}));

vi.mock("#/hooks/query/use-current-user", () => ({
  CURRENT_USER_QUERY_KEY: ["current-user"],
  useCurrentUser: () => ({
    ...currentUser.state,
    refetch: currentUser.refetch,
  }),
}));

function renderApp(initialPath = "/") {
  const router = createMemoryRouter(
    [
      {
        path: "/",
        Component: App,
        children: [
          { index: true, element: <div data-testid="app-outlet-content" /> },
          { path: "login", element: <div data-testid="login-page" /> },
        ],
      },
    ],
    { initialEntries: [initialPath] },
  );

  return {
    router,
    ...render(
      <QueryClientProvider client={new QueryClient()}>
        <RouterProvider router={router} />
      </QueryClientProvider>,
    ),
  };
}

describe("App root sign-in gate", () => {
  afterEach(() => {
    currentUser.state = { isPending: false, isError: false, data: null };
    currentUser.refetch.mockReset();
  });

  it("holds the page behind a spinner until the API says who is signed in", () => {
    currentUser.state = { isPending: true, isError: false, data: undefined };

    renderApp();

    expect(screen.getByTestId("auth-checking")).toBeInTheDocument();
    expect(screen.queryByTestId("app-outlet-content")).not.toBeInTheDocument();
  });

  it("sends somebody who is not signed in to the login page", async () => {
    const { router } = renderApp("/");

    expect(await screen.findByTestId("login-page")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/login");
    expect(screen.queryByTestId("app-outlet-content")).not.toBeInTheDocument();
  });

  it("shows the page once somebody is signed in", () => {
    currentUser.state = { isPending: false, isError: false, data: { id: 1 } };

    renderApp();

    expect(screen.getByTestId("app-outlet-content")).toBeInTheDocument();
  });

  it("says the API cannot be reached and offers a retry, rather than showing the page", () => {
    currentUser.state = { isPending: false, isError: true, data: undefined };

    renderApp();

    expect(screen.getByTestId("auth-unreachable")).toBeInTheDocument();
    expect(screen.getByTestId("auth-retry")).toBeInTheDocument();
    expect(screen.queryByTestId("app-outlet-content")).not.toBeInTheDocument();
  });
});

describe("App root viewport sizing", () => {
  it("uses a dynamic viewport constraint for the outer UI wrapper", () => {
    const layout = Layout({ children: <div /> }) as ReactElement<{
      children: ReactNode;
    }>;
    const body = Children.toArray(layout.props.children)[1] as ReactElement<{
      children: ReactNode;
    }>;
    const uiRoot = Children.toArray(body.props.children)[0] as ReactElement<{
      contentClassName: string;
    }>;

    expect(uiRoot.type).toBe(AgentServerUIRoot);
    expect(uiRoot.props.contentClassName).toBe("h-dvh min-h-0");
  });
});

describe("App root document links", () => {
  it("declares the SVG favicon used by the browser tab", () => {
    // Act
    const documentLinks = links();

    // Assert
    expect(documentLinks).toContainEqual({
      rel: "icon",
      type: "image/svg+xml",
      href: "/favicon.svg",
    });
  });

  it("prefixes document links when Canvas is mounted under a base path", () => {
    // Arrange
    vi.stubEnv("VITE_BASE_PATH", "/canvas");

    // Act
    const documentLinks = links();

    // Assert
    expect(documentLinks).toContainEqual({
      rel: "icon",
      type: "image/svg+xml",
      href: "/canvas/favicon.svg",
    });
    expect(documentLinks).toContainEqual({
      rel: "manifest",
      href: "/canvas/site.webmanifest",
    });

    vi.unstubAllEnvs();
  });

  it("provides install metadata and relative icon assets", () => {
    const manifest = JSON.parse(
      readFileSync("public/site.webmanifest", "utf8"),
    );

    expect(manifest).toMatchObject({
      name: expect.any(String),
      short_name: expect.any(String),
      description: expect.any(String),
      start_url: "./",
      scope: "./",
      display: "standalone",
      categories: ["productivity"],
    });
    expect(manifest.name).not.toBe("");
    expect(manifest.short_name).not.toBe("");

    for (const icon of manifest.icons) {
      expect(icon.src).not.toMatch(/^\//);
      expect(readFileSync(resolve("public", icon.src), "utf8")).toContain(
        "<svg",
      );
    }
  });
});
