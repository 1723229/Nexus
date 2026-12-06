import styles from "#/components/features/chat/composer.module.css";
import { MatrixLoader } from "#/components/shared/MatrixLoader";
import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";
import { cn } from "#/utils/utils";

export interface ChatSendButtonProps {
  buttonClassName: string;
  handleSubmit: () => void;
  disabled: boolean;
  isPending?: boolean;
  stopping?: boolean;
}

export function ChatSendButton({
  buttonClassName,
  handleSubmit,
  disabled,
  isPending = false,
  stopping = false,
}: ChatSendButtonProps) {
  const { t } = useTranslation("nexus");
  const label = t(
    stopping
      ? I18nKey.BUTTON$STOP
      : I18nKey.CHAT_INTERFACE$TOOLTIP_SEND_MESSAGE,
  );

  return (
    <button
      type="button"
      className={cn(styles.send, stopping && styles.stop, buttonClassName)}
      data-testid={stopping ? "stop-button" : "submit-button"}
      onClick={handleSubmit}
      disabled={disabled}
      aria-busy={isPending}
      aria-label={label}
      title={label}
    >
      {stopping ? (
        <svg
          data-testid="stop-glyph"
          viewBox="0 0 32 32"
          fill="currentColor"
          aria-hidden
        >
          <rect x="10" y="10" width="12" height="12" rx="2" />
        </svg>
      ) : isPending ? (
        <span data-testid="submit-button-pending-icon">
          <MatrixLoader size={18} />
        </span>
      ) : (
        <svg viewBox="0 0 32 32" fill="currentColor" aria-hidden>
          <rect
            x="16.1284"
            y="9"
            width="2.01621"
            height="10.081"
            rx="1.0081"
            transform="rotate(45 16.1284 9)"
          />
          <rect
            x="23.2568"
            y="16.1289"
            width="2.01621"
            height="10.081"
            rx="1.0081"
            transform="rotate(135 23.2568 16.1289)"
          />
          <rect
            x="17.0573"
            y="22"
            width="2"
            height="12"
            rx="1"
            transform="rotate(-180 17.0573 22)"
          />
        </svg>
      )}
    </button>
  );
}
