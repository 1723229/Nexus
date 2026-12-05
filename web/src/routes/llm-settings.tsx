import React from "react";
import { HttpError } from "@nexus/client";
import { useTranslation } from "react-i18next";
import { BrandButton } from "#/components/features/settings/brand-button";
import { SettingsInput } from "#/components/features/settings/settings-input";
import { ConfirmationModal } from "#/components/shared/modals/confirmation-modal";
import { I18nKey } from "#/i18n/declaration";
import type {
  AdapterStatus,
  ModelAdapter,
} from "#/api/model-service/model-service.api";
import {
  useModelMutations,
  useModelStatus,
} from "#/hooks/query/use-model-status";
import {
  displayErrorToast,
  displaySuccessToast,
} from "#/utils/custom-toast-handlers";
import { cn } from "#/utils/utils";

const ADAPTER_LABEL: Record<ModelAdapter, string> = {
  "claude-code": "Claude Code",
  codex: "Codex",
};

function sourceText(
  status: AdapterStatus,
  t: (key: I18nKey) => string,
): string {
  if (status.source === "personal")
    return status.subscription
      ? t(I18nKey.MODELPAGE$SOURCE_SUBSCRIPTION)
      : t(I18nKey.MODELPAGE$SOURCE_PERSONAL);
  if (status.source === "default") return t(I18nKey.MODELPAGE$SOURCE_DEFAULT);
  return t(I18nKey.MODELPAGE$SOURCE_NONE);
}

