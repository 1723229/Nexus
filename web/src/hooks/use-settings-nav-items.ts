import { useLocation } from "react-router";
import { useMemo } from "react";
import { OSS_NAV_ITEMS, SettingsNavItem } from "#/constants/settings-nav";
import { I18nKey } from "#/i18n/declaration";
import { useCurrentUser } from "#/hooks/query/use-current-user";

export type SettingsNavRenderedItem =
  | {
      type: "item";
      item: SettingsNavItem;
    }
  | { type: "header"; text: I18nKey }
  | { type: "divider" };

/** The pages of Settings, in the order the navigation lists them; the platform's own are for administrators. */
export function useSettingsNavItems(): SettingsNavRenderedItem[] {
  const { data: user } = useCurrentUser();
  const isAdmin = user?.is_superuser === true;

  const management = useLocation().pathname.startsWith("/manage");
  return useMemo(
    () =>
      OSS_NAV_ITEMS.filter((item) =>
        management ? isAdmin && item.adminOnly : !item.adminOnly,
      ).map((item) => ({ type: "item" as const, item })),
    [isAdmin, management],
  );
}
