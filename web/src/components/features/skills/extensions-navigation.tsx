import { useLayoutEffect, useRef, type KeyboardEvent } from "react";
import { useTranslation } from "react-i18next";
import { NavigationLink } from "#/components/shared/navigation-link";
import { cn } from "#/utils/utils";
import SkillsIcon from "#/icons/skills.svg?react";
import ServerProcessIcon from "#/icons/server-process.svg?react";
import { useNavigation } from "#/context/navigation-context";
import { I18nKey } from "#/i18n/declaration";
import { EXTENSIONS_PATH, MCP_PATH } from "#/utils/extension-paths";
const tabs = [
  {
    tab: "skills",
    to: EXTENSIONS_PATH,
    label: I18nKey.SKILLREG$TITLE,
    icon: <SkillsIcon width={16} height={16} aria-hidden />,
  },
  {
    tab: "mcp",
    to: MCP_PATH,
    label: I18nKey.SETTINGS$MCP_TITLE,
    icon: <ServerProcessIcon width={16} height={16} aria-hidden />,
  },
] as const;

type ExtensionTab = (typeof tabs)[number]["tab"];

export const extensionTab = (path: string): ExtensionTab =>
  path === MCP_PATH ? "mcp" : "skills";

export const extensionTabId = (tab: ExtensionTab) => `extensions-tab-${tab}`;

export function ExtensionsNavigationLinks() {
  const { t } = useTranslation("nexus");
  const { currentPath, navigate } = useNavigation();
  const active = extensionTab(currentPath);
  const list = useRef<HTMLDivElement>(null);
  const focusAfterSwitch = useRef(false);

  useLayoutEffect(() => {
    if (!focusAfterSwitch.current) return;
    list.current?.querySelector<HTMLElement>('[aria-selected="true"]')?.focus();
    focusAfterSwitch.current = false;
  }, [active]);

  function handleKey(
    event: KeyboardEvent<HTMLAnchorElement>,
    current: ExtensionTab,
  ) {
    if (["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) {
      event.preventDefault();
      const target =
        event.key === "Home" || (event.key !== "End" && current === "mcp")
          ? "skills"
          : "mcp";
      list.current
        ?.querySelector<HTMLElement>(`#${extensionTabId(target)}`)
        ?.focus();
    } else if (event.key === " " || event.key === "Enter") {
      event.preventDefault();
      if (current === active) return;
      const target = tabs.find((item) => item.tab === current);
      if (target) {
        focusAfterSwitch.current = true;
        navigate(target.to);
      }
    }
  }

  return (
    <div
      ref={list}
      role="tablist"
      aria-label={t(I18nKey.NAV$CUSTOMIZE)}
      className="flex gap-2 border-b border-border"
    >
      {tabs.map((item) => (
        <NavigationLink
          key={item.tab}
          to={item.to}
          end
          id={extensionTabId(item.tab)}
          data-testid={extensionTabId(item.tab)}
          role="tab"
          aria-selected={active === item.tab}
          aria-controls="extensions-tabpanel"
          aria-current={false}
          tabIndex={active === item.tab ? 0 : -1}
          onKeyDown={(event) => handleKey(event, item.tab)}
          className={cn(
            "flex min-h-10 items-center gap-2 whitespace-nowrap border-b-2 border-transparent px-3 text-sm text-muted hover:text-contrast focus-visible:outline-2 focus-visible:outline-primary",
            active === item.tab &&
              "border-contrast font-semibold text-contrast",
          )}
        >
          <span className="shrink-0">{item.icon}</span>
          {t(item.label)}
        </NavigationLink>
      ))}
    </div>
  );
}
