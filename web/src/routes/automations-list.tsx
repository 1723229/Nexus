import React from "react";
import { useTranslation } from "react-i18next";
import { HttpError } from "@nexus/client";
import { Clock, Plus } from "lucide-react";
import { BrandButton } from "#/components/features/settings/brand-button";
import { CirclePlusCheckToggle } from "#/components/shared/buttons/circle-plus-check-toggle";
import {
  ScheduleDetail,
  RUN_STATUS_TEXT,
} from "#/components/features/schedules/schedule-detail";
import { ScheduleEditor } from "#/components/features/schedules/schedule-editor";
import {
  useScheduleMutations,
  useSchedules,
} from "#/hooks/query/use-schedules";
import { I18nKey } from "#/i18n/declaration";
import type { Schedule } from "#/api/schedule-service/schedule-service.api";
import { displayErrorToast } from "#/utils/custom-toast-handlers";
import {
  extensionModuleCardGridClassName,
  extensionModuleCardInteractiveClassName,
  extensionModuleCardSurfaceClassName,
  extensionModuleEmptyStateClassName,
} from "#/utils/extension-module-card-classes";
import {
  workspacePageClassName,
  workspacePageTitleClassName,
} from "#/utils/settings-like-page-layout-classes";
import { cn } from "#/utils/utils";

export default function AutomationsList() {
  const { t } = useTranslation("nexus");
  const { data: schedules, isLoading } = useSchedules();
  const { update } = useScheduleMutations();
  const [editing, setEditing] = React.useState<Schedule | "new" | null>(null);
  const [opened, setOpened] = React.useState<number | null>(null);

  const switchTask = (schedule: Schedule, enabled: boolean) =>
    update.mutate(
      { id: schedule.id, patch: { enabled } },
      {
        onError: (error) =>
          displayErrorToast(
            (error instanceof HttpError ? error.detail : undefined) ??
              t(I18nKey.ERROR$GENERIC),
          ),
      },
    );

  if (isLoading || !schedules) {
    return (
      <div
        data-testid="schedules-page"
        className="flex h-full items-center justify-center"
      >
        <div className="h-8 w-8 animate-spin rounded-full border-2 border-transparent border-t-contrast" />
      </div>
    );
  }

  const shown = schedules.find((schedule) => schedule.id === opened) ?? null;

  return (
    <main data-testid="schedules-page" className={workspacePageClassName}>
      <div className="@container flex min-w-0 flex-col gap-7">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="min-w-0 flex-1 basis-64 space-y-2">
            <h1 className={workspacePageTitleClassName}>
              {t(I18nKey.SCHED$TITLE)}
            </h1>
            <div className="max-w-2xl text-sm text-tertiary-light">
              {t(I18nKey.SCHED$DESCRIPTION)}
            </div>
          </div>
          <BrandButton
            type="button"
            variant="primary"
            testId="schedule-add"
            startContent={<Plus size={16} aria-hidden />}
            className="flex-shrink-0 whitespace-nowrap"
            onClick={() => setEditing("new")}
          >
            {t(I18nKey.SCHED$ADD)}
          </BrandButton>
        </div>

        {schedules.length === 0 ? (
          <div
            data-testid="schedules-empty"
            className={extensionModuleEmptyStateClassName}
          >
            <p className="text-sm text-contrast">{t(I18nKey.SCHED$EMPTY)}</p>
          </div>
        ) : (
          <div className={extensionModuleCardGridClassName}>
            {schedules.map((schedule) => (
              <div
                key={schedule.id}
                data-testid="schedule-item"
                data-schedule-id={schedule.id}
                role="button"
                tabIndex={0}
                onClick={() => setOpened(schedule.id)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault();
                    setOpened(schedule.id);
                  }
                }}
                className={cn(
                  "flex min-h-33 flex-col gap-2 overflow-hidden p-4 text-left",
                  extensionModuleCardSurfaceClassName,
                  extensionModuleCardInteractiveClassName,
                )}
              >
                <header className="flex items-start justify-between gap-3">
                  <div className="flex min-w-0 items-center gap-2">
                    <Clock className="h-4 w-4 shrink-0" aria-hidden />
                    <h2
                      className="truncate text-base font-semibold"
                      title={schedule.name}
                    >
                      {schedule.name}
                    </h2>
                  </div>
                  <div
                    onClick={(event) => event.stopPropagation()}
                    onKeyDown={(event) => event.stopPropagation()}
                  >
                    <CirclePlusCheckToggle
                      testId={`schedule-toggle-${schedule.id}`}
                      isSelected={schedule.enabled}
                      onToggle={(enabled) => switchTask(schedule, enabled)}
                      enableLabelKey={I18nKey.SCHED$TOGGLE_ENABLE}
                      disableLabelKey={I18nKey.SCHED$TOGGLE_DISABLE}
                      disableTooltipKey={I18nKey.COMMON$DISABLE}
                    />
                  </div>
                </header>
                <p className="font-mono text-xs text-tertiary-alt">
                  {schedule.cron} · {schedule.timezone}
                </p>
                <p
                  data-testid={`schedule-next-${schedule.id}`}
                  className="text-xs text-tertiary-alt"
                >
                  {schedule.enabled && schedule.next_run_at
                    ? t(I18nKey.SCHED$NEXT_RUN, {
                        time: new Date(schedule.next_run_at).toLocaleString(),
                      })
                    : t(I18nKey.SCHED$OFF)}
                </p>
                <p
                  data-testid={`schedule-last-${schedule.id}`}
                  className="text-xs text-tertiary-alt"
                >
                  {schedule.last_run
                    ? t(I18nKey.SCHED$LAST_RUN, {
                        status: t(RUN_STATUS_TEXT[schedule.last_run.status]),
                      })
                    : t(I18nKey.SCHED$NO_RUNS)}
                </p>
              </div>
            ))}
          </div>
        )}
      </div>

      {editing ? (
        <ScheduleEditor
          schedule={editing === "new" ? undefined : editing}
          onClose={() => setEditing(null)}
        />
      ) : null}
      {shown && !editing ? (
        <ScheduleDetail
          schedule={shown}
          onEdit={() => setEditing(shown)}
          onClose={() => setOpened(null)}
        />
      ) : null}
    </main>
  );
}
