import { useTranslation } from "react-i18next";
import CheckmarkIcon from "#/icons/checkmark.svg?react";
import CopyIcon from "#/icons/copy.svg?react";
import { I18nKey } from "#/i18n/declaration";

interface CopyToClipboardButtonProps {
  isHidden: boolean;
  isDisabled: boolean;
  onClick: () => void;
  mode: "copy" | "copied";
  className?: string;
  copyLabel?: string;
}

export function CopyToClipboardButton({
  isHidden,
  isDisabled,
  onClick,
  mode,
  className = "button-base p-1 cursor-pointer",
  copyLabel,
}: CopyToClipboardButtonProps) {
  const { t } = useTranslation("nexus");
  const label =
    mode === "copied"
      ? t(I18nKey.BUTTON$COPIED)
      : (copyLabel ?? t(I18nKey.BUTTON$COPY));
  return (
    <button
      hidden={isHidden}
      disabled={isDisabled}
      data-testid="copy-to-clipboard"
      type="button"
      onClick={onClick}
      aria-label={label}
      title={label}
      className={className}
    >
      {mode === "copy" && <CopyIcon width={15} height={15} />}
      {mode === "copied" && <CheckmarkIcon width={15} height={15} />}
    </button>
  );
}
