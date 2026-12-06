import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";
import { cn, isApplePlatform } from "#/utils/utils";
import { StyledTooltip } from "./buttons/styled-tooltip";

const SHORTCUT_HINTS = {
  apple: { confirm: "⌘↩", reject: "⇧⌘⌫" },
  other: { confirm: "Ctrl+↩", reject: "Ctrl+⇧+⌫" },
} as const;

interface ActionTooltipProps {
  type: "confirm" | "reject";
  onClick: () => void;
}

export function ActionTooltip({ type, onClick }: ActionTooltipProps) {
  const { t } = useTranslation("nexus");

  const isConfirm = type === "confirm";

  const ariaLabel = isConfirm
    ? t(I18nKey.ACTION$CONFIRM)
    : t(I18nKey.ACTION$REJECT);

  const content = isConfirm
    ? t(I18nKey.CHAT_INTERFACE$USER_CONFIRMED)
    : t(I18nKey.CHAT_INTERFACE$USER_REJECTED);

  const shortcutHint = SHORTCUT_HINTS[isApplePlatform() ? "apple" : "other"];

  const buttonShortcut = isConfirm ? shortcutHint.confirm : shortcutHint.reject;

  return (
    <StyledTooltip closeDelay={100} content={content}>
      <button
        data-testid={`action-${type}-button`}
        type="button"
        aria-label={ariaLabel}
        className={cn(
          "inline-flex items-center gap-1 whitespace-nowrap rounded px-2 h-6.5 text-sm font-normal leading-5 cursor-pointer hover:opacity-80 [@media(pointer:coarse)]:min-h-11",
          type === "confirm"
            ? "bg-tertiary text-contrast"
            : "bg-contrast text-canvas-base",
        )}
        onClick={onClick}
      >
        <span>{ariaLabel}</span>
        {/* Phones have no hardware keyboard and too little width for the hint. */}
        <span className="hidden sm:inline">{buttonShortcut}</span>
      </button>
    </StyledTooltip>
  );
}