/** One adapter: which key it runs on now, and the form for the account's own key, endpoint and model. */
function AdapterCard({ status }: { status: AdapterStatus }) {
  const { t } = useTranslation("nexus");
  const { save, removeKey } = useModelMutations();
  const [apiKey, setApiKey] = React.useState("");
  const [baseUrl, setBaseUrl] = React.useState(
    status.source === "personal" ? (status.base_url ?? "") : "",
  );
  const [model, setModel] = React.useState(
    status.source === "personal" ? (status.model ?? "") : "",
  );
  const [confirmRemove, setConfirmRemove] = React.useState(false);
  const agent = status.agent_kind;
  const own = status.source === "personal";
  const busy = save.isPending || removeKey.isPending;

  const fail = (error: unknown) =>
    displayErrorToast(
      (error instanceof HttpError ? error.detail : undefined) ??
        t(I18nKey.MODELPAGE$SAVE_FAILED),
    );

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    const typedKey = apiKey.trim();
    // Without a key of its own, an endpoint or model has nothing to apply to.
    if (!own && !typedKey) return;
    save.mutate(
      {
        agent,
        apiKey: typedKey,
        baseUrl:
          baseUrl.trim() === (status.base_url ?? "") && own ? null : baseUrl,
        model: model.trim() === (status.model ?? "") && own ? null : model,
      },
      {
        onSuccess: () => {
          setApiKey("");
          displaySuccessToast(t(I18nKey.MODELPAGE$SAVED));
        },
        onError: fail,
      },
    );
  };

  return (
    <section
      data-testid={`model-card-${agent}`}
      className="flex flex-col gap-4 rounded-xl border border-border p-5"
    >
      <header className="flex flex-col gap-1">
        <h2 className="text-base font-semibold">{ADAPTER_LABEL[agent]}</h2>
        <p
          data-testid={`model-source-${agent}`}
          data-source={status.source}
          className={cn(
            "text-sm",
            status.source === "none"
              ? "text-feedback-error"
              : "text-tertiary-light",
          )}
        >
          {sourceText(status, t)}
        </p>
        {status.base_url ? (
          <p className="text-xs text-tertiary-alt">
            {t(I18nKey.MODELPAGE$ENDPOINT_AT, { url: status.base_url })}
          </p>
        ) : null}
        {status.source !== "none" ? (
          <p
            data-testid={`model-current-${agent}`}
            className="text-xs text-tertiary-alt"
          >
            {status.model
              ? t(I18nKey.MODELPAGE$MODEL_IS, { model: status.model })
              : t(I18nKey.MODELPAGE$MODEL_ADAPTER_CHOICE)}
          </p>
        ) : null}
        {status.unreadable ? (
          <p className="text-xs text-feedback-error">
            {t(I18nKey.MODELPAGE$UNREADABLE)}
          </p>
        ) : null}
      </header>

      <form onSubmit={submit} className="flex flex-col gap-4">
        <SettingsInput
          testId={`model-key-${agent}`}
          label={t(I18nKey.MODELPAGE$FIELD_KEY)}
          type="password"
          className="w-full"
          value={apiKey}
          onChange={setApiKey}
        />
        <p className="-mt-2 text-xs text-tertiary-light">
          {t(I18nKey.MODELPAGE$FIELD_KEY_HINT)}
        </p>
        <SettingsInput
          testId={`model-endpoint-${agent}`}
          label={t(I18nKey.MODELPAGE$FIELD_ENDPOINT)}
          type="url"
          className="w-full"
          showOptionalTag
          value={baseUrl}
          onChange={setBaseUrl}
        />
        <p className="-mt-2 text-xs text-tertiary-light">
          {t(I18nKey.MODELPAGE$FIELD_ENDPOINT_HINT)}
        </p>
        <SettingsInput
          testId={`model-name-${agent}`}
          label={t(I18nKey.MODELPAGE$FIELD_MODEL)}
          type="text"
          className="w-full"
          showOptionalTag
          value={model}
          onChange={setModel}
        />
        <p className="-mt-2 text-xs text-tertiary-light">
          {t(I18nKey.MODELPAGE$FIELD_MODEL_HINT)}
          {status.source === "default" && status.models.length > 0
            ? ` ${status.models.join(", ")}`
            : ""}
        </p>
        <div className="flex justify-between gap-3">
          {own ? (
            <BrandButton
              type="button"
              variant="danger"
              testId={`model-remove-${agent}`}
              isDisabled={busy}
              onClick={() => setConfirmRemove(true)}
            >
              {t(I18nKey.MODELPAGE$REMOVE_KEY)}
            </BrandButton>
          ) : (
            <span />
          )}
          <BrandButton
            type="submit"
            variant="primary"
            testId={`model-save-${agent}`}
            isDisabled={busy || (!own && !apiKey.trim())}
          >
            {t(I18nKey.MODELPAGE$SAVE)}
          </BrandButton>
        </div>
      </form>

      {confirmRemove ? (
        <ConfirmationModal
          text={t(I18nKey.MODELPAGE$CONFIRM_REMOVE)}
          isConfirming={removeKey.isPending}
          onCancel={() => setConfirmRemove(false)}
          onConfirm={() =>
            removeKey.mutate(agent, {
              onSuccess: () => {
                setConfirmRemove(false);
                setBaseUrl("");
                setModel("");
              },
              onError: (error) => {
                fail(error);
                setConfirmRemove(false);
              },
            })
          }
        />
      ) : null}
    </section>
  );
}

export default function LlmSettingsRoute() {
  const { t } = useTranslation("nexus");
  const { data: statuses, isLoading, isError } = useModelStatus();

  return (
    <main
      data-testid="model-settings-screen"
      className="mx-auto flex w-full max-w-200 flex-col gap-6 p-4 lg:p-8"
    >
      <div className="space-y-1">
        <h1 className="text-xl font-medium leading-6 text-foreground">
          {t(I18nKey.MODELPAGE$TITLE)}
        </h1>
        <p className="text-sm text-tertiary-light">
          {t(I18nKey.MODELPAGE$DESCRIPTION)}
        </p>
      </div>
      {isLoading ? (
        <div className="h-8 w-8 animate-spin rounded-full border-2 border-transparent border-t-contrast" />
      ) : null}
      {isError ? (
        <p className="text-sm text-feedback-error">
          {t(I18nKey.ERROR$GENERIC)}
        </p>
      ) : null}
      {(statuses ?? []).map((status) => (
        <AdapterCard key={status.agent_kind} status={status} />
      ))}
    </main>
  );
}
