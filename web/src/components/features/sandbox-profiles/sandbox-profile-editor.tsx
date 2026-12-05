import React from "react";
import { HttpError } from "@nexus/client";
import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";
import { ModalBackdrop } from "#/components/shared/modals/modal-backdrop";
import { ModalBody } from "#/components/shared/modals/modal-body";
import { ModalCloseButton } from "#/components/shared/modals/modal-close-button";
import { BrandButton } from "#/components/features/settings/brand-button";
import { SettingsInput } from "#/components/features/settings/settings-input";
import { displayErrorToast } from "#/utils/custom-toast-handlers";
import { cn } from "#/utils/utils";
import { formControlMultilineFieldClassName } from "#/utils/form-control-classes";
import { modalTitleLgClassName } from "#/utils/modal-classes";
import type { SandboxProfile } from "#/api/sandbox-profile-service/sandbox-profile-service.api";
import { useSandboxProfileMutations } from "#/hooks/query/use-sandbox-profiles";
import {
  buildProfileInput,
  buildProfilePatch,
  emptyProfileForm,
  formFromProfile,
  validateProfileForm,
  type SandboxProfileFormError,
  type SandboxProfileFormValues,
} from "#/utils/sandbox-profile-form";

const ERROR_TEXT: Record<SandboxProfileFormError, I18nKey> = {
  name: I18nKey.SBOX$ERROR_NAME,
  dockerfile: I18nKey.SBOX$ERROR_DOCKERFILE,
  environment: I18nKey.SBOX$ERROR_ENVIRONMENT,
  cpu: I18nKey.SBOX$ERROR_NUMBER,
  memory: I18nKey.SBOX$ERROR_NUMBER,
  pids: I18nKey.SBOX$ERROR_NUMBER,
  files: I18nKey.SBOX$ERROR_FILES,
};

interface SandboxProfileEditorProps {
  defaultDockerfile: string;
  /** The profile being edited; omitted to add one. */
  profile?: SandboxProfile;
  onClose: () => void;
}

