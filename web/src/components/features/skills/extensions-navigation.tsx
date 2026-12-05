import { useTranslation } from "react-i18next";
import { CompactSectionNavigation } from "#/components/shared/compact-section-navigation";
import { useNavigation } from "#/context/navigation-context";
import { NavigationLink } from "#/components/shared/navigation-link";
import { cn } from "#/utils/utils";
import SkillsIcon from "#/icons/skills.svg?react";
import ServerProcessIcon from "#/icons/server-process.svg?react";
import {
  SIDEBAR_ROW_INTERACTIVE_CLASS,
  sidebarNavRowClassName,
} from "#/components/features/sidebar/sidebar-layout";
import { I18nKey } from "#/i18n/declaration";

interface ExtensionNavItem {
  to: string;
  label: I18nKey;
  icon: React.ReactElement;
  end?: boolean;
  comingSoon?: boolean;
}

export const EXTENSIONS_NAV_ITEMS: ExtensionNavItem[] = [
  {
    to: "/mcp",
    label: I18nKey.SETTINGS$MCP_TITLE,
    icon: <ServerProcessIcon width={16} height={16} />,
    end: true,
  },
  {
    to: "/skills",
    label: I18nKey.SKILLREG$TITLE,
    icon: <SkillsIcon width={16} height={16} aria-hidden="true" />,
    end: true,
  },
];

export function ExtensionsNavigation() {
  const { t } = useTranslation("nexus");

  return (
    <aside
      data-testid="extensions-navbar-desktop"
      className="hidden lg:flex lg:w-65 lg:shrink-0 lg:flex-col lg:gap-2 lg:sticky lg:top-8 lg:self-start"
    >
      <span className="px-2 text-sm font-normal text-contrast">
        {t(I18nKey.NAV$CUSTOMIZE)}
      </span>
      <ExtensionsNavigationLinks />
    </aside>
  );
}

export function ExtensionsNavigationLinks() {
  const { t } = useTranslation("nexus");
  return (
    <div className="flex flex-col gap-0.5 pt-0.5">
      {EXTENSIONS_NAV_ITEMS.map((item) => (
        <NavigationLink
          key={item.to}
          to={item.to}
          end={item.end}
          data-testid={`sidebar-extensions-${item.to}`}
          className={({ isActive }) =>
            cn(
              sidebarNavRowClassName(),
              "truncate",
              isActive
                ? SIDEBAR_ROW_INTERACTIVE_CLASS.active
                : SIDEBAR_ROW_INTERACTIVE_CLASS.idle,
            )
          }
        >
          <span className="shrink-0 flex items-center justify-center">
            {item.icon}
          </span>
          <span className="truncate">{t(item.label)}</span>
          {item.comingSoon && (
            <span className="ml-auto shrink-0 rounded-full border border-contrast/20 bg-contrast/5 px-1.5 py-0.5 text-3xs font-medium text-text-dim">
              {t(I18nKey.NAV$COMING_SOON)}
            </span>
          )}
        </NavigationLink>
      ))}
    </div>
  );
}

export function ExtensionsCompactNavigation() {
  const { t } = useTranslation("nexus");
  const { currentPath } = useNavigation();
  const currentItem = EXTENSIONS_NAV_ITEMS.find(
    (item) => currentPath === item.to || currentPath.startsWith(`${item.to}/`),
  );

  return (
    <CompactSectionNavigation
      label={t(I18nKey.NAV$CUSTOMIZE)}
      currentLabel={currentItem ? t(currentItem.label) : undefined}
      testId="extensions-compact-navigation"
    >
      <ExtensionsNavigationLinks />
    </CompactSectionNavigation>
  );
}
