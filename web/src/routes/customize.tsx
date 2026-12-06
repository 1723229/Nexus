import { useTranslation } from "react-i18next";
import { Outlet } from "react-router";
import { I18nKey } from "#/i18n/declaration";
import {
  ExtensionsNavigationLinks,
  extensionTab,
  extensionTabId,
} from "#/components/features/skills/extensions-navigation";
import { useNavigation } from "#/context/navigation-context";

export default function Customize() {
  const { t } = useTranslation("nexus");
  const { currentPath } = useNavigation();
  const tab = extensionTab(currentPath);
  return (
    <div className="flex h-full min-h-0 min-w-0 flex-col">
      <header className="px-4 pt-5 lg:px-6 lg:pt-8">
        <h1 className="mb-3 text-lg font-semibold tracking-tight">
          {t(I18nKey.NAV$CUSTOMIZE)}
        </h1>
        <ExtensionsNavigationLinks />
      </header>
      <div
        id="extensions-tabpanel"
        role="tabpanel"
        aria-labelledby={extensionTabId(tab)}
        className="min-h-0 min-w-0 flex-1"
      >
        <Outlet />
      </div>
    </div>
  );
}
