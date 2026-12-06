import { useTranslation } from "react-i18next";
import { NavigationLink } from "#/components/shared/navigation-link";
import { I18nKey } from "#/i18n/declaration";

const sections = [
  ["/manage/executors", I18nKey.ACCOUNT$EXECUTORS],
  ["/manage/models", I18nKey.MODEL$PROVIDERS],
] as const;

export function ModelManagementNavigation() {
  const { t } = useTranslation("nexus");
  return (
    <nav
      aria-label={t(I18nKey.ACCOUNT$MANAGE)}
      className="grid grid-cols-2 rounded-full bg-surface-raised p-1 text-center text-sm font-medium text-muted"
    >
      {sections.map(([path, key]) => (
        <NavigationLink
          key={path}
          to={path}
          className="rounded-full px-2 py-2 hover:text-contrast aria-[current=page]:bg-canvas-base aria-[current=page]:text-contrast aria-[current=page]:shadow-sm"
        >
          {t(key)}
        </NavigationLink>
      ))}
    </nav>
  );
}
