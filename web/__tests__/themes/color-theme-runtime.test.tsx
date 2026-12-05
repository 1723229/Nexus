import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AgentServerUIRoot } from "#/components/providers/agent-server-ui-root";
import {
  AVAILABLE_COLOR_THEMES,
  COLOR_THEME_BOOTSTRAP_SCRIPT,
  DEFAULT_COLOR_THEME,
  applyColorTheme,
  getColorThemeCss,
  readPersistedColorTheme,
  setColorTheme,
  subscribeColorTheme,
} from "#/themes/color-themes";

describe("color themes", () => {
  beforeEach(() => {
    window.localStorage.clear();
    applyColorTheme(DEFAULT_COLOR_THEME);
  });
  afterEach(cleanup);

  it("offers the built-in light palettes", () => {
    expect(AVAILABLE_COLOR_THEMES).toEqual(
      expect.arrayContaining([
        { key: "light-plus", label: "Light+" },
        { key: "solarized-light", label: "Solarized Light" },
        { key: "paper", label: "Paper" },
      ]),
    );
  });

  it("reactively updates mounted and newly mounted roots without overwriting caller styles", () => {
    const props = {
      styleOverrides: {
        "--nx-background": "#123456",
        "--nx-color-primary": "#abcdef",
      },
    };
    const { rerender } = render(
      <AgentServerUIRoot {...props} data-testid="scope">
        Canvas
      </AgentServerUIRoot>,
    );
    act(() => setColorTheme("light-plus"));
    const scope = screen.getByTestId("scope");
    expect(scope).toHaveAttribute("data-color-theme", "light-plus");
    expect(scope.firstElementChild).toHaveClass("light");
    expect(scope.style.getPropertyValue("--nx-background")).toBe("#123456");
    expect(scope.style.getPropertyValue("--nx-color-primary")).toBe("#abcdef");
    rerender(
      <AgentServerUIRoot {...props} data-testid="scope">
        Updated
      </AgentServerUIRoot>,
    );
    expect(scope.style.getPropertyValue("--nx-background")).toBe("#123456");
    render(<AgentServerUIRoot data-testid="new-scope">New</AgentServerUIRoot>);
    expect(screen.getByTestId("new-scope")).toHaveAttribute(
      "data-color-scheme",
      "light",
    );
    expect(
      screen.getByTestId("new-scope").style.getPropertyValue("--nx-background"),
    ).toBe("");
    act(() => setColorTheme("nexus-neutral"));
    expect(scope.firstElementChild).toHaveClass("dark");
    expect(scope.style.getPropertyValue("--nx-background")).toBe("#123456");
    expect(
      document.getElementById("nx-color-theme-override")?.textContent,
    ).not.toContain("--nx-background: #FFFFFF");
  });

  it.each(["solarized-light", "paper"] as const)(
    "persists %s and notifies only after CSS is applied",
    (key) => {
      const listener = vi.fn(() => {
        expect(
          document.getElementById("nx-color-theme-override")?.textContent,
        ).toBe(getColorThemeCss(key));
      });
      const unsubscribe = subscribeColorTheme(listener);
      setColorTheme(key);
      expect(readPersistedColorTheme()).toBe(key);
      expect(listener).toHaveBeenCalledOnce();
      unsubscribe();
    },
  );

  it.each(["light-plus", "solarized-light", "paper", "nexus-neutral"] as const)(
    "bootstraps %s before React mounts",
    (key) => {
      // Reproduce the prerendered default (light) wrapper while app initialization waits.
      render(<AgentServerUIRoot data-testid="shell">Canvas</AgentServerUIRoot>);
      const wrapper = screen.getByTestId("shell").firstElementChild!;
      expect(wrapper).toHaveAttribute("data-theme", "light");
      localStorage.setItem("nexus-color-theme", key);
      document.getElementById("nx-color-theme-override")?.remove();
      window.eval(COLOR_THEME_BOOTSTRAP_SCRIPT);
      expect(
        document.getElementById("nx-color-theme-override")?.textContent,
      ).toBe(getColorThemeCss(key));
      expect(document.documentElement.style.colorScheme).toBe(
        key === "nexus-neutral" ? "dark" : "light",
      );
      // A later base sheet must not restore HeroUI's dark native controls.
      const heroSheet = document.createElement("style");
      heroSheet.textContent = ".light { color-scheme: light; }";
      document.head.appendChild(heroSheet);
      try {
        expect(getComputedStyle(wrapper).colorScheme).toBe(
          key === "nexus-neutral" ? "dark" : "light",
        );
      } finally {
        heroSheet.remove();
      }
    },
  );

  it.each(["missing-theme", "constructor", "__proto__"])(
    "rejects invalid stored key %s",
    (key) => {
      localStorage.setItem("nexus-color-theme", key);
      expect(readPersistedColorTheme()).toBe(DEFAULT_COLOR_THEME);
      document.getElementById("nx-color-theme-override")?.remove();
      expect(() => window.eval(COLOR_THEME_BOOTSTRAP_SCRIPT)).not.toThrow();
      expect(
        document.getElementById("nx-color-theme-override")?.textContent,
      ).toBe(getColorThemeCss(DEFAULT_COLOR_THEME));
    },
  );
});
