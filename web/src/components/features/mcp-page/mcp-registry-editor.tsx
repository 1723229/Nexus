import React from "react";
import { useQueryClient } from "@tanstack/react-query";
import { McpTemplates } from "./mcp-templates";
import { McpCredentials } from "./mcp-credentials";
import { HttpError } from "@nexus/client";
import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";
import { useCloseOnEscape } from "#/hooks/use-close-on-escape";
import { ModalCloseButton } from "#/components/shared/modals/modal-close-button";
import { ConfirmationModal } from "#/components/shared/modals/confirmation-modal";
import { BrandButton } from "#/components/features/settings/brand-button";
import { SettingsInput } from "#/components/features/settings/settings-input";
import { resourceField } from "#/components/features/skills/resource-controls";
import {
  displayErrorToast,
  displaySuccessToast,
} from "#/utils/custom-toast-handlers";
import { cn } from "#/utils/utils";
import { formControlMultilineFieldClassName } from "#/utils/form-control-classes";
import { modalTitleLgClassName } from "#/utils/modal-classes";
import type {
  OAuthClient,
  McpScope,
  McpServer,
  McpTransport,
} from "#/api/mcp-registry/mcp-registry.api";
import { useMcpRegistryMutations } from "#/hooks/query/use-mcp-registry";
import {
  EMPTY_MCP_FORM,
  buildCreate,
  buildPatch,
  formFromServer,
  isUnchanged,
  validateForm,
  type McpFormError,
  type McpFormValues,
} from "#/utils/mcp-registry-form";

const oauthFields = [
  ["client_id", I18nKey.RESOURCE$CLIENT_ID],
  ["authorization_endpoint", I18nKey.RESOURCE$AUTH_URL],
  ["token_endpoint", I18nKey.RESOURCE$TOKEN_URL],
  ["revocation_endpoint", I18nKey.RESOURCE$REVOKE_URL],
  ["scope", I18nKey.RESOURCE$SCOPE],
] as const satisfies ReadonlyArray<readonly [keyof OAuthClient, I18nKey]>;

interface McpRegistryEditorProps {
  /** The server being edited; omitted to add one. */
  server?: McpServer;
  /** Whether the account may write the global scope. */
  canWriteGlobal: boolean;
  /** Whether the account may change this server; others only read it. */
  canChange: boolean;
  onClose: () => void;
}

const ERROR_TEXT: Record<McpFormError, I18nKey> = {
  name: I18nKey.SETTINGS$MCP_ERROR_NAME_INVALID,
  command: I18nKey.SETTINGS$MCP_ERROR_COMMAND_NO_SPACES,
  url: I18nKey.SETTINGS$MCP_ERROR_URL_INVALID,
  timeout: I18nKey.SETTINGS$MCP_ERROR_TIMEOUT_INVALID_NUMBER,
  env: I18nKey.SETTINGS$MCP_ERROR_ENV_INVALID_FORMAT,
  headers: I18nKey.SETTINGS$MCP_ERROR_HEADER_INVALID_FORMAT,
};

function apiMessage(error: unknown): string | undefined {
  return error instanceof HttpError ? error.detail : undefined;
}

function Lines({
  testId,
  label,
  value,
  placeholder,
  disabled,
  onChange,
}: {
  testId: string;
  label: string;
  value: string;
  placeholder?: string;
  disabled: boolean;
  onChange: (value: string) => void;
}) {
  return (
    <label className="flex w-full min-w-0 flex-col gap-2.5">
      <span className="text-sm">{label}</span>
      <textarea
        data-testid={testId}
        rows={4}
        value={value}
        disabled={disabled}
        placeholder={placeholder}
        onChange={(event) => onChange(event.target.value)}
        className={cn(
          formControlMultilineFieldClassName,
          "resize-none placeholder:italic",
          "disabled:bg-surface-raised disabled:border-border-subtle",
        )}
      />
    </label>
  );
}

/**
 * Adds a server to the registry, or edits one. Secret values are never shown: a stored name comes
 * back as KEY=********** and stays as it is unless its line is retyped or removed.
 */
