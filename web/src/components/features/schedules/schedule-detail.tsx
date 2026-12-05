import React from "react";
import { HttpError } from "@nexus/client";
import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";
import { ModalBackdrop } from "#/components/shared/modals/modal-backdrop";
import { ModalCloseButton } from "#/components/shared/modals/modal-close-button";
import { ConfirmationModal } from "#/components/shared/modals/confirmation-modal";
import { BrandButton } from "#/components/features/settings/brand-button";
import {
  displayErrorToast,
  displaySuccessToast,
} from "#/utils/custom-toast-handlers";
import { modalTitleLgClassName } from "#/utils/modal-classes";
import { cn } from "#/utils/utils";
import type {
  Schedule,
  ScheduleRunStatus,
} from "#/api/schedule-service/schedule-service.api";
import {
  useScheduleMutations,
  useScheduleRuns,
} from "#/hooks/query/use-schedules";

interface ScheduleDetailProps {
  schedule: Schedule;
  onEdit: () => void;
  onClose: () => void;
}

export const RUN_STATUS_TEXT: Record<ScheduleRunStatus, I18nKey> = {
  queued: I18nKey.SCHED$STATUS_QUEUED,
  running: I18nKey.SCHED$STATUS_RUNNING,
  succeeded: I18nKey.SCHED$STATUS_SUCCEEDED,
  failed: I18nKey.SCHED$STATUS_FAILED,
  skipped: I18nKey.SCHED$STATUS_SKIPPED,
  cancelled: I18nKey.SCHED$STATUS_CANCELLED,
};

export const DISABLED_REASON_TEXT: Record<string, I18nKey> = {
  invalid_schedule: I18nKey.SCHED$REASON_INVALID,
  consecutive_failures: I18nKey.SCHED$REASON_FAILING,
  owner_left_project: I18nKey.SCHED$REASON_OWNER_LEFT,
  disabled_by_owner: I18nKey.SCHED$REASON_OWNER,
};

/** One task: why it is off if it is, its runs with a link to each conversation, and the actions on it. */
export function ScheduleDetail({
  schedule,
  onEdit,
  onClose,
}: ScheduleDetailProps) {
  const { t } = useTranslation("nexus");
  const { data: runs } = useScheduleRuns(schedule.id);
  const { runNow, remove } = useScheduleMutations();
  const [confirmDelete, setConfirmDelete] = React.useState(false);
  const busy = runNow.isPending || remove.isPending;

  const fail = (error: unknown) =>
    displayErrorToast(
      (error instanceof HttpError ? error.detail : undefined) ??
        t(I18nKey.SCHED$SAVE_FAILED),
    );

  const reasonKey = schedule.disabled_reason
    ? DISABLED_REASON_TEXT[schedule.disabled_reason]
    : undefined;

  return (
    <>
      <ModalBackdrop
        onClose={busy ? undefined : onClose}
        closeOnEscape={!busy}
        aria-label={schedule.name}
      >
        <div
          data-testid="schedule-detail"
          className="relative max-h-[90vh] w-130 max-w-[90vw] overflow-y-auto rounded-xl border border-border bg-base-secondary p-6 custom-scrollbar"
        >
          <ModalCloseButton
            onClose={onClose}
            testId="schedule-detail-close"
            disabled={busy}
          />
          <h2 className={cn("mb-1 pr-6", modalTitleLgClassName)}>
            {schedule.name}
          </h2>
          <p className="mb-3 font-mono text-xs text-tertiary-alt">
            {schedule.cron} · {schedule.timezone}
          </p>
          {schedule.enabled ? null : (
            <p
              data-testid="schedule-disabled-reason"
              className="mb-3 text-sm text-feedback-error"
            >
              {t(I18nKey.SCHED$DISABLED_BECAUSE, {
                reason: reasonKey
                  ? t(reasonKey)
                  : (schedule.disabled_detail ??
                    schedule.disabled_reason ??
                    ""),
              })}
            </p>
          )}
          <p className="mb-4 whitespace-pre-wrap rounded-lg border border-border p-3 text-sm">
            {schedule.prompt}
          </p>

          <h3 className="mb-2 text-sm font-semibold">
            {t(I18nKey.SCHED$RUNS)}
          </h3>
          {runs?.length === 0 ? (
            <p className="text-sm text-tertiary-light">
              {t(I18nKey.SCHED$NO_RUNS)}
            </p>
          ) : null}
          <ul className="flex flex-col gap-2">
            {(runs ?? []).map((run) => (
              <li
                key={run.id}
                data-testid={`schedule-run-${run.id}`}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border px-3 py-2 text-sm"
              >
                <span>
                  <span data-testid={`schedule-run-status-${run.id}`}>
                    {t(RUN_STATUS_TEXT[run.status])}
                  </span>
                  {" · "}
                  {new Date(run.created_at).toLocaleString()}
                  {run.error ? (
                    <span className="block text-xs text-feedback-error">
                      {run.error}
                    </span>
                  ) : null}
                </span>
                {run.conversation_id ? (
                  <a
                    className="text-xs underline"
                    href={`/conversations/${run.conversation_id}`}
                    data-testid={`schedule-run-open-${run.id}`}
                  >
                    {t(I18nKey.SCHED$OPEN_CONVERSATION)}
                  </a>
                ) : null}
              </li>
            ))}
          </ul>

          <div className="mt-4 flex flex-wrap justify-between gap-3">
            <BrandButton
              type="button"
              variant="danger"
              testId="schedule-delete"
              isDisabled={busy}
              onClick={() => setConfirmDelete(true)}
            >
              {t(I18nKey.BUTTON$DELETE)}
            </BrandButton>
            <div className="flex gap-3">
              <BrandButton
                type="button"
                variant="secondary"
                testId="schedule-run-now"
                isDisabled={busy}
                onClick={() =>
                  runNow.mutate(schedule.id, {
                    onSuccess: () =>
                      displaySuccessToast(t(I18nKey.SCHED$RUN_QUEUED)),
                    onError: fail,
                  })
                }
              >
                {t(I18nKey.SCHED$RUN_NOW)}
              </BrandButton>
              <BrandButton
                type="button"
                variant="primary"
                testId="schedule-edit"
                isDisabled={busy}
                onClick={onEdit}
              >
                {t(I18nKey.SCHED$EDIT)}
              </BrandButton>
            </div>
          </div>
        </div>
      </ModalBackdrop>
      {confirmDelete ? (
        <ConfirmationModal
          text={t(I18nKey.SCHED$CONFIRM_DELETE)}
          isConfirming={remove.isPending}
          onCancel={() => setConfirmDelete(false)}
          onConfirm={() =>
            remove.mutate(schedule.id, {
              onSuccess: onClose,
              onError: (error) => {
                fail(error);
                setConfirmDelete(false);
              },
            })
          }
        />
      ) : null}
    </>
  );
}
