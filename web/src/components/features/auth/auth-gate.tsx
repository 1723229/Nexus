import React from "react";
import { Navigate, Outlet, useLocation } from "react-router";
import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";
import { useCurrentUser } from "#/hooks/query/use-current-user";
import { LoadingSpinner } from "#/components/shared/loading-spinner";
import { BrandButton } from "#/components/features/settings/brand-button";

export const LOGIN_PATH = "/login";
const PUBLIC_PATHS = new Set([
  LOGIN_PATH,
  "/verify-email",
  "/confirm-email-change",
  "/reset-password",
  "/forgot-password",
]);

/** Where to send somebody who is not signed in, remembering the page they asked for. */
export function loginRedirectTarget(pathname: string, search: string): string {
  const asked = `${pathname}${search}`;
  if (pathname === "/" || pathname.startsWith(LOGIN_PATH)) return LOGIN_PATH;
  return `${LOGIN_PATH}?next=${encodeURIComponent(asked)}`;
}

function CenteredSpinner() {
  return (
    <main
      data-testid="auth-checking"
      className="flex min-h-screen items-center justify-center bg-canvas-base"
    >
      <LoadingSpinner size="large" />
    </main>
  );
}

/**
 * Nothing under it renders, and so nothing asks the API for anything, until the API has said who is
 * signed in. Account recovery and email confirmations also work from a signed-out browser.
 */
export function AuthGate({ children }: { children: React.ReactNode }) {
  const { t } = useTranslation("nexus");
  const location = useLocation();
  const user = useCurrentUser();

  if (PUBLIC_PATHS.has(location.pathname.replace(/\/$/, ""))) return <Outlet />;
  if (user.isPending) return <CenteredSpinner />;

  if (user.isError) {
    return (
      <main
        data-testid="auth-unreachable"
        className="flex min-h-screen flex-col items-center justify-center gap-4 bg-canvas-base px-6 text-center text-contrast"
      >
        <p>{t(I18nKey.AUTH$CONNECTION_FAILED)}</p>
        <BrandButton
          testId="auth-retry"
          type="button"
          variant="secondary"
          onClick={() => void user.refetch()}
        >
          {t(I18nKey.LAUNCH$TRY_AGAIN)}
        </BrandButton>
      </main>
    );
  }

  if (user.data === null) {
    return (
      <Navigate
        to={loginRedirectTarget(location.pathname, location.search)}
        replace
      />
    );
  }

  return <>{children}</>;
}
