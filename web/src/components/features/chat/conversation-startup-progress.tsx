import { ActivityIndicator } from "./delayed-activity";
import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";

interface Props {
  error?: string | null;
  /** Timing or capacity, not the request itself: the same message can succeed later. */
  retryable?: boolean;
  onEdit?: () => void;
}

/** Shows that the sandbox is starting, or why it could not. */
export function ConversationStartupProgress({
  error,
  retryable,
  onEdit,
}: Props) {
  const { t } = useTranslation("nexus");
  return (
    <div className="mt-2 w-full" data-testid="conversation-startup-progress">
      {error ? (
        <>
          <p
            role="alert"
            className="whitespace-pre-wrap break-words text-sm text-status-error"
          >
            {error}
          </p>
          {retryable ? (
            <p className="mt-1 text-sm text-muted">
              {t(I18nKey.NEWCHAT$RETRY_HINT)}
            </p>
          ) : null}
          {onEdit ? (
            <div className="flex flex-wrap items-center gap-2 py-2">
              <button
                type="button"
                className="button-base rounded-md border border-border px-3 py-1.5"
                onClick={onEdit}
              >
                {t(I18nKey.COMMON$BACK)}
              </button>
            </div>
          ) : null}
        </>
      ) : (
        <ActivityIndicator label={t(I18nKey.NEWCHAT$STARTING_HINT)} />
      )}
    </div>
  );
}
