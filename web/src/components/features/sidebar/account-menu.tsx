import { I18nKey } from "#/i18n/declaration";
import { Button, Dialog, DialogTrigger, Popover } from "react-aria-components";
import { useTranslation } from "react-i18next";
import { ChevronsUpDown, Settings, SlidersHorizontal } from "lucide-react";
import { useCurrentUser } from "#/hooks/query/use-current-user";
import { NavigationLink } from "#/components/shared/navigation-link";
import { SignOutButton } from "#/components/features/auth/sign-out-button";

export function AccountMenu({ collapsed }: { collapsed: boolean }) {
  const { data: user } = useCurrentUser();
  const { t } = useTranslation("nexus");
  const name = user?.username ?? t(I18nKey.ACCOUNT$MENU);
  const row =
    "flex w-full items-center gap-3 rounded-lg px-3 py-2 text-sm hover:bg-surface-raised focus-visible:outline";
  return (
    <DialogTrigger>
      <Button
        data-testid="account-menu"
        aria-label={t(I18nKey.ACCOUNT$MENU)}
        className={`flex min-h-11 w-full items-center gap-2 rounded-xl text-left hover:bg-surface-raised ${collapsed ? "justify-center" : "border border-contrast/10 bg-canvas-base px-2.5 shadow-sm"}`}
      >
        <span
          aria-hidden
          className="grid size-7 shrink-0 place-items-center rounded-full bg-contrast text-xs font-semibold text-canvas-base"
        >
          {Array.from(name)[0]?.toUpperCase()}
        </span>
        {!collapsed && (
          <>
            <span className="min-w-0 flex-1 truncate text-sm font-medium">
              {name}
            </span>
            <ChevronsUpDown size={14} aria-hidden />
          </>
        )}
      </Button>
      <Popover
        placement="top start"
        className="z-50 w-60 rounded-xl border border-border bg-canvas-base p-1.5 text-contrast shadow-lg"
      >
        <Dialog aria-label={t(I18nKey.ACCOUNT$MENU)} className="outline-none">
          {({ close }) => (
            <>
              <div className="mb-1 truncate border-b border-border px-3 py-2 text-sm font-semibold">
                {name}
              </div>
              <NavigationLink
                className={row}
                to="/settings"
                data-testid="settings-link"
                onClick={close}
              >
                <Settings size={16} />
                {t(I18nKey.ACCOUNT$PERSONAL)}
              </NavigationLink>
              {user?.is_superuser && (
                <NavigationLink
                  className={row}
                  to="/manage"
                  data-testid="manage-link"
                  onClick={close}
                >
                  <SlidersHorizontal size={16} />
                  {t(I18nKey.ACCOUNT$MANAGE)}
                </NavigationLink>
              )}
              <SignOutButton />
            </>
          )}
        </Dialog>
      </Popover>
    </DialogTrigger>
  );
}
