import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { HttpError } from "@nexus/client";
import AuthService, {
  type SessionUser,
} from "#/api/auth-service/auth-service.api";
import { I18nKey } from "#/i18n/declaration";
import { BrandButton } from "./brand-button";
import { SettingsInput } from "./settings-input";

export function AccountEmailSettings({ user }: { user: SessionUser }) {
  const { t } = useTranslation("nexus");
  const [verifying, setVerifying] = useState(false);
  const [changing, setChanging] = useState(false);
  const [verification, setVerification] = useState<I18nKey | null>(null);
  const [change, setChange] = useState<I18nKey | null>(null);
  const verified = user.email_verified === true;

  const requestError = (error: unknown) =>
    error instanceof HttpError && error.status === 429
      ? I18nKey.LOGIN$WAIT_AND_RETRY
      : I18nKey.ACCOUNT$FAILED;

  async function verify() {
    if (verifying) return;
    setVerifying(true);
    setVerification(null);
    try {
      await AuthService.requestEmailVerification(user.email);
      setVerification(I18nKey.ACCOUNT$CHECK_EMAIL);
    } catch (error) {
      setVerification(requestError(error));
    } finally {
      setVerifying(false);
    }
  }

  async function requestChange(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (changing) return;
    const form = event.currentTarget;
    const fields = new FormData(form);
    setChanging(true);
    setChange(null);
    try {
      await AuthService.requestEmailChange(
        String(fields.get("new_email") ?? "").trim(),
        String(fields.get("password") ?? ""),
      );
      form.reset();
      setChange(I18nKey.ACCOUNT$CHECK_EMAIL);
    } catch (error) {
      setChange(requestError(error));
    } finally {
      setChanging(false);
    }
  }

  return (
    <section className="mt-1 grid gap-3">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className="break-all text-muted">{user.email}</span>
        <span
          data-testid="account-email-status"
          data-verified={verified}
          className="rounded-full bg-surface-raised px-2.5 py-0.5 text-xs"
        >
          {t(
            verified
              ? I18nKey.ACCOUNT$EMAIL_VERIFIED
              : I18nKey.ACCOUNT$EMAIL_UNVERIFIED,
          )}
        </span>
        {!verified && (
          <BrandButton
            type="button"
            variant="secondary"
            testId="account-email-verify"
            isDisabled={verifying}
            aria-busy={verifying}
            onClick={() => void verify()}
          >
            {t(I18nKey.LOGIN$VERIFY_EMAIL)}
          </BrandButton>
        )}
      </div>
      {verification && (
        <p
          role={
            verification === I18nKey.ACCOUNT$CHECK_EMAIL ? "status" : "alert"
          }
        >
          {t(verification)}
        </p>
      )}
      <details className="max-w-sm rounded-xl border border-border px-4 py-3">
        <summary className="cursor-pointer text-sm font-medium">
          {t(I18nKey.ACCOUNT$CHANGE_EMAIL)}
        </summary>
        <form
          data-testid="account-email-change"
          onSubmit={(event) => void requestChange(event)}
          className="mt-4 grid gap-3"
        >
          <SettingsInput
            label={t(I18nKey.ACCOUNT$NEW_EMAIL)}
            name="new_email"
            type="email"
            autoComplete="email"
            required
          />
          <SettingsInput
            label={t(I18nKey.ACCOUNT$CURRENT_PASSWORD)}
            name="password"
            type="password"
            autoComplete="current-password"
            required
          />
          <BrandButton
            variant="secondary"
            type="submit"
            isDisabled={changing}
            aria-busy={changing}
          >
            {t(I18nKey.ACCOUNT$CHANGE_EMAIL)}
          </BrandButton>
          {change && (
            <p
              role={change === I18nKey.ACCOUNT$CHECK_EMAIL ? "status" : "alert"}
            >
              {t(change)}
            </p>
          )}
        </form>
      </details>
    </section>
  );
}
