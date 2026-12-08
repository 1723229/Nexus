import React from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ChevronDown, ShieldKeyhole } from "lucide-react";
import { McpTemplates } from "./mcp-templates";
import { McpCredentials } from "./mcp-credentials";
import formStyles from "#/components/features/skills/resource-form.module.css";
import { HttpError } from "@nexus/client";
import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";
import { useCloseOnEscape } from "#/hooks/use-close-on-escape";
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
      <span className="text-sm font-medium">{label}</span>
      <textarea
        data-testid={testId}
        rows={3}
        value={value}
        disabled={disabled}
        placeholder={placeholder}
        onChange={(event) => onChange(event.target.value)}
        className={cn(
          formControlMultilineFieldClassName,
          "resize-y font-mono leading-relaxed",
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
  const nameInput = React.useRef<HTMLInputElement>(null);
  const titleRef = React.useRef<HTMLHeadingElement>(null);
  React.useLayoutEffect(() => {
    titleRef.current?.focus({ preventScroll: true });
  }, []);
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
        aria-labelledby="mcp-editor-title"
        className={`${formStyles.editor} max-w-4xl`}
      >
        <header className="mb-4 flex flex-wrap items-center gap-x-3 gap-y-1">
          <BrandButton
            type="button"
            variant="secondary"
            onClick={closeEditor}
            testId="mcp-custom-editor-close"
            isDisabled={busy}
            className="border-transparent bg-transparent px-2 text-text-secondary"
            startContent={<ArrowLeft size={16} aria-hidden />}
          >
            {t(I18nKey.COMMON$BACK)}
          </BrandButton>
          <h2
            id="mcp-editor-title"
            tabIndex={-1}
            ref={titleRef}
            className="min-w-0 wrap-anywhere text-2xl font-semibold tracking-tight"
          >
            {title}
          </h2>
        </header>
        {!editing && (
          <McpTemplates
            apply={(form, auth) => {
              setValues(form);
              setOauth(auth);
              setInvalid(null);
              nameInput.current?.focus();
            }}
          />
        )}
        {server?.version_id && <McpCredentials server={server} />}
        <form onSubmit={submit} className="mt-4 flex min-w-0 flex-col gap-4">
          {readOnly ? (
            <p
              data-testid="mcp-readonly-hint"
              className="rounded-lg border border-border bg-surface px-3 py-2 text-sm text-text-secondary"
            >
              {t(I18nKey.MCP$SERVER_READONLY)}
            </p>
          ) : null}
          <div
            className={cn(
              formStyles.panel,
              formStyles.fields,
              "grid min-w-0 gap-4",
            )}
          >
            <div
              className={cn(
                "grid min-w-0 gap-4",
                editing ? "sm:grid-cols-2" : "sm:grid-cols-3",
              )}
            >
              <SettingsInput
                ref={nameInput}
                testId="mcp-name"
                label={t(I18nKey.SETTINGS$MCP_SERVER_NAME)}
                type="text"
                className="w-full"
                value={values.name}
                isDisabled={readOnly}
                onChange={(value) => set("name", value)}
                error={invalid === "name" ? t(ERROR_TEXT.name) : undefined}
              />
              <label className="grid content-start gap-2.5 text-sm">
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
                <label className="grid content-start gap-2.5 text-sm">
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
            {remote ? (
              <>
                <div className="grid min-w-0 gap-4 sm:grid-cols-3">
                  <SettingsInput
                    testId="mcp-url"
                    label={t(I18nKey.SETTINGS$MCP_URL)}
                    type="url"
                    className="sm:col-span-2"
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
                </div>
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
                <div className="grid min-w-0 gap-4 sm:grid-cols-2">
                  <div className="min-w-0">
                    <Lines
                      testId="mcp-args"
                      label={t(I18nKey.SETTINGS$MCP_COMMAND_ARGUMENTS)}
                      value={values.args}
                      disabled={readOnly}
                      onChange={(value) => set("args", value)}
                    />
                    <p className="mt-2 text-xs text-tertiary-light">
                      {t(I18nKey.SETTINGS$MCP_COMMAND_ARGUMENTS_HELP)}
                    </p>
                  </div>
                  <Lines
                    testId="mcp-env"
                    label={t(I18nKey.SETTINGS$MCP_ENVIRONMENT_VARIABLES)}
                    value={values.env}
                    disabled={readOnly}
                    onChange={(value) => set("env", value)}
                  />
                </div>
              </>
            )}
            {invalid === "env" || invalid === "headers" ? (
              <p role="alert" className="text-xs text-feedback-error">
                {t(ERROR_TEXT[invalid])}
              </p>
            ) : null}
            <p className="text-xs text-tertiary-light">
              {t(I18nKey.MCP$SECRET_HINT)}
            </p>
          </div>

          {remote && (
            <details className={formStyles.disclosure} open={!!oauth}>
              <summary>
                <ShieldKeyhole size={15} aria-hidden />
                {t(I18nKey.RESOURCE$OAUTH_PKCE)}
                <ChevronDown size={15} aria-hidden />
              </summary>
              <div
                className={`${formStyles.fields} grid gap-3 p-3 sm:grid-cols-2`}
              >
                <label className="flex items-center gap-2 text-sm sm:col-span-2">
                  <input
                    data-testid="mcp-oauth-toggle"
                    className={formStyles.check}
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
              </div>
            </details>
          )}

          {testText ? (
            <p
              data-testid="mcp-test-result"
              role="status"
              className={cn(
                "rounded-lg px-3 py-2 text-sm",
                outcome?.ok
                  ? "bg-feedback-success/10 text-feedback-success"
                  : "bg-feedback-error/10 text-feedback-error",
              )}
            >
              {testText}
              {outcome?.ok && outcome.tools?.length ? (
                <span className="mt-1 block wrap-anywhere font-mono text-xs">
                  {outcome.tools.join(", ")}
                </span>
              ) : null}
            </p>
          ) : null}
          <div className={formStyles.footer}>
            <div className="flex flex-wrap gap-2">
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
            <div className="ml-auto flex flex-wrap justify-end gap-2">
              <BrandButton
                type="button"
                variant="secondary"
                testId="mcp-cancel"
                isDisabled={busy}
                onClick={closeEditor}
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
