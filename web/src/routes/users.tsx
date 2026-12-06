import { I18nKey } from "#/i18n/declaration";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { AgentServerClient } from "@nexus/client/clients";
import { getAgentServerClientOptions } from "#/api/agent-server-client-options";
import { useCurrentUser } from "#/hooks/query/use-current-user";
import { Dialog, Heading, Modal, ModalOverlay } from "react-aria-components";
import { QueryFeedback } from "#/components/shared/query-feedback";
import { BrandButton } from "#/components/features/settings/brand-button";
import { SettingsInput } from "#/components/features/settings/settings-input";
import { ChevronLeft, ChevronRight } from "lucide-react";

type Account = {
  id: number;
  username: string;
  email: string;
  is_superuser: boolean;
  is_deleted: boolean;
  oauth_provider: string | null;
};
const directory = "/api/v1/users/";
const client = () => new AgentServerClient(getAgentServerClientOptions());

export default function Users() {
  const { t } = useTranslation("nexus");
  const { data: actor } = useCurrentUser();
  const [page, setPage] = useState(1);
  const users = useQuery({
    queryKey: ["user-directory", page],
    enabled: actor?.is_superuser === true,
    queryFn: () =>
      client().get<{ data: Account[]; total_count: number }>(
        `${directory}?include_inactive=true&page=${page}&items_per_page=15`,
      ),
  });
  const [editing, setEditing] = useState<Account | "new" | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const open = (account: Account | "new") => {
    setError(false);
    setEditing(account);
  };
  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!editing || busy) return;
    const fields = new FormData(event.currentTarget);
    setBusy(true);
    setError(false);
    try {
      if (editing === "new")
        await client().post(
          `${directory}provision`,
          Object.fromEntries(fields),
        );
      else
        await client().patch(
          `${directory}${encodeURIComponent(editing.username)}/access`,
          { enabled: fields.has("enabled"), is_superuser: fields.has("admin") },
        );
      if (editing === "new" && page !== 1) setPage(1);
      else await users.refetch();
      setEditing(null);
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="grid gap-4">
      <div className="flex justify-end">
        <BrandButton
          testId="provision-user"
          type="button"
          variant="primary"
          onClick={() => open("new")}
        >
          {t(I18nKey.ACCOUNT$CREATE)}
        </BrandButton>
      </div>
      {users.isPending && <QueryFeedback />}
      {users.isError && <QueryFeedback onRetry={() => void users.refetch()} />}
      {users.data?.data.map((user) => (
        <div
          key={user.id}
          data-testid="user-directory-row"
          className="flex flex-wrap items-center gap-4 border-b border-border pb-3 text-sm"
        >
          <div className="min-w-0 flex-1">
            <strong>{user.username}</strong>
            <p className="truncate text-muted">{user.email}</p>
          </div>
          <span>
            {t(
              user.is_superuser
                ? I18nKey.ACCOUNT$ADMIN
                : I18nKey.ACCOUNT$MEMBER,
            )}
          </span>
          <span>
            {t(
              user.is_deleted
                ? I18nKey.ACCOUNT$DISABLED
                : I18nKey.ACCOUNT$ENABLED,
            )}
          </span>
          {user.oauth_provider ? (
            <span>{t(I18nKey.ACCOUNT$EXTERNAL)}</span>
          ) : (
            actor?.id !== user.id && (
              <BrandButton
                type="button"
                variant="secondary"
                onClick={() => open(user)}
              >
                {t(I18nKey.ACCOUNT$ACCESS)}
              </BrandButton>
            )
          )}
        </div>
      ))}
      {users.data && users.data.total_count > 15 && (
        <div className="flex justify-end gap-2">
          <button
            aria-label={t(I18nKey.COMMON$BACK)}
            disabled={page === 1}
            onClick={() => setPage(page - 1)}
          >
            <ChevronLeft />
          </button>
          <span>
            {page} / {Math.ceil(users.data.total_count / 15)}
          </span>
          <button
            aria-label={t(I18nKey.ACCOUNT$NEXT)}
            disabled={page * 15 >= users.data.total_count}
            onClick={() => setPage(page + 1)}
          >
            <ChevronRight />
          </button>
        </div>
      )}
      <ModalOverlay
        isOpen={editing !== null}
        onOpenChange={(o) => {
          if (!o && !busy) setEditing(null);
        }}
        isDismissable={!busy}
        className="fixed inset-0 z-50 grid place-items-center bg-black/45 p-4"
      >
        <Modal className="w-full max-w-md rounded-2xl border border-border bg-canvas-base p-6 text-contrast shadow-xl">
          <Dialog className="outline-none">
            <Heading slot="title" className="mb-4 text-xl font-semibold">
              {editing === "new"
                ? t(I18nKey.ACCOUNT$CREATE)
                : editing?.username}
            </Heading>
            <form onSubmit={submit} className="grid gap-4">
              {editing === "new" ? (
                <>
                  <SettingsInput
                    label={t(I18nKey.LOGIN$NAME)}
                    type="text"
                    name="name"
                    required
                  />
                  <SettingsInput
                    label={t(I18nKey.LOGIN$USERNAME)}
                    type="text"
                    name="username"
                    required
                  />
                  <SettingsInput
                    label={t(I18nKey.LOGIN$EMAIL)}
                    type="email"
                    name="email"
                    required
                  />
                  <SettingsInput
                    label={t(I18nKey.ACCOUNT$TEMP)}
                    type="password"
                    name="password"
                    autoComplete="new-password"
                    required
                  />
                </>
              ) : (
                editing && (
                  <>
                    <label>
                      <input
                        name="admin"
                        type="checkbox"
                        defaultChecked={editing.is_superuser}
                      />{" "}
                      {t(I18nKey.ACCOUNT$ADMIN)}
                    </label>
                    <label>
                      <input
                        name="enabled"
                        type="checkbox"
                        defaultChecked={!editing.is_deleted}
                      />{" "}
                      {t(I18nKey.ACCOUNT$ENABLED)}
                    </label>
                  </>
                )
              )}
              {error && <p role="alert">{t(I18nKey.ACCOUNT$FAILED)}</p>}
              <div className="flex justify-end gap-2">
                <BrandButton
                  type="button"
                  variant="secondary"
                  isDisabled={busy}
                  onClick={() => setEditing(null)}
                >
                  {t(I18nKey.BUTTON$CANCEL)}
                </BrandButton>
                <BrandButton type="submit" variant="primary" isDisabled={busy}>
                  {t(I18nKey.BUTTON$SAVE)}
                </BrandButton>
              </div>
            </form>
          </Dialog>
        </Modal>
      </ModalOverlay>
    </section>
  );
}
