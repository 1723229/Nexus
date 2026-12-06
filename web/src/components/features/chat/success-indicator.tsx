import { FaClock } from "react-icons/fa";
import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";
import { ObservationResultStatus } from "#/components/conversation-events/chat/event-content-helpers/get-observation-result";

interface SuccessIndicatorProps {
  status: ObservationResultStatus;
}

export function SuccessIndicator({ status }: SuccessIndicatorProps) {
  const { t } = useTranslation("nexus");
  if (status === "timeout")
    return (
      <FaClock
        data-testid="status-icon"
        aria-label={t(I18nKey.HOOKS_MODAL$TIMEOUT)}
        className="h-4 w-4 shrink-0 fill-feedback-warning"
      />
    );
  return (
    <span
      className={
        status === "success"
          ? "shrink-0 text-xs text-feedback-success"
          : "shrink-0 text-xs text-danger"
      }
    >
      {t(status === "success" ? I18nKey.COMMON$FINISHED : I18nKey.COMMON$ERROR)}
    </span>
  );
}
