import React from "react";
import { useTranslation } from "react-i18next";
import { BrandButton } from "#/components/features/settings/brand-button";
import { QueryFeedback } from "#/components/shared/query-feedback";
import { I18nKey } from "#/i18n/declaration";
import { useSandboxEvents } from "#/hooks/query/use-sandbox-admin";
import { extensionModuleEmptyStateClassName } from "#/utils/extension-module-card-classes";

const KINDS = {
  quota_changed: I18nKey.SBOXADM$KIND_QUOTA_CHANGED,
  created: I18nKey.SBOXADM$KIND_CREATED,
  stopped_by_admin: I18nKey.SBOXADM$KIND_STOPPED_BY_ADMIN,
  stopped_by_user: I18nKey.SBOXADM$KIND_STOPPED_BY_USER,
  deleted: I18nKey.SBOXADM$KIND_DELETED,
  reclaimed_idle: I18nKey.SBOXADM$KIND_RECLAIMED_IDLE,
  reclaimed_quota: I18nKey.SBOXADM$KIND_RECLAIMED_QUOTA,
  reconcile_removed: I18nKey.SBOXADM$KIND_RECONCILE_REMOVED,
  reconcile_orphan_stopped: I18nKey.SBOXADM$KIND_RECONCILE_ORPHAN_STOPPED,
  start_failed: I18nKey.SBOXADM$KIND_START_FAILED,
  cleanup_removed_dirs: I18nKey.SBOXADM$KIND_CLEANUP_REMOVED_DIRS,
} as const;

const ACTORS = {
  system: I18nKey.SBOXADM$ACTOR_SYSTEM,
  admin: I18nKey.SBOXADM$ACTOR_ADMIN,
  user: I18nKey.SBOXADM$ACTOR_USER,
} as const;

/** What happened to the sandboxes and to their limits, newest first. */
export function EventsPanel() {
  const { t } = useTranslation("nexus");
  const [kind, setKind] = React.useState<string>("");
  const {
    data,
    isError,
    refetch,
    fetchNextPage,
    hasNextPage,
    isFetchingNextPage,
  } = useSandboxEvents(kind || undefined);
  const events = data?.pages.flatMap((page) => page.items) ?? [];

  return (
    <div data-testid="sandbox-events" className="flex flex-col gap-4">
      <label className="flex max-w-xs flex-col gap-1 text-xs text-tertiary-light">
        {t(I18nKey.SBOXADM$KIND_ALL)}
        <select
          data-testid="sandbox-events-kind"
          value={kind}
          onChange={(event) => setKind(event.target.value)}
          className="rounded-md border border-border bg-canvas-base p-2 text-sm text-contrast"
        >
          <option value="">{t(I18nKey.SBOXADM$KIND_ALL)}</option>
          {Object.entries(KINDS).map(([value, label]) => (
            <option key={value} value={value}>
              {t(label)}
            </option>
          ))}
        </select>
      </label>
      {!data ? (
        <QueryFeedback onRetry={isError ? () => void refetch() : undefined} />
      ) : events.length === 0 ? (
        <div
          data-testid="sandbox-events-empty"
          className={extensionModuleEmptyStateClassName}
        >
          <p className="text-sm text-contrast">
            {t(I18nKey.SBOXADM$EVENTS_EMPTY)}
          </p>
        </div>
      ) : (
        <ul className="flex flex-col gap-3">
          {events.map((event) => (
            <li
              key={event.id}
              data-testid="sandbox-event"
              data-kind={event.kind}
              className="flex flex-col gap-1 border-t border-border pt-3 text-xs"
            >
              <span className="flex flex-wrap gap-2">
                <strong>
                  {event.kind in KINDS
                    ? t(KINDS[event.kind as keyof typeof KINDS])
                    : event.kind}
                </strong>
                <span className="text-tertiary-light">
                  {t(ACTORS[event.actor_type])}
                  {event.actor_id ? ` #${event.actor_id}` : ""} ·{" "}
                  {new Date(event.created_at).toLocaleString()}
                </span>
              </span>
              {event.conversation_id ? (
                <span className="wrap-anywhere text-tertiary-light">
                  {event.conversation_id}
                </span>
              ) : null}
              <pre className="overflow-x-auto font-mono text-2xs text-tertiary-light">
                {JSON.stringify(event.detail)}
              </pre>
            </li>
          ))}
        </ul>
      )}
      {hasNextPage ? (
        <div>
          <BrandButton
            type="button"
            variant="secondary"
            testId="sandbox-events-more"
            isDisabled={isFetchingNextPage}
            onClick={() => void fetchNextPage()}
          >
            {t(I18nKey.SBOXADM$EVENTS_MORE)}
          </BrandButton>
        </div>
      ) : null}
    </div>
  );
}
