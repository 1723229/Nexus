import React from "react";
import { LoaderCircle } from "lucide-react";
import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";

/** Past this, the sandbox is slower to come back than usual and the page says so. */
export const OPENING_SLOW_AFTER_MS = 20_000;

/**
 * What a conversation shows while its sandbox is put back after sitting idle.
 * The history is safe the whole time; only the running workspace is returning.
 */
export function ConversationOpening() {
  const { t } = useTranslation("nexus");
  const [slow, setSlow] = React.useState(false);

  React.useEffect(() => {
    const timer = window.setTimeout(() => setSlow(true), OPENING_SLOW_AFTER_MS);
    return () => window.clearTimeout(timer);
  }, []);

  return (
    <div className="flex h-full min-h-0 w-full items-center justify-center">
      <div
        role="status"
        aria-busy
        data-testid="conversation-opening"
        className="flex max-w-lg flex-col items-center gap-2 px-4 text-center"
      >
        <div className="flex items-center gap-2 text-sm text-contrast">
          <LoaderCircle
            aria-hidden="true"
            className="h-4 w-4 shrink-0 animate-spin motion-reduce:animate-none"
          />
          <span>{t(I18nKey.CONVERSATION$OPENING_RUNTIME)}</span>
        </div>
        <p className="text-xs text-muted">
          {t(
            slow
              ? I18nKey.CONVERSATION$OPENING_RUNTIME_SLOW
              : I18nKey.CONVERSATION$OPENING_RUNTIME_HINT,
          )}
        </p>
      </div>
    </div>
  );
}