export function McpRegistryEditor({
  server,
  canWriteGlobal,
  canChange,
  onClose,
}: McpRegistryEditorProps) {
  const { t } = useTranslation("nexus");
  const cache = useQueryClient();
  const { create, update, remove, test } = useMcpRegistryMutations();
  const [values, setValues] = React.useState<McpFormValues>(
    server ? formFromServer(server) : EMPTY_MCP_FORM,
  );
  const [oauth, setOauth] = React.useState<OAuthClient | undefined>(
    server?.oauth ?? undefined,
  );
  const [invalid, setInvalid] = React.useState<McpFormError | null>(null);
  const [discard, setDiscard] = React.useState(false);
  const [confirmDelete, setConfirmDelete] = React.useState(false);
  const editing = server !== undefined;
  const readOnly = editing && !canChange;
  const globalWriteBlocked =
    !editing && values.scope === "global" && !canWriteGlobal;
  const busy = create.isPending || update.isPending || remove.isPending;
  const remote = values.transport !== "stdio";

  const set = <K extends keyof McpFormValues>(
    key: K,
    value: McpFormValues[K],
  ) => setValues((current) => ({ ...current, [key]: value }));

  const fail = (error: unknown) =>
    displayErrorToast(apiMessage(error) ?? t(I18nKey.MCP$SAVE_FAILED));

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    if (busy || readOnly || globalWriteBlocked) return;

    const problem = validateForm(values);
    setInvalid(problem);
    if (problem) return;

    if (!editing) {
      create.mutate(
        { ...buildCreate(values), ...(remote && oauth ? { oauth } : {}) },
        { onSuccess: onClose, onError: fail },
      );
      return;
    }
    const patch = buildPatch(server, values);
    if (JSON.stringify(server.oauth ?? null) !== JSON.stringify(oauth ?? null))
      patch.oauth = oauth ?? null;
    if (isUnchanged(patch)) {
      onClose();
      return;
    }
    update.mutate(
      { id: server.id, patch },
      { onSuccess: onClose, onError: fail },
    );
  };

  const closeEditor = () => {
    const changed = server
      ? !isUnchanged(buildPatch(server, values)) ||
        JSON.stringify(oauth ?? null) !== JSON.stringify(server.oauth ?? null)
      : Boolean(
          values.name ||
          values.command ||
          values.url ||
          values.args ||
          values.env ||
          values.headers ||
          oauth,
        );
    if (changed && !readOnly) setDiscard(true);
    else onClose();
  };

  useCloseOnEscape(!busy && !discard && !confirmDelete, closeEditor);

  const runTest = () => {
    if (!server) return;
    test.mutate(server.id, {
      onError: fail,
      onSuccess: () =>
        cache.invalidateQueries({ queryKey: ["mcp-auth", server.id] }),
    });
  };

  const outcome = test.data;
  let testText: string | null = null;
  if (outcome?.ok) {
    testText = t(I18nKey.MCP$TEST_SUCCESS, {
      count: outcome.tools?.length ?? 0,
    });
  } else if (outcome) {
    const reason = { error: outcome.error ?? "" };
    if (outcome.error_kind === "timeout") {
      testText = t(I18nKey.MCP$TEST_ERROR_TIMEOUT);
    } else if (outcome.error_kind === "connection") {
      testText = t(I18nKey.MCP$TEST_ERROR_CONNECTION, reason);
    } else {
      testText = t(I18nKey.MCP$TEST_ERROR_UNKNOWN, reason);
    }
  }

  const transports: { key: McpTransport; label: string }[] = [
    { key: "stdio", label: t(I18nKey.SETTINGS$MCP_SERVER_TYPE_STDIO) },
    { key: "http", label: t(I18nKey.SETTINGS$MCP_SERVER_TYPE_SHTTP) },
    { key: "sse", label: t(I18nKey.SETTINGS$MCP_SERVER_TYPE_SSE) },
  ];
  const scopes: { key: McpScope; label: string }[] = [
    { key: "user", label: t(I18nKey.MCP$SCOPE_USER) },
    { key: "global", label: t(I18nKey.MCP$SCOPE_GLOBAL) },
  ];
  const title = editing
    ? t(I18nKey.MCP$EDIT_CUSTOM_TITLE)
    : t(I18nKey.MCP$ADD_CUSTOM_TITLE);

  return (
    <>
      <section
        data-testid="mcp-custom-editor"
        aria-label={title}
        className="relative mx-auto w-full max-w-4xl rounded-xl bg-base-secondary p-4 md:p-6"
      >
        <ModalCloseButton
          onClose={closeEditor}
          testId="mcp-custom-editor-close"
          disabled={busy}
        />
        <h2 className={cn("mb-4 pr-6 wrap-anywhere", modalTitleLgClassName)}>
          {title}
        </h2>
        {!editing && (
          <McpTemplates
            apply={(form, auth) => {
              setValues(form);
              setOauth(auth);
              setInvalid(null);
            }}
          />
        )}
        {server?.version_id && <McpCredentials server={server} />}
        <form
          onSubmit={submit}
          className="mt-4 flex min-w-0 flex-col gap-4 rounded-xl border border-border bg-background p-4 sm:p-5"
        >
          {readOnly ? (
            <p
              data-testid="mcp-readonly-hint"
              className="text-sm text-tertiary-light"
            >
              {t(I18nKey.MCP$SERVER_READONLY)}
            </p>
          ) : null}
          <SettingsInput
            testId="mcp-name"
            label={t(I18nKey.SETTINGS$MCP_SERVER_NAME)}
            type="text"
            className="w-full"
            value={values.name}
            isDisabled={readOnly}
            onChange={(value) => set("name", value)}
            error={invalid === "name" ? t(ERROR_TEXT.name) : undefined}
          />
          <div className="grid min-w-0 gap-4 sm:grid-cols-2">
            <label className="grid gap-2 text-sm">
              {t(I18nKey.SETTINGS$MCP_SERVER_TYPE)}
              <select
                data-testid="mcp-transport"
                className={resourceField}
                disabled={editing}
                value={values.transport}
                onChange={(e) =>
                  set("transport", e.target.value as McpTransport)
                }
              >
                {transports.map(({ key, label }) => (
                  <option key={key} value={key}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            {!editing && (
              <label className="grid gap-2 text-sm">
                {t(I18nKey.MCP$SCOPE_LABEL)}
                <select
                  data-testid="mcp-scope"
                  className={resourceField}
                  value={values.scope}
                  onChange={(e) => set("scope", e.target.value as McpScope)}
                >
                  {scopes.map(({ key, label }) => (
                    <option key={key} value={key}>
                      {label}
                    </option>
                  ))}
                </select>
              </label>
            )}
          </div>
          {globalWriteBlocked ? (
            <p role="status" className="text-xs text-feedback-error">
              {t(I18nKey.COMMON$GLOBAL_SCOPE_ADMIN_ONLY)}
            </p>
          ) : null}

          {remote && (
            <details
              className="space-y-2 rounded-md border border-border p-3"
              open={!!oauth}
            >
              <summary>{t(I18nKey.RESOURCE$OAUTH_PKCE)}</summary>
              <label className="flex items-center gap-2">
                <input
                  data-testid="mcp-oauth-toggle"
                  type="checkbox"
                  disabled={readOnly}
                  checked={!!oauth}
                  onChange={(e) =>
                    setOauth(
                      e.target.checked
                        ? {
                            client_id: "",
                            authorization_endpoint: "",
                            token_endpoint: "",
                          }
                        : undefined,
                    )
                  }
                />
                {t(I18nKey.RESOURCE$USE_OAUTH)}
              </label>
              {oauth &&
                oauthFields.map(([key, label]) => (
                  <SettingsInput
                    key={key}
                    testId={`mcp-oauth-${key}`}
                    label={t(label)}
                    type={key.endsWith("endpoint") ? "url" : "text"}
                    value={oauth[key] ?? ""}
                    isDisabled={readOnly}
                    onChange={(value) =>
                      setOauth({
                        ...oauth,
                        [key]:
                          value ||
                          (key === "revocation_endpoint" ? undefined : ""),
                      })
                    }
                  />
                ))}
            </details>
          )}
          {remote ? (
            <>
              <SettingsInput
                testId="mcp-url"
                label={t(I18nKey.SETTINGS$MCP_URL)}
                type="url"
                className="w-full"
                value={values.url}
                isDisabled={readOnly}
                onChange={(value) => set("url", value)}
                error={invalid === "url" ? t(ERROR_TEXT.url) : undefined}
              />
              <SettingsInput
                testId="mcp-timeout"
                label={t(I18nKey.SETTINGS$MCP_TIMEOUT_LABEL)}
                type="number"
                className="w-full"
                value={values.timeout}
                showOptionalTag
                isDisabled={readOnly}
                onChange={(value) => set("timeout", value)}
                error={
                  invalid === "timeout" ? t(ERROR_TEXT.timeout) : undefined
                }
              />
              <Lines
                testId="mcp-headers"
                label={t(I18nKey.SETTINGS$MCP_HEADERS)}
                value={values.headers}
                placeholder={t(I18nKey.SETTINGS$MCP_HEADERS_PLACEHOLDER)}
                disabled={readOnly}
                onChange={(value) => set("headers", value)}
              />
            </>
          ) : (
            <>
              <SettingsInput
                testId="mcp-command"
                label={t(I18nKey.SETTINGS$MCP_COMMAND)}
                type="text"
                className="w-full"
                value={values.command}
                isDisabled={readOnly}
                onChange={(value) => set("command", value)}
                error={
                  invalid === "command" ? t(ERROR_TEXT.command) : undefined
                }
              />
              <Lines
                testId="mcp-args"
                label={t(I18nKey.SETTINGS$MCP_COMMAND_ARGUMENTS)}
                value={values.args}
                disabled={readOnly}
                onChange={(value) => set("args", value)}
              />
              <p className="-mt-2 text-xs text-tertiary-light">
                {t(I18nKey.SETTINGS$MCP_COMMAND_ARGUMENTS_HELP)}
              </p>
              <Lines
                testId="mcp-env"
                label={t(I18nKey.SETTINGS$MCP_ENVIRONMENT_VARIABLES)}
                value={values.env}
                disabled={readOnly}
                onChange={(value) => set("env", value)}
              />
            </>
          )}
          {invalid === "env" || invalid === "headers" ? (
            <p className="text-xs text-feedback-error">
              {t(ERROR_TEXT[invalid])}
            </p>
          ) : null}
          <p className="text-xs text-tertiary-light">
            {t(I18nKey.MCP$SECRET_HINT)}
          </p>

          {testText ? (
            <p
              data-testid="mcp-test-result"
              className={cn(
                "text-sm",
                outcome?.ok ? "text-feedback-success" : "text-feedback-error",
              )}
            >
              {testText}
              {outcome?.ok && outcome.tools?.length ? (
                <span className="block font-mono text-xs">
                  {outcome.tools.join(", ")}
                </span>
              ) : null}
            </p>
          ) : null}
          <div className="flex flex-wrap justify-between gap-3">
            <div className="flex gap-3">
              {editing && canChange ? (
                <BrandButton
                  type="button"
                  variant="danger"
                  testId="mcp-delete"
                  isDisabled={busy}
                  onClick={() => setConfirmDelete(true)}
                >
                  {t(I18nKey.BUTTON$DELETE)}
                </BrandButton>
              ) : null}
              {editing ? (
                <BrandButton
                  type="button"
                  variant="secondary"
                  testId="mcp-test"
                  isDisabled={busy || test.isPending}
                  onClick={runTest}
                >
                  {test.isPending
                    ? t(I18nKey.MCP$VERIFYING)
                    : t(I18nKey.MCP$TEST_BUTTON)}
                </BrandButton>
              ) : null}
            </div>
            <div className="flex gap-3">
              <BrandButton
                type="button"
                variant="secondary"
                testId="mcp-cancel"
                isDisabled={busy}
                onClick={onClose}
              >
                {t(I18nKey.BUTTON$CANCEL)}
              </BrandButton>
              {readOnly ? null : (
                <BrandButton
                  type="submit"
                  variant="primary"
                  testId="mcp-save"
                  isDisabled={busy || globalWriteBlocked}
                >
                  {editing
                    ? t(I18nKey.SETTINGS$MCP_SAVE_SERVER)
                    : t(I18nKey.SETTINGS$MCP_ADD_SERVER)}
                </BrandButton>
              )}
            </div>
          </div>
        </form>
      </section>
      {discard && (
        <ConfirmationModal
          text={t(I18nKey.ACTION$CONFIRM_CLOSE)}
          onCancel={() => setDiscard(false)}
          onConfirm={onClose}
        />
      )}
      {confirmDelete && server ? (
        <ConfirmationModal
          text={t(I18nKey.SETTINGS$MCP_CONFIRM_DELETE)}
          isConfirming={remove.isPending}
          onCancel={() => setConfirmDelete(false)}
          onConfirm={() =>
            remove.mutate(server.id, {
              onSuccess: () => {
                displaySuccessToast(t(I18nKey.MCP$REMOVE_SUCCESS));
                setConfirmDelete(false);
                onClose();
              },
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
