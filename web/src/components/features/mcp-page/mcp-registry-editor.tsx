import React from "react";
import { HttpError } from "@nexus/client";
import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";
import { ModalBackdrop } from "#/components/shared/modals/modal-backdrop";
import { ModalBody } from "#/components/shared/modals/modal-body";
import { ModalCloseButton } from "#/components/shared/modals/modal-close-button";
import { ConfirmationModal } from "#/components/shared/modals/confirmation-modal";
import { BrandButton } from "#/components/features/settings/brand-button";
import { SettingsInput } from "#/components/features/settings/settings-input";
import { SettingsDropdownInput } from "#/components/features/settings/settings-dropdown-input";
import {
  displayErrorToast,
  displaySuccessToast,
} from "#/utils/custom-toast-handlers";
import { cn } from "#/utils/utils";
import { formControlMultilineFieldClassName } from "#/utils/form-control-classes";
import { modalTitleLgClassName } from "#/utils/modal-classes";
import type {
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
  const { create, update, remove, test } = useMcpRegistryMutations();
  const [values, setValues] = React.useState<McpFormValues>(
    server ? formFromServer(server) : EMPTY_MCP_FORM,
  );
  const [invalid, setInvalid] = React.useState<McpFormError | null>(null);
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
      create.mutate(buildCreate(values), { onSuccess: onClose, onError: fail });
      return;
    }
    const patch = buildPatch(server, values);
    if (isUnchanged(patch)) {
      onClose();
      return;
    }
    update.mutate(
      { id: server.id, patch },
      { onSuccess: onClose, onError: fail },
    );
  };

  const runTest = () => {
    if (!server) return;
    test.mutate(server.id, { onError: fail });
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
      <ModalBackdrop
        onClose={busy ? undefined : onClose}
        closeOnEscape={!busy}
        aria-label={title}
      >
        <ModalBody
          testID="mcp-custom-editor"
          width="md"
          className="relative dialog-viewport-height dialog-viewport-width items-stretch gap-0 overflow-y-auto border border-border custom-scrollbar"
        >
          <ModalCloseButton
            onClose={onClose}
            testId="mcp-custom-editor-close"
            disabled={busy}
          />
          <h2 className={cn("mb-4 pr-6 wrap-anywhere", modalTitleLgClassName)}>
            {title}
          </h2>
          <form onSubmit={submit} className="flex flex-col gap-4">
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
            <SettingsDropdownInput
              testId="mcp-transport"
              name="transport"
              label={t(I18nKey.SETTINGS$MCP_SERVER_TYPE)}
              items={transports}
              selectedKey={values.transport}
              isDisabled={editing}
              onSelectionChange={(key) =>
                key && set("transport", key as McpTransport)
              }
            />
            {!editing ? (
              <SettingsDropdownInput
                testId="mcp-scope"
                isClearable={false}
                name="scope"
                label={t(I18nKey.MCP$SCOPE_LABEL)}
                items={scopes}
                selectedKey={values.scope}
                onSelectionChange={(key) =>
                  key && set("scope", key as McpScope)
                }
              />
            ) : null}
            {globalWriteBlocked ? (
              <p role="status" className="text-xs text-feedback-error">
                {t(I18nKey.COMMON$GLOBAL_SCOPE_ADMIN_ONLY)}
              </p>
            ) : null}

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
              </p>
            ) : null}
            {editing && !remote ? (
              <p className="text-xs text-tertiary-light">
                {t(I18nKey.MCP$STDIO_NOT_TESTABLE)}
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
                {editing && remote ? (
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
        </ModalBody>
      </ModalBackdrop>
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
