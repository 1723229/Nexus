import { bindHomeComposerAccount } from "#/stores/resource-choices";
import React from "react";
import { LogOut } from "lucide-react";
import { useTranslation } from "react-i18next";
import { useQueryClient } from "@tanstack/react-query";
import { I18nKey } from "#/i18n/declaration";
import { useNavigation } from "#/context/navigation-context";
import AuthService from "#/api/auth-service/auth-service.api";
import { CURRENT_USER_QUERY_KEY } from "#/hooks/query/use-current-user";

/** Ends the session, forgets everything fetched under it, and goes to the login page. */
export function SignOutButton() {
  const { t } = useTranslation("nexus");
  const { navigate } = useNavigation();
  const queryClient = useQueryClient();
  const [pending, setPending] = React.useState(false);

  const [failed, setFailed] = React.useState(false);

  const handleClick = async () => {
    setPending(true);
    try {
      await AuthService.logout();
    } catch {
      setPending(false);
      setFailed(true);
      return;
    }
    bindHomeComposerAccount(null);
    queryClient.clear();
    queryClient.setQueryData(CURRENT_USER_QUERY_KEY, null);
    navigate("/login", { replace: true });
    setPending(false);
  };

  return (
    <>
      <button
        type="button"
        data-testid="sidebar-sign-out"
        disabled={pending}
        onClick={() => void handleClick()}
        className="flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm text-muted hover:text-contrast disabled:opacity-60"
      >
        <LogOut width={16} height={16} aria-hidden />
        <span>{t(I18nKey.LOGIN$LOGOUT)}</span>
      </button>
      {failed && (
        <p role="alert" className="px-3 text-sm text-status-error">
          {t(I18nKey.ACCOUNT$LOGOUT_FAILED)}
        </p>
      )}
    </>
  );
}
