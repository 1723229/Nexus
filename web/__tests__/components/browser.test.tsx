import { describe, it, expect, afterEach, beforeEach, vi } from "vitest";
import { screen, render } from "@testing-library/react";

// Mock modules before importing the component
vi.mock("#/hooks/use-conversation-id", () => ({
  useOptionalConversationId: () => ({ conversationId: "test-conversation-id" }),
  useConversationId: () => ({ conversationId: "test-conversation-id" }),
}));

vi.mock("react-i18next", async () => {
  const actual = await vi.importActual("react-i18next");
  return {
    ...(actual as object),
    useTranslation: () => ({
      t: (key: string) => key,
      i18n: {
        changeLanguage: () => new Promise(() => {}),
      },
    }),
  };
});

import { BrowserPanel } from "#/components/features/browser/browser";
import { useBrowserStore } from "#/stores/browser-store";
import { useEventStore } from "#/stores/use-event-store";
import type { ACPToolCallEvent } from "#/types/agent-server/core/events/acp-tool-call-event";

describe("Browser", () => {
  beforeEach(() => {
    useBrowserStore.getState().reset();
  });

  afterEach(() => {
    useEventStore.getState().clearEvents();
    useBrowserStore.getState().reset();
    vi.clearAllMocks();
  });

  it("restores the reported page and image from completed Playwright MCP calls", () => {
    const base: ACPToolCallEvent = {
      id: "navigate",
      tool_call_id: "nav",
      timestamp: "2026-01-01T00:00:00Z",
      kind: "ACPToolCallEvent",
      source: "agent",
      tool_kind: "other",
      title: "mcp.playwright.browser_navigate",
      status: "completed",
      raw_input: null,
      raw_output: null,
      is_error: false,
      content: [
        {
          type: "content",
          content: {
            type: "text",
            text: "### Page\n- Page URL: https://example.org/",
          },
        },
      ],
    };
    useEventStore.getState().addEvents([
      base,
      {
        ...base,
        id: "shot",
        tool_call_id: "shot",
        title: "mcp.playwright.browser_take_screenshot",
        content: [
          {
            type: "content",
            content: { type: "image", mime_type: "image/png", data: "YWJj" },
          },
        ],
      },
    ]);
    render(<BrowserPanel />);
    expect(screen.getByRole("img")).toHaveAttribute(
      "src",
      "data:image/png;base64,YWJj",
    );
    expect(screen.getByTestId("browser-chrome-open-external")).toHaveAttribute(
      "href",
      "https://example.org/",
    );
  });

  it.each([
    ["https://example.org/target", "https://example.org/target"],
    ["about:blank", null],
  ])(
    "uses the page reported in the Codex screenshot result (%s)",
    (url, href) => {
      const base: ACPToolCallEvent = {
        id: "navigate",
        tool_call_id: "navigate",
        timestamp: "2026-01-01T00:00:00Z",
        kind: "ACPToolCallEvent",
        source: "agent",
        tool_kind: "execute",
        title: "mcp.qa.browser_navigate",
        status: "completed",
        raw_input: null,
        raw_output: {
          result: {
            content: [
              {
                type: "text",
                text: "### Page\n- Page URL: https://example.org/prior",
              },
            ],
          },
        },
        is_error: false,
        content: null,
      };
      useEventStore.getState().addEvents([
        base,
        {
          ...base,
          id: "shot",
          tool_call_id: "shot",
          title: "mcp.qa.browser_take_screenshot",
          raw_output: {
            result: {
              content: [
                { type: "text", text: `### Page\n- Page URL: ${url}` },
                { type: "image", mimeType: "image/png", data: "YWJj" },
              ],
            },
          },
        },
      ]);
      render(<BrowserPanel />);
      expect(screen.getByRole("img")).toHaveAttribute(
        "src",
        "data:image/png;base64,YWJj",
      );
      const external = screen.queryByTestId("browser-chrome-open-external");
      if (href) expect(external).toHaveAttribute("href", href);
      else expect(external).not.toBeInTheDocument();
    },
  );

  it("renders a message if no screenshotSrc is provided", () => {
    useBrowserStore.setState({
      url: "https://example.com",
      screenshotSrc: "",
    });

    render(<BrowserPanel />);

    expect(screen.getByText("BROWSER$NO_PAGE_LOADED")).toBeInTheDocument();
    expect(screen.getByTestId("browser-chrome-bar")).toBeInTheDocument();
    expect(screen.getByTestId("browser-chrome-url")).toHaveTextContent(
      "https://example.com",
    );
  });

  it("keeps the chrome bar height and disables open-in-new-tab when empty", () => {
    useBrowserStore.setState({
      url: "",
      screenshotSrc: "",
    });

    render(<BrowserPanel />);

    expect(screen.getByTestId("browser-chrome-bar")).toHaveClass("min-h-8.5");
    expect(screen.getByTestId("browser-chrome-url")).toHaveTextContent(
      "BROWSER$URL_PLACEHOLDER",
    );
    expect(
      screen.queryByRole("button", { name: "BUTTON$BACK" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "BUTTON$OPEN_IN_NEW_TAB" }),
    ).toBeDisabled();
  });

  it("renders the url and a screenshot", () => {
    useBrowserStore.setState({
      url: "https://example.com",
      screenshotSrc:
        "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mN0uGvyHwAFCAJS091fQwAAAABJRU5ErkJggg==",
    });

    render(<BrowserPanel />);

    expect(screen.getByTestId("browser-chrome-url")).toHaveTextContent(
      "https://example.com",
    );
    expect(screen.getByAltText("BROWSER$SCREENSHOT_ALT")).toBeInTheDocument();
  });

  it("does not clear a preloaded screenshot when the browser tab first mounts", () => {
    const screenshotSrc =
      "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mN0uGvyHwAFCAJS091fQwAAAABJRU5ErkJggg==";

    useBrowserStore.setState({
      url: "https://example.com",
      screenshotSrc,
    });

    render(<BrowserPanel />);

    expect(useBrowserStore.getState().screenshotSrc).toBe(screenshotSrc);
    expect(screen.getByAltText("BROWSER$SCREENSHOT_ALT")).toBeInTheDocument();
    expect(
      screen.queryByText("BROWSER$NO_PAGE_LOADED"),
    ).not.toBeInTheDocument();
  });
});
