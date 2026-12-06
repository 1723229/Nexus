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
  disabled = false,
}: {
  value: ScopeFilter;
  disabled?: boolean;
  onChange: (value: ScopeFilter) => void;
}) {
  const { t } = useTranslation("nexus");

  return (
    <div
      role="group"
      aria-label={t(I18nKey.MCP$SCOPE_LABEL)}
      className="flex w-fit max-w-full flex-wrap gap-2"
    >
      {options.map(({ scope, label }) => (
        <button
          key={scope}
          type="button"
          disabled={disabled}
          aria-pressed={value === scope}
          onClick={() => onChange(scope)}
          className={cn(
            "min-h-8 rounded-full border border-transparent px-3 text-sm font-semibold focus-visible:outline-2 focus-visible:outline-primary disabled:opacity-60",
            value === scope
              ? "border-border-subtle bg-background text-contrast shadow-sm"
              : "text-muted hover:bg-surface-raised",
          )}
        >
          {t(label)}
        </button>
      ))}
    </div>
  );
}
