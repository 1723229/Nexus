import React from "react";
import { HttpError } from "@nexus/client";
import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";
import { ModalBackdrop } from "#/components/shared/modals/modal-backdrop";
import { ModalCloseButton } from "#/components/shared/modals/modal-close-button";
import { BrandButton } from "#/components/features/settings/brand-button";
import { SettingsInput } from "#/components/features/settings/settings-input";
import { SettingsDropdownInput } from "#/components/features/settings/settings-dropdown-input";
import formStyles from "#/components/features/skills/resource-form.module.css";
import { displayErrorToast } from "#/utils/custom-toast-handlers";
import { cn } from "#/utils/utils";
import { formControlMultilineFieldClassName } from "#/utils/form-control-classes";
import { modalTitleLgClassName } from "#/utils/modal-classes";
import type {
  Schedule,
  ScheduleOverlap,
} from "#/api/schedule-service/schedule-service.api";
import { useScheduleMutations } from "#/hooks/query/use-schedules";
import {
  buildSchedulePatch,
  buildScheduleInput,
  emptyScheduleForm,
  formFromSchedule,
  validateScheduleForm,
  type ScheduleFormError,
  type ScheduleFormValues,
} from "#/utils/schedule-form";

interface ScheduleEditorProps {
  /** The task being edited; omitted to add one. */
  schedule?: Schedule;
  onClose: () => void;
}

const ERROR_TEXT: Record<ScheduleFormError, I18nKey> = {
  name: I18nKey.SCHED$ERROR_NAME,
  cron: I18nKey.SCHED$ERROR_CRON,
  prompt: I18nKey.SCHED$ERROR_PROMPT,
};

/** Adds a scheduled task or edits one; the API checks the schedule itself and its answer is shown as it is. */
export function ScheduleEditor({ schedule, onClose }: ScheduleEditorProps) {
  const { t } = useTranslation("nexus");
  const { create, update } = useScheduleMutations();
  const [values, setValues] = React.useState<ScheduleFormValues>(
    schedule ? formFromSchedule(schedule) : emptyScheduleForm(),
  );
  const [invalid, setInvalid] = React.useState<ScheduleFormError | null>(null);
  const busy = create.isPending || update.isPending;

  const set = <K extends keyof ScheduleFormValues>(
    key: K,
    value: ScheduleFormValues[K],
  ) => setValues((current) => ({ ...current, [key]: value }));

  const fail = (error: unknown) =>
    displayErrorToast(
      (error instanceof HttpError ? error.detail : undefined) ??
        t(I18nKey.SCHED$SAVE_FAILED),
    );

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    const problem = validateScheduleForm(values);
    setInvalid(problem);
    if (problem) return;

    if (!schedule) {
      create.mutate(buildScheduleInput(values), {
        onSuccess: onClose,
        onError: fail,
      });
      return;
    }
    const patch = buildSchedulePatch(schedule, values);
    if (Object.keys(patch).length === 0) {
      onClose();
      return;
    }
    update.mutate(
      { id: schedule.id, patch },
      { onSuccess: onClose, onError: fail },
    );
  };

  const overlaps: { key: ScheduleOverlap; label: string }[] = [
    { key: "skip", label: t(I18nKey.SCHED$OVERLAP_SKIP) },
    { key: "allow", label: t(I18nKey.SCHED$OVERLAP_ALLOW) },
  ];
  const title = schedule ? t(I18nKey.SCHED$EDIT) : t(I18nKey.SCHED$ADD);

  return (
    <ModalBackdrop
      onClose={busy ? undefined : onClose}
      closeOnEscape={!busy}
      aria-label={title}
    >
      <div
        data-testid="schedule-editor"
        className="relative dialog-viewport-height dialog-viewport-width w-130 overflow-y-auto rounded-xl border border-border bg-canvas-base p-6 custom-scrollbar"
      >
        <ModalCloseButton
          onClose={onClose}
          testId="schedule-editor-close"
          disabled={busy}
        />
        <h2 className={cn("mb-4 pr-6", modalTitleLgClassName, "font-semibold")}>
          {title}
        </h2>
        <form
          onSubmit={submit}
          className={`${formStyles.fields} flex flex-col gap-4`}
        >
          <SettingsInput
            testId="schedule-name"
            label={t(I18nKey.SCHED$FIELD_NAME)}
            type="text"
            className="w-full"
            value={values.name}
            onChange={(value) => set("name", value)}
            error={invalid === "name" ? t(ERROR_TEXT.name) : undefined}
          />
          <div className="grid min-w-0 gap-4 sm:grid-cols-2">
            <SettingsInput
              testId="schedule-cron"
              label={t(I18nKey.SCHED$FIELD_CRON)}
              type="text"
              className="w-full font-mono"
              value={values.cron}
              onChange={(value) => set("cron", value)}
              error={invalid === "cron" ? t(ERROR_TEXT.cron) : undefined}
            />
            <SettingsInput
              testId="schedule-timezone"
              label={t(I18nKey.SCHED$FIELD_TIMEZONE)}
              type="text"
              className="w-full"
              value={values.timezone}
              onChange={(value) => set("timezone", value)}
            />
          </div>
          <p className="-mt-2 text-xs text-muted">
            {t(I18nKey.SCHED$FIELD_CRON_HINT)}
          </p>
          <label className="flex w-full min-w-0 flex-col gap-2.5">
            <span className="text-sm">{t(I18nKey.SCHED$FIELD_PROMPT)}</span>
            <textarea
              data-testid="schedule-prompt"
              rows={6}
              value={values.prompt}
              onChange={(event) => set("prompt", event.target.value)}
              className={cn(formControlMultilineFieldClassName, "resize-y")}
            />
            {invalid === "prompt" ? (
              <span className="text-xs text-feedback-error">
                {t(ERROR_TEXT.prompt)}
              </span>
            ) : null}
          </label>
          <SettingsDropdownInput
            testId="schedule-overlap"
            name="overlap_policy"
            label={t(I18nKey.SCHED$FIELD_OVERLAP)}
            items={overlaps}
            selectedKey={values.overlap_policy}
            isClearable={false}
            onSelectionChange={(key) =>
              key && set("overlap_policy", key as ScheduleOverlap)
            }
          />
          <div className="flex flex-wrap justify-end gap-2 border-t border-border pt-3">
            <BrandButton
              type="button"
              variant="secondary"
              testId="schedule-cancel"
              isDisabled={busy}
              onClick={onClose}
            >
              {t(I18nKey.BUTTON$CANCEL)}
            </BrandButton>
            <BrandButton
              type="submit"
              variant="primary"
              testId="schedule-save"
              isDisabled={busy}
            >
              {t(I18nKey.SCHED$SAVE)}
            </BrandButton>
          </div>
        </form>
      </div>
    </ModalBackdrop>
  );
}
