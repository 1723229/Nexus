import React from "react";
import { HttpError } from "@nexus/client";
import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";
import { ModalBackdrop } from "#/components/shared/modals/modal-backdrop";
import { ModalBody } from "#/components/shared/modals/modal-body";
import { ModalCloseButton } from "#/components/shared/modals/modal-close-button";
import { BrandButton } from "#/components/features/settings/brand-button";
import { SettingsInput } from "#/components/features/settings/settings-input";
import { SettingsDropdownInput } from "#/components/features/settings/settings-dropdown-input";
import { displayErrorToast } from "#/utils/custom-toast-handlers";
import { cn } from "#/utils/utils";
import { formControlMultilineFieldClassName } from "#/utils/form-control-classes";
import { modalTitleLgClassName } from "#/utils/modal-classes";
import type {
  ProjectInfo,
  ProjectVisibility,
} from "#/api/project-registry/project-registry.api";
import { useProjectMutations } from "#/hooks/query/use-project-registry";

interface ProjectFormModalProps {
  /** The project being changed; omitted to create one. */
  project?: ProjectInfo;
  onDone: (project: ProjectInfo | null) => void;
  onClose: () => void;
}

/** Creates a project, or changes the name, purpose and visibility of one. */
export function ProjectFormModal({
  project,
  onDone,
  onClose,
}: ProjectFormModalProps) {
  const { t } = useTranslation("nexus");
  const { create, update } = useProjectMutations();
  const [name, setName] = React.useState(project?.name ?? "");
  const [description, setDescription] = React.useState(
    project?.description ?? "",
  );
  const [visibility, setVisibility] = React.useState<ProjectVisibility>(
    project?.visibility ?? "private",
  );
  const [nameMissing, setNameMissing] = React.useState(false);
  const busy = create.isPending || update.isPending;

  const fail = (error: unknown) =>
    displayErrorToast(
      (error instanceof HttpError ? error.detail : undefined) ??
        t(I18nKey.PROJ$SAVE_FAILED),
    );

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    if (!name.trim()) {
      setNameMissing(true);
      return;
    }
    setNameMissing(false);
    if (!project) {
      create.mutate(
        {
          name: name.trim(),
          description: description.trim() || undefined,
          visibility,
        },
        { onSuccess: (made) => onDone(made), onError: fail },
      );
      return;
    }
    const patch: Record<string, string> = {};
    if (name.trim() !== project.name) patch.name = name.trim();
    if (description.trim() !== (project.description ?? ""))
      patch.description = description.trim();
    if (visibility !== project.visibility) patch.visibility = visibility;
    if (Object.keys(patch).length === 0) {
      onClose();
      return;
    }
    update.mutate(
      { id: project.id, patch },
      { onSuccess: (changed) => onDone(changed), onError: fail },
    );
  };

  const title = project
    ? t(I18nKey.PROJ$SECTION_SETTINGS)
    : t(I18nKey.PROJ$NEW);

  return (
    <ModalBackdrop
      onClose={busy ? undefined : onClose}
      closeOnEscape={!busy}
      aria-label={title}
    >
      <ModalBody
        testID="project-form"
        width="md"
        className="relative dialog-viewport-height dialog-viewport-width items-stretch gap-0 overflow-y-auto border border-border custom-scrollbar"
      >
        <ModalCloseButton
          onClose={onClose}
          testId="project-form-close"
          disabled={busy}
        />
        <h2 className={cn("mb-4 pr-6 wrap-anywhere", modalTitleLgClassName)}>
          {title}
        </h2>
        <form onSubmit={submit} className="flex flex-col gap-4">
          <SettingsInput
            testId="project-name"
            label={t(I18nKey.PROJ$FIELD_NAME)}
            type="text"
            className="w-full"
            value={name}
            onChange={setName}
            error={nameMissing ? t(I18nKey.PROJ$ERROR_NAME) : undefined}
          />
          <label className="flex w-full min-w-0 flex-col gap-2.5">
            <span className="text-sm">{t(I18nKey.PROJ$FIELD_DESCRIPTION)}</span>
            <textarea
              data-testid="project-description"
              rows={4}
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              className={cn(formControlMultilineFieldClassName, "resize-y")}
            />
          </label>
          <SettingsDropdownInput
            testId="project-visibility"
            name="visibility"
            label={t(I18nKey.PROJ$FIELD_VISIBILITY)}
            items={[
              { key: "private", label: t(I18nKey.PROJ$VISIBILITY_PRIVATE) },
              { key: "listed", label: t(I18nKey.PROJ$VISIBILITY_LISTED) },
            ]}
            selectedKey={visibility}
            onSelectionChange={(key) =>
              key && setVisibility(key as ProjectVisibility)
            }
          />
          <div className="flex justify-end gap-3">
            <BrandButton
              type="button"
              variant="secondary"
              testId="project-cancel"
              isDisabled={busy}
              onClick={onClose}
            >
              {t(I18nKey.BUTTON$CANCEL)}
            </BrandButton>
            <BrandButton
              type="submit"
              variant="primary"
              testId="project-save"
              isDisabled={busy}
            >
              {project ? t(I18nKey.PROJ$SAVE) : t(I18nKey.PROJ$CREATE)}
            </BrandButton>
          </div>
        </form>
      </ModalBody>
    </ModalBackdrop>
  );
}
