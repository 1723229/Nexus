import React from "react";
import {
  Boxes,
  Brain,
  CalendarClock,
  FolderKanban,
  Home,
  Keyboard,
  KeyRound,
  Search,
  Settings,
  Sparkles,
  Wrench,
} from "lucide-react";
import { I18nKey } from "#/i18n/declaration";
import { isApplePlatform } from "#/utils/utils";

const ICON_SIZE = 18;

export const COMMAND_MENU_ROUTE = {
  conversations: "/conversations",
  skills: "/skills",
  automations: "/automations",
  projects: "/projects",
  mcp: "/mcp",
  settings: "/settings",
  llmSettings: "/settings/llm",
  agentContextSettings: "/settings/agent-context",
  adminModels: "/settings/admin-models",
  adminSandbox: "/settings/admin-sandbox",
} as const;

export type CommandMenuGroupId = "navigation" | "settings" | "actions";
export type CommandMenuItemId =
  | "new-chat"
  | "skills"
  | "automations"
  | "projects"
  | "mcp"
  | "settings"
  | "llm-settings"
  | "agent-context-settings"
  | "admin-models"
  | "admin-sandbox"
  | "toggle-sidebar";

export interface CommandMenuItemDefinition {
  id: CommandMenuItemId;
  group: CommandMenuGroupId;
  /** Absent on an item whose copy a manifest owns, which sets the literal. */
  titleKey?: I18nKey;
  descriptionKey?: I18nKey;
  keywordsKey?: I18nKey;
  /** Literal copy, for an item a manifest owns. */
  title?: string;
  description?: string;
  keywords?: string;
  icon: React.ReactElement;
  to?: string;
  perform?: () => void;
}

/**
 * An item's copy: its literal when a manifest owns the item, its translation
 * otherwise.
 */
export function commandMenuItemCopy(
  literal: string | undefined,
  key: I18nKey | undefined,
  translate: (key: I18nKey) => string,
): string {
  if (literal !== undefined) return literal;
  return key === undefined ? "" : translate(key);
}

/**
 * The open-menu shortcut as the platform spells it: ⌘K on Apple platforms,
 * Ctrl+K elsewhere. The key handler accepts either modifier everywhere.
 */
export function getCommandMenuShortcutKey(): I18nKey {
  return isApplePlatform()
    ? I18nKey.COMMAND_MENU$SHORTCUT
    : I18nKey.COMMAND_MENU$SHORTCUT_CTRL;
}

export const COMMAND_MENU_GROUP_LABELS: Record<CommandMenuGroupId, I18nKey> = {
  navigation: I18nKey.COMMAND_MENU$GROUP_NAVIGATION,
  settings: I18nKey.COMMAND_MENU$GROUP_SETTINGS,
  actions: I18nKey.COMMAND_MENU$GROUP_ACTIONS,
};

export const COMMAND_MENU_GROUP_ORDER: CommandMenuGroupId[] = [
  "navigation",
  "settings",
  "actions",
];

