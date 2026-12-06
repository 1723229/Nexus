import React from "react";
import { HttpError } from "@nexus/client";
import { Eye, EyeOff, ArrowRight } from "lucide-react";
import { MatrixLoader } from "#/components/shared/MatrixLoader";
import { AccountLayout } from "#/components/features/auth/account-layout";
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
  if (
    !next ||
    !next.startsWith("/") ||
    next.startsWith("//") ||
    next.includes("\\") ||
    Array.from(next).some((character) => character.charCodeAt(0) < 32)
  )
    return "/";
  if (next.startsWith("/login")) return "/";
  return next;
}

export default function LoginRoute() {
  const { t } = useTranslation("nexus");
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [params] = useSearchParams();
  const [signingUp, setSigningUp] = React.useState(false);
  const [failure, setFailure] = React.useState<I18nKey | null>(null);
  const [pending, setPending] = React.useState(false);

  const [changeRequired, setChangeRequired] = React.useState(false);
  const [reveal, setReveal] = React.useState(false);
  const submitting = React.useRef(false);

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (submitting.current) return;
    submitting.current = true;
    const form = new FormData(event.currentTarget);
    const username = String(form.get("username") ?? "").trim();
    const password = String(form.get("password") ?? "");
    setFailure(null);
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
      const signedIn = await AuthService.login(
        username,
        password,
        true,
        changeRequired ? String(form.get("replacement")) : undefined,
      );
      if (signedIn === false) {
        setChangeRequired(true);
        setReveal(false);
        return;
      }
      // An expired session can reach this form without going through Sign out.
      await queryClient.cancelQueries();
      queryClient.removeQueries({
        predicate: (query) => query.queryKey[0] !== CURRENT_USER_QUERY_KEY[0],
      });
      await queryClient.invalidateQueries({ queryKey: CURRENT_USER_QUERY_KEY });
      navigate(safeReturnPath(params.get("next")), { replace: true });
    } catch (error) {
      let message = signingUp
        ? I18nKey.LOGIN$SIGN_UP_FAILED
        : I18nKey.LOGIN$FAILED;
      if (!(error instanceof HttpError) || error.status >= 500)
        message = I18nKey.AUTH$CONNECTION_FAILED;
      else if (error.status === 429) message = I18nKey.LOGIN$WAIT_AND_RETRY;
      else if (changeRequired && error.status !== 401)
        message = I18nKey.LOGIN$PASSWORD_REFUSED;
      setFailure(message);
    } finally {
      submitting.current = false;
      setPending(false);
    }
  };

  return (
    <AccountLayout testId="login-screen">
      <form
        data-testid="login-form"
        onSubmit={handleSubmit}
        aria-busy={pending}
        className="flex w-full max-w-110 flex-col gap-4"
      >
        <h1 className="mb-3 text-center text-title font-bold leading-tight tracking-tight">
          {signingUp
            ? t(I18nKey.LOGIN$SIGN_UP_TITLE)
            : changeRequired
              ? t(I18nKey.ACCOUNT$CHANGE_PASSWORD)
              : t(I18nKey.LOGIN$WELCOME)}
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
          ariaInvalid={failure === I18nKey.LOGIN$FAILED}
          ariaDescribedBy={failure ? "login-error" : undefined}
          autoComplete="username"
          isDisabled={pending}
          type="text"
          label={t(I18nKey.LOGIN$USERNAME)}
          className="w-full"
          required
        />
        <div className="relative">
          <SettingsInput
            inputClassName="pr-12"
            testId="login-password"
            name="password"
            type={reveal ? "text" : "password"}
            isDisabled={pending}
            autoComplete={signingUp ? "new-password" : "current-password"}
            label={t(I18nKey.LOGIN$PASSWORD)}
            className="w-full"
            required
          />
          <button
            type="button"
            data-testid="login-password-reveal"
            aria-label={t(
              reveal
                ? I18nKey.LOGIN$HIDE_PASSWORD
                : I18nKey.LOGIN$SHOW_PASSWORD,
            )}
            aria-pressed={reveal}
            onClick={() => setReveal(!reveal)}
            className="absolute bottom-0 right-1 grid size-10 place-items-center rounded-lg text-muted"
          >
            {reveal ? <EyeOff size={17} /> : <Eye size={17} />}
          </button>
        </div>
        {changeRequired && (
          <SettingsInput
            autoComplete="new-password"
            name="replacement"
            type="password"
            ariaInvalid={failure === I18nKey.LOGIN$PASSWORD_REFUSED}
            ariaDescribedBy={failure ? "login-error" : undefined}
            testId="login-replacement"
            label={t(I18nKey.LOGIN$NEW_PASSWORD)}
            required
          />
        )}
        {failure ? (
          <p
            role="alert"
            id="login-error"
            data-testid="login-error"
            className="text-sm text-feedback-error"
          >
            {t(failure)}
          </p>
        ) : null}
        <BrandButton
          testId="login-submit"
          type="submit"
          variant="primary"
          className="mt-1 min-h-13 w-full justify-center gap-2 rounded-xl text-base font-semibold"
          aria-busy={pending}
          startContent={
            pending ? <MatrixLoader size={16} /> : <ArrowRight size={16} />
          }
          isDisabled={pending}
        >
          {signingUp ? t(I18nKey.LOGIN$SIGN_UP) : t(I18nKey.LOGIN$TITLE)}
        </BrandButton>
        <button
          type="button"
          hidden={changeRequired}
          disabled={pending}
          data-testid="login-toggle"
          className="text-sm text-muted underline"
          onClick={() => {
            setReveal(false);
            setFailure(null);
            setSigningUp((value) => !value);
          }}
        >
          {signingUp
            ? t(I18nKey.LOGIN$HAVE_ACCOUNT)
            : t(I18nKey.LOGIN$NEED_ACCOUNT)}
        </button>
        {!signingUp && !changeRequired && (
          <Link to="/forgot-password" className="text-center text-sm underline">
            {t(I18nKey.LOGIN$FORGOT_PASSWORD)}
          </Link>
        )}
      </form>
    </AccountLayout>
  );
}
