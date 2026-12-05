import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";
import { BrandButton } from "#/components/features/settings/brand-button";
import { LoadingSpinner } from "./loading-spinner";

export function QueryFeedback({ onRetry }: { onRetry?: () => void }) {
  const { t } = useTranslation("nexus");

  if (onRetry) {
    return (
      <div className="flex flex-wrap items-center gap-3 rounded-lg border border-border bg-surface-raised p-3">
        <p role="alert" className="min-w-0 text-sm text-feedback-error">
          {t(I18nKey.ERROR$GENERIC)}
        </p>
        <BrandButton type="button" variant="secondary" onClick={onRetry}>
          {t(I18nKey.LAUNCH$TRY_AGAIN)}
        </BrandButton>
      </div>
    );
  }

  return (
    <div role="status" className="flex min-h-20 items-center justify-center">
      <span className="sr-only">{t(I18nKey.HOME$LOADING)}</span>
      <LoadingSpinner size="small" />
    </div>
  );
}
