import { I18nKey } from "#/i18n/declaration";

export function skillStarterPrompt(
  t: (key: I18nKey.RESOURCE$USE_NAME_TO, params: { name: string }) => string,
  name: string,
  triggers?: string[],
) {
  return (
    triggers?.find((text) => text.trim()) ??
    t(I18nKey.RESOURCE$USE_NAME_TO, { name })
  );
}
