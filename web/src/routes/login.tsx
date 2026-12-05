import React from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { useTranslation } from "react-i18next";
import { useQueryClient } from "@tanstack/react-query";
import { I18nKey } from "#/i18n/declaration";
import AuthService from "#/api/auth-service/auth-service.api";
import { CURRENT_USER_QUERY_KEY } from "#/hooks/query/use-current-user";
import { BrandButton } from "#/components/features/settings/brand-button";
import { SettingsInput } from "#/components/features/settings/settings-input";

/** A same-site path to go back to; anything else (another origin, a protocol-relative URL) is dropped. */
export function safeReturnPath(next: string | null): string {
  if (!next || !next.startsWith("/") || next.startsWith("//")) return "/";
  if (next.startsWith("/login")) return "/";
  return next;
}

export default function LoginRoute() {
  const { t } = useTranslation("nexus");
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [params] = useSearchParams();
  const [signingUp, setSigningUp] = React.useState(false);
  const [failed, setFailed] = React.useState(false);
  const [pending, setPending] = React.useState(false);

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const username = String(form.get("username") ?? "").trim();
    const password = String(form.get("password") ?? "");
    setFailed(false);
    setPending(true);
    try {
      if (signingUp) {
        await AuthService.signUp({
          name: String(form.get("name") ?? "").trim() || username,
          username,
          email: String(form.get("email") ?? "").trim(),
          password,
        });
      }
      await AuthService.login(username, password, true);
      // An expired session can reach this form without going through Sign out.
      await queryClient.cancelQueries();
      queryClient.removeQueries({
        predicate: (query) => query.queryKey[0] !== CURRENT_USER_QUERY_KEY[0],
      });
      await queryClient.invalidateQueries({ queryKey: CURRENT_USER_QUERY_KEY });
      navigate(safeReturnPath(params.get("next")), { replace: true });
    } catch {
      setFailed(true);
    } finally {
      setPending(false);
    }
  };

  return (
    <main
      data-testid="login-screen"
      className="flex min-h-screen items-center justify-center bg-canvas-base px-6 py-10 text-contrast"
    >
      <form
        data-testid="login-form"
        onSubmit={handleSubmit}
        className="flex w-full max-w-sm flex-col gap-4 rounded-2xl border border-border p-8"
      >
        <h1 className="text-lg font-medium">
          {signingUp ? t(I18nKey.LOGIN$SIGN_UP_TITLE) : t(I18nKey.LOGIN$TITLE)}
        </h1>
        {signingUp ? (
          <>
            <SettingsInput
              testId="login-name"
              name="name"
              type="text"
              label={t(I18nKey.LOGIN$NAME)}
              className="w-full"
              required
            />
            <SettingsInput
              testId="login-email"
              name="email"
              type="email"
              label={t(I18nKey.LOGIN$EMAIL)}
              className="w-full"
              required
            />
          </>
        ) : null}
        <SettingsInput
          testId="login-username"
          name="username"
          type="text"
          label={t(I18nKey.LOGIN$USERNAME)}
          className="w-full"
          required
        />
        <SettingsInput
          testId="login-password"
          name="password"
          type="password"
          label={t(I18nKey.LOGIN$PASSWORD)}
          className="w-full"
          required
        />
        {failed ? (
          <p data-testid="login-error" className="text-sm text-feedback-error">
            {signingUp
              ? t(I18nKey.LOGIN$SIGN_UP_FAILED)
              : t(I18nKey.LOGIN$FAILED)}
          </p>
        ) : null}
        <BrandButton
          testId="login-submit"
          type="submit"
          variant="primary"
          isDisabled={pending}
        >
          {signingUp ? t(I18nKey.LOGIN$SIGN_UP) : t(I18nKey.LOGIN$TITLE)}
        </BrandButton>
        <button
          type="button"
          data-testid="login-toggle"
          className="text-sm text-muted underline"
          onClick={() => {
            setFailed(false);
            setSigningUp((value) => !value);
          }}
        >
          {signingUp
            ? t(I18nKey.LOGIN$HAVE_ACCOUNT)
            : t(I18nKey.LOGIN$NEED_ACCOUNT)}
        </button>
        {!signingUp && (
          <Link to="/forgot-password" className="text-center text-sm underline">
            {t(I18nKey.LOGIN$FORGOT_PASSWORD)}
          </Link>
        )}
      </form>
    </main>
  );
}