/** Adds a sandbox profile or edits one; the API checks the Dockerfile itself and its answer is shown as it is. */
export function SandboxProfileEditor({
  defaultDockerfile,
  profile,
  onClose,
}: SandboxProfileEditorProps) {
  const { t } = useTranslation("nexus");
  const { create, update } = useSandboxProfileMutations();
  const [values, setValues] = React.useState<SandboxProfileFormValues>(
    profile ? formFromProfile(profile) : emptyProfileForm(defaultDockerfile),
  );
  const [invalid, setInvalid] = React.useState<SandboxProfileFormError | null>(
    null,
  );
  const busy = create.isPending || update.isPending;

  const set = <K extends keyof SandboxProfileFormValues>(
    key: K,
    value: SandboxProfileFormValues[K],
  ) => setValues((current) => ({ ...current, [key]: value }));

  const setFile = (index: number, field: "path" | "content", value: string) =>
    set(
      "files",
      values.files.map((row, at) =>
        at === index ? { ...row, [field]: value } : row,
      ),
    );

  const fail = (error: unknown) =>
    displayErrorToast(
      (error instanceof HttpError ? error.detail : undefined) ??
        t(I18nKey.SBOX$SAVE_FAILED),
    );

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    const problem = validateProfileForm(values);
    setInvalid(problem);
    if (problem) return;

    if (!profile) {
      create.mutate(buildProfileInput(values), {
        onSuccess: onClose,
        onError: fail,
      });
      return;
    }
    const patch = buildProfilePatch(profile, values);
    if (Object.keys(patch).length === 0) {
      onClose();
      return;
    }
    update.mutate(
      { id: profile.id, patch },
      { onSuccess: onClose, onError: fail },
    );
  };

  const title = profile ? t(I18nKey.SBOX$EDIT) : t(I18nKey.SBOX$ADD);
  const error = (field: SandboxProfileFormError) =>
    invalid === field ? t(ERROR_TEXT[field]) : undefined;

  return (
    <ModalBackdrop
      onClose={busy ? undefined : onClose}
      closeOnEscape={!busy}
      aria-label={title}
    >
      <ModalBody
        testID="sandbox-profile-editor"
        width="xl"
        className="relative dialog-viewport-height dialog-viewport-width items-stretch gap-0 overflow-y-auto border border-border custom-scrollbar"
      >
        <ModalCloseButton
          onClose={onClose}
          testId="sandbox-profile-editor-close"
          disabled={busy}
        />
        <h2 className={cn("mb-4 pr-6 wrap-anywhere", modalTitleLgClassName)}>
          {title}
        </h2>
        <form onSubmit={submit} className="flex flex-col gap-4">
          <SettingsInput
            testId="sandbox-name"
            label={t(I18nKey.SBOX$FIELD_NAME)}
            type="text"
            className="w-full"
            value={values.name}
            onChange={(value) => set("name", value)}
            error={error("name")}
          />
          <SettingsInput
            testId="sandbox-description"
            label={t(I18nKey.SBOX$FIELD_DESCRIPTION)}
            type="text"
            className="w-full"
            showOptionalTag
            value={values.description}
            onChange={(value) => set("description", value)}
          />
          <label className="flex w-full min-w-0 flex-col gap-2.5">
            <span className="text-sm">{t(I18nKey.SBOX$FIELD_DOCKERFILE)}</span>
            <textarea
              data-testid="sandbox-dockerfile"
              rows={8}
              value={values.dockerfile}
              onChange={(event) => set("dockerfile", event.target.value)}
              className={cn(
                formControlMultilineFieldClassName,
                "resize-y font-mono",
              )}
            />
            <span className="text-xs text-tertiary-light">
              {t(I18nKey.SBOX$FIELD_DOCKERFILE_HINT)}
            </span>
            {error("dockerfile") ? (
              <span className="text-xs text-feedback-error">
                {error("dockerfile")}
              </span>
            ) : null}
          </label>

          <fieldset className="flex flex-col gap-3">
            <legend className="mb-1 text-sm">
              {t(I18nKey.SBOX$FIELD_FILES)}
            </legend>
            {values.files.map((row, index) => (
              <div
                // The rows have no identity of their own; the list only grows and shrinks at a chosen row.
                // eslint-disable-next-line react/no-array-index-key
                key={index}
                data-testid="sandbox-file-row"
                className="flex flex-col gap-2 rounded-lg border border-border p-3"
              >
                <SettingsInput
                  testId={`sandbox-file-path-${index}`}
                  label={t(I18nKey.SBOX$FILE_PATH)}
                  type="text"
                  className="w-full font-mono"
                  value={row.path}
                  onChange={(value) => setFile(index, "path", value)}
                />
                <textarea
                  data-testid={`sandbox-file-content-${index}`}
                  aria-label={t(I18nKey.SBOX$FILE_CONTENT)}
                  rows={4}
                  value={row.content}
                  onChange={(event) =>
                    setFile(index, "content", event.target.value)
                  }
                  className={cn(
                    formControlMultilineFieldClassName,
                    "resize-y font-mono",
                  )}
                />
                <div>
                  <BrandButton
                    type="button"
                    variant="secondary"
                    testId={`sandbox-file-remove-${index}`}
                    onClick={() =>
                      set(
                        "files",
                        values.files.filter((_, at) => at !== index),
                      )
                    }
                  >
                    {t(I18nKey.SBOX$FILE_REMOVE)}
                  </BrandButton>
                </div>
              </div>
            ))}
            {error("files") ? (
              <span className="text-xs text-feedback-error">
                {error("files")}
              </span>
            ) : null}
            <div>
              <BrandButton
                type="button"
                variant="secondary"
                testId="sandbox-file-add"
                onClick={() =>
                  set("files", [...values.files, { path: "", content: "" }])
                }
              >
                {t(I18nKey.SBOX$FILE_ADD)}
              </BrandButton>
            </div>
          </fieldset>

          <label className="flex w-full min-w-0 flex-col gap-2.5">
            <span className="text-sm">{t(I18nKey.SBOX$FIELD_ENVIRONMENT)}</span>
            <textarea
              data-testid="sandbox-environment"
              rows={3}
              value={values.environment}
              onChange={(event) => set("environment", event.target.value)}
              className={cn(
                formControlMultilineFieldClassName,
                "resize-y font-mono",
              )}
            />
            <span className="text-xs text-tertiary-light">
              {t(I18nKey.SBOX$FIELD_ENVIRONMENT_HINT)}
            </span>
            {error("environment") ? (
              <span className="text-xs text-feedback-error">
                {error("environment")}
              </span>
            ) : null}
          </label>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <SettingsInput
              testId="sandbox-cpu"
              label={t(I18nKey.SBOX$FIELD_CPU)}
              type="text"
              className="w-full"
              value={values.cpu}
              onChange={(value) => set("cpu", value)}
              error={error("cpu")}
            />
            <SettingsInput
              testId="sandbox-memory"
              label={t(I18nKey.SBOX$FIELD_MEMORY)}
              type="text"
              className="w-full"
              value={values.memory}
              onChange={(value) => set("memory", value)}
              error={error("memory")}
            />
            <SettingsInput
              testId="sandbox-pids"
              label={t(I18nKey.SBOX$FIELD_PIDS)}
              type="text"
              className="w-full"
              value={values.pids}
              onChange={(value) => set("pids", value)}
              error={error("pids")}
            />
          </div>

          <div className="flex justify-end gap-3">
            <BrandButton
              type="button"
              variant="secondary"
              testId="sandbox-cancel"
              isDisabled={busy}
              onClick={onClose}
            >
              {t(I18nKey.BUTTON$CANCEL)}
            </BrandButton>
            <BrandButton
              type="submit"
              variant="primary"
              testId="sandbox-save"
              isDisabled={busy}
            >
              {t(I18nKey.SBOX$SAVE)}
            </BrandButton>
          </div>
        </form>
      </ModalBody>
    </ModalBackdrop>
  );
}