export const createCommandMenuItems = ({
  toggleSidebar,
  includeDesktopSidebarToggle,
  includeAdminPages = false,
}: {
  toggleSidebar: () => void;
  includeDesktopSidebarToggle: boolean;
  /** The platform's own settings pages, which only administrators may open. */
  includeAdminPages?: boolean;
}): CommandMenuItemDefinition[] => {
  const desktopSidebarToggleItem: CommandMenuItemDefinition = {
    id: "toggle-sidebar",
    group: "actions",
    titleKey: I18nKey.COMMAND_MENU$TOGGLE_SIDEBAR_TITLE,
    descriptionKey: I18nKey.COMMAND_MENU$TOGGLE_SIDEBAR_DESCRIPTION,
    keywordsKey: I18nKey.COMMAND_MENU$TOGGLE_SIDEBAR_KEYWORDS,
    icon: <Keyboard size={ICON_SIZE} />,
    perform: toggleSidebar,
  };

  return [
    {
      id: "new-chat",
      group: "navigation",
      titleKey: I18nKey.COMMAND_MENU$NEW_CHAT_TITLE,
      descriptionKey: I18nKey.COMMAND_MENU$NEW_CHAT_DESCRIPTION,
      keywordsKey: I18nKey.COMMAND_MENU$NEW_CHAT_KEYWORDS,
      icon: <Home size={ICON_SIZE} />,
      to: COMMAND_MENU_ROUTE.conversations,
    },
    {
      id: "skills",
      group: "navigation",
      titleKey: I18nKey.COMMAND_MENU$CUSTOMIZE_TITLE,
      descriptionKey: I18nKey.COMMAND_MENU$CUSTOMIZE_DESCRIPTION,
      keywordsKey: I18nKey.COMMAND_MENU$CUSTOMIZE_KEYWORDS,
      icon: <Sparkles size={ICON_SIZE} />,
      to: COMMAND_MENU_ROUTE.skills,
    },
    {
      id: "automations",
      group: "navigation",
      titleKey: I18nKey.SCHED$TITLE,
      descriptionKey: I18nKey.SCHED$DESCRIPTION,
      keywordsKey: I18nKey.SCHED$TITLE,
      icon: <CalendarClock size={ICON_SIZE} />,
      to: COMMAND_MENU_ROUTE.automations,
    },
    {
      id: "projects",
      group: "navigation",
      titleKey: I18nKey.PROJ$TITLE,
      descriptionKey: I18nKey.PROJ$DESCRIPTION,
      keywordsKey: I18nKey.PROJ$TITLE,
      icon: <FolderKanban size={ICON_SIZE} />,
      to: COMMAND_MENU_ROUTE.projects,
    },
    {
      id: "mcp",
      group: "navigation",
      titleKey: I18nKey.COMMAND_MENU$MCP_TITLE,
      descriptionKey: I18nKey.COMMAND_MENU$MCP_DESCRIPTION,
      keywordsKey: I18nKey.COMMAND_MENU$MCP_KEYWORDS,
      icon: <Wrench size={ICON_SIZE} />,
      to: COMMAND_MENU_ROUTE.mcp,
    },
    {
      id: "settings",
      group: "settings",
      titleKey: I18nKey.COMMAND_MENU$SETTINGS_TITLE,
      descriptionKey: I18nKey.COMMAND_MENU$SETTINGS_DESCRIPTION,
      keywordsKey: I18nKey.COMMAND_MENU$SETTINGS_KEYWORDS,
      icon: <Settings size={ICON_SIZE} />,
      to: COMMAND_MENU_ROUTE.settings,
    },
    {
      id: "llm-settings",
      group: "settings",
      titleKey: I18nKey.COMMAND_MENU$LLM_SETTINGS_TITLE,
      descriptionKey: I18nKey.COMMAND_MENU$LLM_SETTINGS_DESCRIPTION,
      keywordsKey: I18nKey.COMMAND_MENU$LLM_SETTINGS_KEYWORDS,
      icon: <Search size={ICON_SIZE} />,
      to: COMMAND_MENU_ROUTE.llmSettings,
    },
    {
      id: "agent-context-settings",
      group: "settings",
      titleKey: I18nKey.SETTINGS$NAV_AGENT_CONTEXT,
      descriptionKey: I18nKey.SETTINGS$PAGE_AGENT_CONTEXT_SUBLINE,
      keywordsKey: I18nKey.COMMAND_MENU$AGENT_CONTEXT_SETTINGS_KEYWORDS,
      icon: <Brain size={ICON_SIZE} />,
      to: COMMAND_MENU_ROUTE.agentContextSettings,
    },
    ...(includeAdminPages
      ? [
          {
            id: "admin-models" as const,
            group: "settings" as const,
            titleKey: I18nKey.MEP$NAV,
            descriptionKey: I18nKey.MEP$PAGE_SUBLINE,
            keywordsKey: I18nKey.MEP$NAV,
            icon: <KeyRound size={ICON_SIZE} />,
            to: COMMAND_MENU_ROUTE.adminModels,
          },
          {
            id: "admin-sandbox" as const,
            group: "settings" as const,
            titleKey: I18nKey.SBOX$NAV,
            descriptionKey: I18nKey.SBOX$PAGE_SUBLINE,
            keywordsKey: I18nKey.SBOX$NAV,
            icon: <Boxes size={ICON_SIZE} />,
            to: COMMAND_MENU_ROUTE.adminSandbox,
          },
        ]
      : []),
    ...(includeDesktopSidebarToggle ? [desktopSidebarToggleItem] : []),
  ];
};
