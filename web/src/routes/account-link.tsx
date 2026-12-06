import React from "react";
import { AccountLayout } from "#/components/features/auth/account-layout";
import { Link, useLocation, useSearchParams } from "react-router";
import { useTranslation } from "react-i18next";
import { useQueryClient } from "@tanstack/react-query";
import { HttpError } from "@nexus/client";
import AuthService from "#/api/auth-service/auth-service.api";
import { CURRENT_USER_QUERY_KEY } from "#/hooks/query/use-current-user";
import { I18nKey } from "#/i18n/declaration";
import { BrandButton } from "#/components/features/settings/brand-button";
import { SettingsInput } from "#/components/features/settings/settings-input";

const titles = {
  "verify-email": I18nKey.LOGIN$VERIFY_EMAIL,
  "confirm-email-change": I18nKey.LOGIN$CONFIRM_EMAIL_CHANGE,
  "reset-password": I18nKey.LOGIN$RESET_PASSWORD,
  "forgot-password": I18nKey.LOGIN$FORGOT_PASSWORD,
} as const;

export default function AccountLink() {
  const { pathname } = useLocation();
  const [params] = useSearchParams();
  const kind = pathname.split("/")[1] as keyof typeof titles;
  const token = params.get("token") ?? "";
  return <AccountForm key={kind + token} kind={kind} token={token} />;
}

function AccountForm({
  kind,
  token,
}: {
  kind: keyof typeof titles;
  token: string;
}) {
  const { t } = useTranslation("nexus");
  const client = useQueryClient();
  const [pending, setPending] = React.useState(false);
  const [done, setDone] = React.useState(false);
  const missingToken = kind !== "forgot-password" && !token;
  const [error, setError] = React.useState("");
  const title = t(titles[kind]);

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending || missingToken) return;
    const fields = new FormData(event.currentTarget);
    setPending(true);
    setError("");
    try {
      if (kind === "forgot-password") {
        await AuthService.requestPasswordReset(
          String(fields.get("email")).trim(),
        );
      } else {
        await AuthService.confirmAccountLink(
          kind,
          token,
          String(fields.get("password") ?? ""),
        );
        await client.invalidateQueries({ queryKey: CURRENT_USER_QUERY_KEY });
      }
      setDone(true);
    } catch (err) {
      setError(
        err instanceof HttpError && err.status === 400
          ? t(I18nKey.LOGIN$INVALID_LINK)
          : (err instanceof HttpError &&
              typeof err.detail === "string" &&
              err.detail) ||
              t(I18nKey.ERROR$GENERIC),
      );
    } finally {
      setPending(false);
    }
  }
  return (
    <AccountLayout>
      <form onSubmit={submit} className="flex w-full max-w-110 flex-col gap-4">
        <h1 className="mb-3 text-center text-title font-bold leading-tight tracking-tight">
          {title}
        </h1>
        {done ? (
          <p role="status">
            {t(
              kind === "forgot-password"
                ? I18nKey.LOGIN$RESET_SENT
                : I18nKey.LOGIN$CONFIRMED,
            )}
          </p>
        ) : (
          <>
            {kind === "forgot-password" && (
              <SettingsInput
                name="email"
                type="email"
                label={t(I18nKey.LOGIN$EMAIL)}
                required
              />
            )}
            {kind === "reset-password" && !missingToken && (
              <SettingsInput
                name="password"
                type="password"
                autoComplete="new-password"
                label={t(I18nKey.LOGIN$NEW_PASSWORD)}
                required
              />
            )}
            {(error || missingToken) && (
              <p role="alert">{error || t(I18nKey.LOGIN$INVALID_LINK)}</p>
            )}
            {!missingToken && (
              <BrandButton type="submit" variant="primary" isDisabled={pending}>
                {title}
              </BrandButton>
            )}
          </>
        )}
        <Link className="text-center text-sm underline" to="/login">
          {t(I18nKey.LOGIN$TITLE)}
        </Link>
      </form>
    </AccountLayout>
  );
}
