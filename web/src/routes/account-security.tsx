import { I18nKey } from "#/i18n/declaration";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useQuery } from "@tanstack/react-query";
import AuthService from "#/api/auth-service/auth-service.api";
import { useCurrentUser } from "#/hooks/query/use-current-user";
import { BrandButton } from "#/components/features/settings/brand-button";
import { SettingsInput } from "#/components/features/settings/settings-input";
import { AccountEmailSettings } from "#/components/features/settings/account-email-settings";

export default function AccountSecurity() {
  const { t } = useTranslation("nexus");
  const { data: user } = useCurrentUser();
  const devices = useQuery({
    queryKey: ["account-sessions", user?.id],
    queryFn: AuthService.sessions,
  });
  const [pending, setPending] = useState(false);
  const [notice, setNotice] = useState("");
  async function apply(action: () => Promise<void>) {
    if (pending) return;
    setPending(true);
    setNotice("");
    try {
      await action();
      setNotice(I18nKey.ACCOUNT$SAVED);
    } catch {
      setNotice(I18nKey.ACCOUNT$FAILED);
    } finally {
      setPending(false);
    }
  }
  return (
    <div className="grid gap-7">
      <div>
        <h3 className="font-semibold">{user?.username}</h3>
        {user && <AccountEmailSettings key={user.id} user={user} />}
      </div>
      <form
        className="grid max-w-sm gap-3"
        onSubmit={(event) => {
          event.preventDefault();
          const form = event.currentTarget;
          const fields = new FormData(form);
          void apply(async () => {
            await AuthService.changePassword(
              String(fields.get("current")),
              String(fields.get("new")),
            );
            form.reset();
            await devices.refetch();
          });
        }}
      >
        <SettingsInput
          label={t(I18nKey.ACCOUNT$CURRENT_PASSWORD)}
          type="password"
          name="current"
          autoComplete="current-password"
          required
        />
        <SettingsInput
          label={t(I18nKey.LOGIN$NEW_PASSWORD)}
          type="password"
          name="new"
          autoComplete="new-password"
          required
        />
        <BrandButton type="submit" variant="secondary" isDisabled={pending}>
          {t(I18nKey.ACCOUNT$CHANGE_PASSWORD)}
        </BrandButton>
      </form>
      <section>
        <h3 className="mb-2 font-semibold">{t(I18nKey.ACCOUNT$DEVICES)}</h3>
        {devices.isError && (
          <button onClick={() => void devices.refetch()}>
            {t(I18nKey.LAUNCH$TRY_AGAIN)}
          </button>
        )}
        {devices.data?.map((device) => (
          <div
            key={device.id}
            className="flex items-center gap-4 border-b border-border py-3 text-sm"
          >
            <span className="flex-1">
              {t(
                device.current
                  ? I18nKey.ACCOUNT$THIS_DEVICE
                  : I18nKey.ACCOUNT$OTHER_DEVICE,
              )}
            </span>
            <time>{new Date(device.last_activity).toLocaleString()}</time>
            {!device.current && (
              <BrandButton
                type="button"
                variant="secondary"
                isDisabled={pending}
                onClick={() =>
                  void apply(async () => {
                    await AuthService.revokeSession(device.id);
                    await devices.refetch();
                  })
                }
              >
                {t(I18nKey.LOGIN$LOGOUT)}
              </BrandButton>
            )}
          </div>
        ))}
      </section>
      {notice && <p role="status">{t(notice)}</p>}
    </div>
  );
}
