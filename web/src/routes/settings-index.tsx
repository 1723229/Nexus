import { Navigate, useLocation } from "react-router";
import {
  SETTINGS_COMPACT_MAX_WIDTH,
  useBreakpoint,
} from "#/hooks/use-breakpoint";
import { useSettingsNavItems } from "#/hooks/use-settings-nav-items";
import { SettingsMobileHub } from "#/components/features/settings/settings-mobile-hub";

export default function SettingsIndex() {
  const manage = useLocation().pathname.startsWith("/manage");
  const isMobile = useBreakpoint(SETTINGS_COMPACT_MAX_WIDTH);
  const navigationItems = useSettingsNavItems();

  if (isMobile) {
    return <SettingsMobileHub navigationItems={navigationItems} />;
  }

  return (
    <Navigate to={manage ? "/manage/executors" : "/settings/account"} replace />
  );
}
