import { CompactSectionNavigation } from "#/components/shared/compact-section-navigation";
import { useNavigation } from "#/context/navigation-context";
import { useTranslation } from "react-i18next";
import { cn } from "#/utils/utils";
import { Typography } from "#/ui/typography";
import { I18nKey } from "#/i18n/declaration";
import { SettingsNavRenderedItem } from "#/hooks/use-settings-nav-items";
import { SidebarNavLink } from "#/components/features/sidebar/sidebar-nav-link";

interface SettingsDesktopSidebarProps {
  navigationItems: SettingsNavRenderedItem[];
}

/**
 * Desktop sidebar — sibling of the scrolling main column (same pattern as
 * {@link ExtensionsNavigation}). Mobile drawer stays `position: fixed` outside
 * this row in the layout.
 */
export function SettingsDesktopSidebar({
  navigationItems,
}: SettingsDesktopSidebarProps) {
  const { t } = useTranslation("nexus");

  return (
    <aside
      data-testid="settings-navbar-desktop"
      className={cn(
        "hidden lg:flex lg:w-56 lg:shrink-0 lg:flex-col lg:gap-3",
        "lg:sticky lg:top-8 lg:self-start lg:pl-6",
      )}
    >
      <Typography.Text className="px-2.5 text-base font-semibold tracking-tight text-contrast">
        {t(
          navigationItems.some(
            (entry) => entry.type === "item" && entry.item.adminOnly,
          )
            ? I18nKey.ACCOUNT$MANAGE
            : I18nKey.ACCOUNT$PERSONAL,
        )}
      </Typography.Text>
      <SettingsNavigationLinks navigationItems={navigationItems} />
    </aside>
  );
}

function SettingsNavigationLinks({
  navigationItems,
}: SettingsDesktopSidebarProps) {
  const { t } = useTranslation("nexus");
  const desktopNavItems = navigationItems.filter(
    (item): item is Extract<SettingsNavRenderedItem, { type: "item" }> =>
      item.type === "item",
  );
  return (
    <div className="flex flex-col gap-0.5 pt-0.5">
      {desktopNavItems.map((renderedItem) => (
        <SidebarNavLink
          key={renderedItem.item.to}
          to={renderedItem.item.to}
          label={t(renderedItem.item.text as I18nKey)}
          testId={`sidebar-settings-${renderedItem.item.to}`}
          icon={renderedItem.item.icon}
        />
      ))}
    </div>
  );
}

export function SettingsCompactNavigation({
  navigationItems,
}: SettingsDesktopSidebarProps) {
  const { t } = useTranslation("nexus");
  const { currentPath } = useNavigation();
  const currentItem = navigationItems.find(
    (item) =>
      item.type === "item" &&
      (item.item.to === currentPath ||
        currentPath.startsWith(`${item.item.to}/`)),
  );

  return (
    <CompactSectionNavigation
      label={t(
        navigationItems.some(
          (entry) => entry.type === "item" && entry.item.adminOnly,
        )
          ? I18nKey.ACCOUNT$MANAGE
          : I18nKey.ACCOUNT$PERSONAL,
      )}
      currentLabel={
        currentItem?.type === "item"
          ? t(currentItem.item.text as I18nKey)
          : undefined
      }
      testId="settings-compact-navigation"
    >
      <SettingsNavigationLinks navigationItems={navigationItems} />
    </CompactSectionNavigation>
  );
}
