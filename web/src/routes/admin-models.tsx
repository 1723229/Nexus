import React from "react";
import { HttpError } from "@nexus/client";
import { useTranslation } from "react-i18next";
import { BrandButton } from "#/components/features/settings/brand-button";
import { QueryFeedback } from "#/components/shared/query-feedback";
import { ConfirmationModal } from "#/components/shared/modals/confirmation-modal";
import { ModelEndpointEditor } from "#/components/features/model-endpoints/model-endpoint-editor";
import {
  useModelEndpointMutations,
  useModelEndpoints,
} from "#/hooks/query/use-model-endpoints";
import { useCurrentUser } from "#/hooks/query/use-current-user";
import { I18nKey } from "#/i18n/declaration";
import type { ModelEndpoint } from "#/api/model-endpoint-service/model-endpoint-service.api";
import { displayErrorToast } from "#/utils/custom-toast-handlers";
import {
  extensionModuleCardSurfaceClassName,
  extensionModuleEmptyStateClassName,
} from "#/utils/extension-module-card-classes";
import { cn } from "#/utils/utils";

const AGENT_LABEL = { "claude-code": "Claude Code", codex: "Codex" } as const;

/** The platform's model endpoints: the default key and address accounts without their own run on. */
export default function AdminModels() {
  const { t } = useTranslation("nexus");
  const { data: user } = useCurrentUser();
  const { data: endpoints, isError, refetch } = useModelEndpoints();
  const { update, remove } = useModelEndpointMutations();
  const [editing, setEditing] = React.useState<ModelEndpoint | "new" | null>(
    null,
  );
  const [deleting, setDeleting] = React.useState<ModelEndpoint | null>(null);

  const fail = (error: unknown) =>
    displayErrorToast(
      (error instanceof HttpError ? error.detail : undefined) ??
        t(I18nKey.ERROR$GENERIC),
    );

  if (user && user.is_superuser !== true) {
    return (
      <p data-testid="endpoints-admin-only" className="text-sm text-contrast">
        {t(I18nKey.MEP$ADMIN_ONLY)}
      </p>
    );
  }
  if (!endpoints) {
    return (
      <div data-testid="endpoints-page">
        <QueryFeedback onRetry={isError ? () => void refetch() : undefined} />
      </div>
    );
  }

  return (
    <div data-testid="endpoints-page" className="flex flex-col gap-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <p className="max-w-2xl flex-1 basis-64 text-sm text-tertiary-light">
          {t(I18nKey.MEP$DESCRIPTION)}
        </p>
        <BrandButton
          type="button"
          variant="secondary"
          testId="endpoint-add"
          className="flex-shrink-0 whitespace-nowrap"
          onClick={() => setEditing("new")}
        >
          {t(I18nKey.MEP$ADD)}
        </BrandButton>
      </div>

      {endpoints.length === 0 ? (
        <div
          data-testid="endpoints-empty"
          className={extensionModuleEmptyStateClassName}
        >
          <p className="text-sm text-contrast">{t(I18nKey.MEP$EMPTY)}</p>
        </div>
      ) : (
        <ul className="flex flex-col gap-3">
          {endpoints.map((endpoint) => (
            <li
              key={endpoint.id}
              data-testid="endpoint-item"
              data-endpoint-id={endpoint.id}
              className={cn(
                "flex flex-col gap-3 p-4",
                extensionModuleCardSurfaceClassName,
              )}
            >
              <header className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="min-w-0 text-sm font-semibold wrap-anywhere">
                  {endpoint.name}
                  <span className="ml-2 text-xs font-normal text-tertiary-light">
                    {AGENT_LABEL[endpoint.agent_kind]}
                  </span>
                  {endpoint.is_default ? (
                    <span
                      data-testid="endpoint-default-badge"
                      className="ml-2 rounded-full bg-surface-raised px-2 py-0.5 text-2xs text-tertiary-light"
                    >
                      {t(I18nKey.MEP$DEFAULT)}
                    </span>
                  ) : null}
                  {endpoint.enabled ? null : (
                    <span
                      data-testid="endpoint-disabled-badge"
                      className="ml-2 rounded-full bg-surface-raised px-2 py-0.5 text-2xs text-feedback-error"
                    >
                      {t(I18nKey.MEP$DISABLED)}
                    </span>
                  )}
                </h3>
              </header>
              <p className="break-all text-xs text-tertiary-alt">
                {endpoint.base_url || "—"} · {endpoint.api_key_masked}
                {endpoint.default_model ? ` · ${endpoint.default_model}` : ""}
              </p>
              <div className="flex flex-wrap gap-2">
                {endpoint.is_default ? null : (
                  <BrandButton
                    type="button"
                    variant="secondary"
                    testId="endpoint-make-default"
                    onClick={() =>
                      update.mutate(
                        { id: endpoint.id, patch: { is_default: true } },
                        { onError: fail },
                      )
                    }
                  >
                    {t(I18nKey.MEP$MAKE_DEFAULT)}
                  </BrandButton>
                )}
                <BrandButton
                  type="button"
                  variant="secondary"
                  testId="endpoint-toggle"
                  onClick={() =>
                    update.mutate(
                      {
                        id: endpoint.id,
                        patch: { enabled: !endpoint.enabled },
                      },
                      { onError: fail },
                    )
                  }
                >
                  {endpoint.enabled
                    ? t(I18nKey.MEP$DISABLE)
                    : t(I18nKey.MEP$ENABLE)}
                </BrandButton>
                <BrandButton
                  type="button"
                  variant="secondary"
                  testId="endpoint-edit"
                  onClick={() => setEditing(endpoint)}
                >
                  {t(I18nKey.MEP$EDIT)}
                </BrandButton>
                <BrandButton
                  type="button"
                  variant="danger"
                  testId="endpoint-delete"
                  onClick={() => setDeleting(endpoint)}
                >
                  {t(I18nKey.MEP$DELETE)}
                </BrandButton>
              </div>
            </li>
          ))}
        </ul>
      )}

      {editing ? (
        <ModelEndpointEditor
          endpoint={editing === "new" ? undefined : editing}
          onClose={() => setEditing(null)}
        />
      ) : null}
      {deleting ? (
        <ConfirmationModal
          text={t(I18nKey.MEP$CONFIRM_DELETE, { name: deleting.name })}
          isConfirming={remove.isPending}
          onCancel={() => setDeleting(null)}
          onConfirm={() =>
            remove.mutate(deleting.id, {
              onSuccess: () => setDeleting(null),
              onError: (error) => {
                setDeleting(null);
                fail(error);
              },
            })
          }
        />
      ) : null}
    </div>
  );
}
