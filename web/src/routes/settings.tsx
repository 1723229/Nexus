import { useMemo, useState } from "react";
import { useCurrentUser } from "#/hooks/query/use-current-user";
import { Navigate, Outlet, useLocation, useMatches } from "react-router";
import { useTranslation } from "react-i18next";
import { SettingsLayout } from "#/components/features/settings";
import {
  SETTINGS_COMPACT_MAX_WIDTH,
  useBreakpoint,
} from "#/hooks/use-breakpoint";
import { useSettingsNavItems } from "#/hooks/use-settings-nav-items";
import { OSS_NAV_ITEMS } from "#/constants/settings-nav";
import { SettingsSectionHeaderProvider } from "#/contexts/settings-section-header-context";

const modelSettingsPaths = new Set([
  "/manage/models",
  "/manage/executors",
  "/settings/llm",
]);

function SettingsScreen() {
  const { t } = useTranslation("nexus");
  const location = useLocation();
  const user = useCurrentUser();
  const management = location.pathname.startsWith("/manage");
  const matches = useMatches();
  const navItems = useSettingsNavItems();
  const isMobile = useBreakpoint(SETTINGS_COMPACT_MAX_WIDTH);
  const [hideSectionHeader, setHideSectionHeader] = useState(false);

  const { currentSectionTitle, currentSectionSubtitle } = useMemo(() => {
    // Resolve from the full list, not the listed subset, so a page that is
    // reachable but unlisted still gets its own title.
    const currentItem = OSS_NAV_ITEMS.find(
      (item) =>
        item.to === location.pathname ||
        location.pathname.startsWith(`${item.to}/`),
    );
    if (currentItem) {
      return {
        currentSectionTitle: currentItem.text,
        currentSectionSubtitle: currentItem.subtitle,
      };
    }
    const firstItem = navItems.find((item) => item.type === "item");
    if (firstItem?.type === "item") {
      return {
        currentSectionTitle: firstItem.item.text,
        currentSectionSubtitle: firstItem.item.subtitle,
      };
    }
    return {
      currentSectionTitle: "SETTINGS$TITLE",
      currentSectionSubtitle: null as string | null,
    };
  }, [navItems, location.pathname]);

  const routeHandle = matches.find((m) => m.pathname === location.pathname)
    ?.handle as { hideTitle?: boolean } | undefined;
  const isMobileHub =
    isMobile && ["/settings", "/manage"].includes(location.pathname);
  const shouldHideTitle =
    routeHandle?.hideTitle === true || isMobileHub || hideSectionHeader;

  if (management && user.data?.is_superuser !== true)
    return <Navigate to="/conversations" replace />;

  // SettingsLayout renders the page's only <main> landmark (#17909). Its
  // h-full needs this definite height, as Customize roots provide: below lg,
  // main then fills the column and scrolls, and popovers inside it are not
  // clipped on short pages (#18255).
  return (
    <div data-testid="settings-screen" className="h-full min-h-0">
      <SettingsSectionHeaderProvider
        setHideSectionHeader={setHideSectionHeader}
      >
        <SettingsLayout
          navigationItems={navItems}
          wideContent={modelSettingsPaths.has(location.pathname)}
        >
          <div className="flex flex-col gap-6 pb-8">
            {!shouldHideTitle && (
              <header className="space-y-2">
                <h1 className="text-3xl font-bold leading-tight tracking-tight text-contrast">
                  {t(currentSectionTitle)}
                </h1>
                {currentSectionSubtitle ? (
                  <p
                    data-testid="settings-page-subtitle"
                    className="text-sm leading-5 text-tertiary-light"
                  >
                    {t(currentSectionSubtitle)}
                  </p>
                ) : null}
              </header>
            )}
            <Outlet />
          </div>
        </SettingsLayout>
      </SettingsSectionHeaderProvider>
    </div>
  );
}

export default SettingsScreen;
