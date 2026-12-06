import { I18nKey } from "#/i18n/declaration";
import { useTranslation } from "react-i18next";
import { useColorTheme } from "#/hooks/use-color-theme";
import {
  AVAILABLE_COLOR_THEMES,
  COLOR_THEMES,
  setColorTheme,
} from "#/themes/color-themes";

export default function Appearance() {
  const selected = useColorTheme();
  const { t } = useTranslation("nexus");
  return (
    <fieldset>
      <legend className="mb-3 text-sm font-medium">
        {t(I18nKey.ACCOUNT$THEME)}
      </legend>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        {AVAILABLE_COLOR_THEMES.map(({ key, label }) => (
          <label
            key={key}
            className="cursor-pointer rounded-xl border border-border p-3 has-[:checked]:border-contrast"
          >
            <span
              aria-hidden
              className="mb-3 flex h-12 gap-1 overflow-hidden rounded-md"
            >
              {[950, 800, 600, 300].map((shade) => (
                <i
                  key={shade}
                  className="flex-1"
                  style={{
                    backgroundColor:
                      COLOR_THEMES[key].scale[`--cool-grey-${shade}`] ??
                      `var(--cool-grey-${shade})`,
                  }}
                />
              ))}
            </span>
            <span className="flex items-center gap-2 text-sm">
              <input
                type="radio"
                name="theme"
                checked={selected === key}
                onChange={() => setColorTheme(key)}
              />
              {label}
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}
