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
import { SettingsSwitch } from "#/components/features/settings/settings-switch";
import { displayErrorToast } from "#/utils/custom-toast-handlers";
import { cn } from "#/utils/utils";
import { modalTitleLgClassName } from "#/utils/modal-classes";
import type {
  EndpointAgent,
  ModelEndpoint,
} from "#/api/model-endpoint-service/model-endpoint-service.api";
import { useModelEndpointMutations } from "#/hooks/query/use-model-endpoints";
import {
  buildEndpointInput,
  buildEndpointPatch,
  emptyEndpointForm,
  formFromEndpoint,
  validateEndpointForm,
  type ModelEndpointFormError,
  type ModelEndpointFormValues,
} from "#/utils/model-endpoint-form";

const ERROR_TEXT: Record<ModelEndpointFormError, I18nKey> = {
  name: I18nKey.MEP$ERROR_NAME,
  key: I18nKey.MEP$ERROR_KEY,
};

interface ModelEndpointEditorProps {
  /** The endpoint being edited; omitted to add one. */
  endpoint?: ModelEndpoint;
  onClose: () => void;
}

/** Adds a model endpoint or edits one; a key left empty on an edit keeps the stored one. */
export function ModelEndpointEditor({
  endpoint,
  onClose,
}: ModelEndpointEditorProps) {
  const { t } = useTranslation("nexus");
  const { create, update } = useModelEndpointMutations();
  const [values, setValues] = React.useState<ModelEndpointFormValues>(
    endpoint ? formFromEndpoint(endpoint) : emptyEndpointForm(),
  );
  const [invalid, setInvalid] = React.useState<ModelEndpointFormError | null>(
    null,
  );
  const busy = create.isPending || update.isPending;

  const set = <K extends keyof ModelEndpointFormValues>(
    key: K,
    value: ModelEndpointFormValues[K],
  ) => setValues((current) => ({ ...current, [key]: value }));

  const fail = (error: unknown) =>
    displayErrorToast(
      (error instanceof HttpError ? error.detail : undefined) ??
        t(I18nKey.MEP$SAVE_FAILED),
    );

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    const problem = validateEndpointForm(values, endpoint !== undefined);
    setInvalid(problem);
    if (problem) return;

    if (!endpoint) {
      create.mutate(buildEndpointInput(values), {
        onSuccess: onClose,
        onError: fail,
      });
      return;
    }
    const patch = buildEndpointPatch(endpoint, values);
    if (Object.keys(patch).length === 0) {
      onClose();
      return;
    }
    update.mutate(
      { id: endpoint.id, patch },
      { onSuccess: onClose, onError: fail },
    );
  };

  const agents: { key: EndpointAgent; label: string }[] = [
    { key: "claude-code", label: "Claude Code" },
    { key: "codex", label: "Codex" },
  ];
  const title = endpoint ? t(I18nKey.MEP$EDIT) : t(I18nKey.MEP$ADD);

  return (
    <ModalBackdrop
      onClose={busy ? undefined : onClose}
      closeOnEscape={!busy}
      aria-label={title}
    >
      <ModalBody
        testID="model-endpoint-editor"
        width="md"
        className="relative dialog-viewport-height dialog-viewport-width items-stretch gap-0 overflow-y-auto border border-border custom-scrollbar"
      >
        <ModalCloseButton
          onClose={onClose}
          testId="model-endpoint-editor-close"
          disabled={busy}
        />
        <h2 className={cn("mb-4 pr-6 wrap-anywhere", modalTitleLgClassName)}>
          {title}
        </h2>
        <form onSubmit={submit} className="flex flex-col gap-4">
          {endpoint ? null : (
            <SettingsDropdownInput
              testId="endpoint-agent"
              name="agent_kind"
              label={t(I18nKey.MEP$FIELD_AGENT)}
              items={agents}
              selectedKey={values.agent_kind}
              onSelectionChange={(key) =>
                key && set("agent_kind", key as EndpointAgent)
              }
            />
          )}
          <SettingsInput
            testId="endpoint-name"
            label={t(I18nKey.MEP$FIELD_NAME)}
            type="text"
            className="w-full"
            value={values.name}
            onChange={(value) => set("name", value)}
            error={invalid === "name" ? t(ERROR_TEXT.name) : undefined}
          />
          <SettingsInput
            testId="endpoint-key"
            label={t(I18nKey.MEP$FIELD_KEY)}
            type="password"
            className="w-full"
            value={values.api_key}
            onChange={(value) => set("api_key", value)}
            error={invalid === "key" ? t(ERROR_TEXT.key) : undefined}
          />
          {endpoint ? (
            <p className="-mt-2 text-xs text-tertiary-light">
              {endpoint.api_key_masked} · {t(I18nKey.MEP$FIELD_KEY_KEEP)}
            </p>
          ) : null}
          <SettingsInput
            testId="endpoint-base-url"
            label={t(I18nKey.MEP$FIELD_BASE_URL)}
            type="url"
            className="w-full"
            showOptionalTag
            value={values.base_url}
            onChange={(value) => set("base_url", value)}
          />
          <p className="-mt-2 text-xs text-tertiary-light">
            {t(I18nKey.MEP$FIELD_BASE_URL_HINT)}
          </p>
          <SettingsInput
            testId="endpoint-default-model"
            label={t(I18nKey.MEP$FIELD_DEFAULT_MODEL)}
            type="text"
            className="w-full"
            showOptionalTag
            value={values.default_model}
            onChange={(value) => set("default_model", value)}
          />
          <SettingsInput
            testId="endpoint-models"
            label={t(I18nKey.MEP$FIELD_MODELS)}
            type="text"
            className="w-full"
            showOptionalTag
            value={values.models}
            onChange={(value) => set("models", value)}
          />
          <p className="-mt-2 text-xs text-tertiary-light">
            {t(I18nKey.MEP$FIELD_MODELS_HINT)}
          </p>
          <SettingsSwitch
            testId="endpoint-enabled"
            isToggled={values.enabled}
            onToggle={(value) => set("enabled", value)}
          >
            {t(I18nKey.MEP$FIELD_ENABLED)}
          </SettingsSwitch>
          <SettingsSwitch
            testId="endpoint-is-default"
            isToggled={values.is_default}
            onToggle={(value) => set("is_default", value)}
          >
            {t(I18nKey.MEP$FIELD_IS_DEFAULT)}
          </SettingsSwitch>
          <div className="flex justify-end gap-3">
            <BrandButton
              type="button"
              variant="secondary"
              testId="endpoint-cancel"
              isDisabled={busy}
              onClick={onClose}
            >
              {t(I18nKey.BUTTON$CANCEL)}
            </BrandButton>
            <BrandButton
              type="submit"
              variant="primary"
              testId="endpoint-save"
              isDisabled={busy}
            >
              {t(I18nKey.MEP$SAVE)}
            </BrandButton>
          </div>
        </form>
      </ModalBody>
    </ModalBackdrop>
  );
}
