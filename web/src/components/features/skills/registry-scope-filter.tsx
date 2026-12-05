import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";
import { cn } from "#/utils/utils";

const options = [
  { scope: "all", label: I18nKey.SETTINGS$ALL },
  { scope: "global", label: I18nKey.MCP$SCOPE_BADGE_GLOBAL },
  { scope: "user", label: I18nKey.MCP$SCOPE_BADGE_USER },
] as const;

export type ScopeFilter = (typeof options)[number]["scope"];

export function RegistryScopeFilter({
  value,
  onChange,
}: {
  value: ScopeFilter;
  onChange: (value: ScopeFilter) => void;
}) {
  const { t } = useTranslation("nexus");

  return (
    <div
      role="group"
      aria-label={t(I18nKey.MCP$SCOPE_LABEL)}
      className="flex w-fit max-w-full flex-wrap gap-1 rounded-lg border border-border bg-surface-raised p-1"
    >
      {options.map(({ scope, label }) => (
        <button
          key={scope}
          type="button"
          aria-pressed={value === scope}
          onClick={() => onChange(scope)}
          className={cn(
            "min-h-8 rounded-md px-3 text-sm font-medium focus-visible:outline-2 focus-visible:outline-primary",
            value === scope
              ? "bg-primary text-on-accent"
              : "text-contrast hover:bg-interactive-hover",
          )}
        >
          {t(label)}
        </button>
      ))}
    </div>
  );
}
