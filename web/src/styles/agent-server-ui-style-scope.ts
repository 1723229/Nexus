export const AGENT_SERVER_UI_SCOPE_ATTRIBUTE = "data-agent-server-ui";
export const AGENT_SERVER_UI_SCOPE_SELECTOR = `[${AGENT_SERVER_UI_SCOPE_ATTRIBUTE}]`;
export const AGENT_SERVER_UI_DEFAULT_THEME = "dark" as const;

export type AgentServerUITheme = "dark" | "light" | "default";

/** Brand tokens controlled by color themes — not inlined on AgentServerUIRoot. */
export const AGENT_SERVER_UI_THEMEABLE_BRAND_VARIABLES = [
  "--nx-color-primary",
  "--nx-accent",
  "--nx-warning",
] as const;

export type AgentServerUIThemeableBrandVariable =
  (typeof AGENT_SERVER_UI_THEMEABLE_BRAND_VARIABLES)[number];

/** Public token reference; defaults are applied by CSS, never inlined by the root. */
export const AGENT_SERVER_UI_DEFAULT_CSS_VARIABLES = {
  // Brand/button colors (--nx-color-primary, --nx-accent, --nx-warning) live in
  // tailwind.css and are overridden at runtime by applyColorTheme(); keep them
  // out of inline defaults so theme tokens are not blocked by element.style.
  "--nx-color-logo": "#cfb755",
  "--nx-color-base": "var(--cool-grey-950)",
  "--nx-color-base-secondary": "var(--cool-grey-925)",
  "--nx-color-danger": "#e76a5e",
  "--nx-color-success": "#a5e75e",
  // @spec MCP-004 — Form feedback follows readable theme text roles
  "--nx-feedback-error": "var(--nx-color-danger)",
  "--nx-feedback-success": "var(--nx-color-success)",
  "--nx-markdown-alert-note": "#8EC5FF",
  "--nx-markdown-alert-tip": "#5EE9B5",
  "--nx-markdown-alert-important": "#D8B4FE",
  "--nx-markdown-alert-warning": "#FFE02A",
  "--nx-markdown-alert-caution": "#FFB3BF",
  "--nx-color-basic": "var(--cool-grey-400)",
  "--nx-color-tertiary": "var(--cool-grey-800)",
  "--nx-color-tertiary-light": "var(--cool-grey-300)",
  "--nx-color-content": "var(--cool-grey-100)",
  "--nx-color-content-2": "var(--cool-grey-50)",
  "--nx-background": "var(--cool-grey-950)",
  "--nx-foreground": "var(--cool-grey-100)",
  "--nx-contrast": "#ffffff",
  "--nx-contrast-foreground": "#000000",
  "--nx-surface": "var(--cool-grey-925)",
  "--nx-surface-foreground": "var(--cool-grey-100)",
  "--nx-surface-raised": "var(--cool-grey-900)",
  "--nx-surface-deep": "var(--cool-grey-975)",
  "--nx-overlay": "var(--cool-grey-925)",
  "--nx-overlay-foreground": "var(--cool-grey-100)",
  "--nx-modal-title-foreground": "#ffffff",
  "--nx-modal-description-foreground": "#a3a3a3",
  "--nx-font-heading": "inherit",
  "--nx-muted": "var(--cool-grey-400)",
  "--nx-text-secondary": "var(--cool-grey-300)",
  "--nx-text-tertiary": "var(--cool-grey-200)",
  "--nx-text-dim": "var(--cool-grey-500)",
  "--nx-text-subtle": "var(--cool-grey-600)",
  "--nx-interactive-hover": "var(--cool-grey-700)",
  "--nx-interactive-hover-low": "var(--cool-grey-900)",
  "--nx-interactive-active": "var(--cool-grey-800)",
  "--nx-interactive-selected": "var(--cool-grey-600)",
  "--nx-context-window-foreground": "var(--nx-foreground)",
  "--nx-context-window-track-weight": "42%",
  "--nx-scrollbar": "color-mix(in srgb, var(--cool-grey-400) 30%, transparent)",
  "--nx-scrollbar-hover":
    "color-mix(in srgb, var(--cool-grey-400) 50%, transparent)",
  "--nx-default": "var(--cool-grey-800)",
  "--nx-default-foreground": "var(--cool-grey-100)",
  "--nx-accent-foreground": "var(--cool-grey-950)",
  "--nx-success": "#a5e75e",
  "--nx-success-foreground": "var(--cool-grey-950)",
  "--nx-warning-foreground": "var(--cool-grey-950)",
  // @spec WN-001 — Embedded roots can override warning text color
  "--nx-feedback-warning": "#c9b974",
  "--nx-danger": "#e76a5e",
  "--nx-danger-foreground": "var(--cool-grey-50)",
  "--nx-segment": "var(--cool-grey-925)",
  "--nx-segment-foreground": "var(--cool-grey-100)",
  "--nx-border-width": "1px",
  "--nx-field-border-width": "1px",
  "--nx-border": "var(--cool-grey-700)",
  "--nx-border-input": "var(--cool-grey-600)",
  "--nx-border-subtle": "var(--cool-grey-800)",
  "--nx-separator": "rgba(113, 120, 136, 0.5)",
  "--nx-divider": "var(--nx-border-subtle)",
  "--nx-focus": "#ffffff",
  "--nx-status-success": "#1FBD53",
  "--nx-status-error": "#FF684E",
  "--nx-link": "var(--cool-grey-100)",
  "--nx-info": "oklch(62.3% 0.214 259.815)",
  "--nx-success-soft":
    "color-mix(in srgb, var(--nx-color-success) 10%, transparent)",
  "--nx-success-soft-foreground":
    "color-mix(in srgb, var(--nx-color-success) 55%, #ffffff)",
  "--nx-warning-soft": "color-mix(in srgb, var(--nx-warning) 10%, transparent)",
  "--nx-warning-soft-foreground":
    "color-mix(in srgb, var(--nx-warning) 55%, #ffffff)",
  "--nx-danger-soft":
    "color-mix(in srgb, var(--nx-color-danger) 10%, transparent)",
  "--nx-danger-soft-foreground":
    "color-mix(in srgb, var(--nx-color-danger) 55%, #ffffff)",
  "--nx-info-soft": "color-mix(in srgb, var(--nx-info) 10%, transparent)",
  "--nx-info-soft-foreground":
    "color-mix(in srgb, var(--nx-info) 55%, #ffffff)",
  "--nx-radius": "8px",
  "--nx-field-radius": "8px",
  "--nx-surface-shadow": "none",
  "--nx-overlay-shadow": "none",
  "--nx-field-shadow": "none",
  "--nx-bg-dark": "var(--cool-grey-950)",
  "--nx-bg-light": "var(--cool-grey-900)",
  "--nx-bg-input": "var(--cool-grey-800)",
  "--nx-bg-workspace": "var(--cool-grey-925)",
  "--nx-text-editor-base": "var(--cool-grey-400)",
  "--nx-text-editor-active": "var(--cool-grey-300)",
  "--nx-bg-editor-sidebar": "var(--cool-grey-925)",
  "--nx-bg-editor-active": "var(--cool-grey-900)",
  "--nx-border-editor-sidebar": "var(--cool-grey-800)",
  "--nx-bg-neutral-muted":
    "color-mix(in srgb, var(--cool-grey-300) 20%, transparent)",
} as const;

export type AgentServerUICssVariableName =
  | keyof typeof AGENT_SERVER_UI_DEFAULT_CSS_VARIABLES
  | AgentServerUIThemeableBrandVariable;

export type AgentServerUIStyleOverrides = Partial<
  Record<AgentServerUICssVariableName, string>
>;

const GLOBAL_SCOPE_SELECTORS = new Set([":root", "body", "html"]);

export function transformAgentServerUISelector(
  prefix: string,
  selector: string,
  prefixedSelector: string,
): string {
  if (selector.includes(prefix)) {
    return selector;
  }

  if (selector.includes(":host")) {
    return selector.replaceAll(":host", prefix);
  }

  if (GLOBAL_SCOPE_SELECTORS.has(selector.trim())) {
    return prefix;
  }

  return prefixedSelector;
}
