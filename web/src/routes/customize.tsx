import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";
import { ExtensionsNavigationLinks } from "#/components/features/skills/extensions-navigation";

export default function Customize() {
  const { t } = useTranslation("nexus");
  return (
    <main className="mx-auto w-full max-w-xl p-6">
      <h1 className="mb-4 text-xl font-semibold">{t(I18nKey.NAV$CUSTOMIZE)}</h1>
      <ExtensionsNavigationLinks />
    </main>
  );
}
