import React from "react";
import { useQuery } from "@tanstack/react-query";
import SandboxProfileService from "#/api/sandbox-profile-service/sandbox-profile-service.api";
import { HttpError } from "@nexus/client";
import { useTranslation } from "react-i18next";
import { BrandButton } from "#/components/features/settings/brand-button";
import { QueryFeedback } from "#/components/shared/query-feedback";
import { ConfirmationModal } from "#/components/shared/modals/confirmation-modal";
import { ModalBackdrop } from "#/components/shared/modals/modal-backdrop";
import { ModalBody } from "#/components/shared/modals/modal-body";
import { ModalCloseButton } from "#/components/shared/modals/modal-close-button";
import { SandboxProfileEditor } from "#/components/features/sandbox-profiles/sandbox-profile-editor";
import {
  isFullProfile,
  useSandboxProfileMutations,
  useSandboxProfiles,
} from "#/hooks/query/use-sandbox-profiles";
import { useCurrentUser } from "#/hooks/query/use-current-user";
import { I18nKey } from "#/i18n/declaration";
import type {
  BuildStatus,
  SandboxProfile,
  SandboxProfileSummary,
} from "#/api/sandbox-profile-service/sandbox-profile-service.api";
import { displayErrorToast } from "#/utils/custom-toast-handlers";
import {
  extensionModuleCardSurfaceClassName,
  extensionModuleEmptyStateClassName,
} from "#/utils/extension-module-card-classes";
import { modalTitleLgClassName } from "#/utils/modal-classes";
import { cn } from "#/utils/utils";

const STATUS_TEXT: Record<BuildStatus, I18nKey> = {
  none: I18nKey.SBOX$STATUS_NONE,
  building: I18nKey.SBOX$STATUS_BUILDING,
  ready: I18nKey.SBOX$STATUS_READY,
  failed: I18nKey.SBOX$STATUS_FAILED,
};

function BuildLog({
  profile,
  onClose,
}: {
  profile: SandboxProfile;
  onClose: () => void;
}) {
  const { t } = useTranslation("nexus");
  return (
    <ModalBackdrop onClose={onClose} aria-label={t(I18nKey.SBOX$LOG)}>
      <ModalBody
        testID="sandbox-log"
        width="xl"
        className="relative dialog-viewport-height dialog-viewport-width items-stretch gap-0 overflow-y-auto border border-border custom-scrollbar"
      >
        <ModalCloseButton onClose={onClose} testId="sandbox-log-close" />
        <h2 className={cn("mb-4 pr-6 wrap-anywhere", modalTitleLgClassName)}>
          {t(I18nKey.SBOX$LOG)} · {profile.name}
        </h2>
        <pre className="whitespace-pre-wrap wrap-anywhere font-mono text-xs">
          {profile.build_log ?? t(I18nKey.SBOX$LOG_EMPTY)}
        </pre>
      </ModalBody>
    </ModalBackdrop>
  );
}

/**
 * The sandbox images an administrator defines, builds and makes the default for new conversations.
 * Not shown on the Sandboxes page for now; the page's tabs are the limits, the running sandboxes and the log.
 */
export function SandboxProfilesPanel() {
  const { t } = useTranslation("nexus");
  const { data: user } = useCurrentUser();
  const defaults = useQuery({
    queryKey: ["sandbox-profile-build-defaults"],
    queryFn: () => SandboxProfileService.buildDefaults(),
    enabled: user?.is_superuser === true,
  });
  const { data: listed, isError, refetch } = useSandboxProfiles();
  const { update, remove, build } = useSandboxProfileMutations();
  const [editing, setEditing] = React.useState<SandboxProfile | "new" | null>(
    null,
  );
  const [reading, setReading] = React.useState<number | null>(null);
  const [deleting, setDeleting] = React.useState<SandboxProfile | null>(null);

  const fail = (error: unknown) =>
    displayErrorToast(
      (error instanceof HttpError ? error.detail : undefined) ??
        t(I18nKey.ERROR$GENERIC),
    );

  if (user && user.is_superuser !== true) {
    return (
      <p data-testid="sandbox-admin-only" className="text-sm text-contrast">
        {t(I18nKey.SBOX$ADMIN_ONLY)}
      </p>
    );
  }
  if (!listed) {
    return (
      <div data-testid="sandbox-page">
        <QueryFeedback onRetry={isError ? () => void refetch() : undefined} />
      </div>
    );
  }

  const profiles = (
    listed as (SandboxProfile | SandboxProfileSummary)[]
  ).filter(isFullProfile);
  const log = profiles.find((profile) => profile.id === reading) ?? null;

  return (
    <div data-testid="sandbox-page" className="flex flex-col gap-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <p className="max-w-2xl flex-1 basis-64 text-sm text-tertiary-light">
          {t(I18nKey.SBOX$DESCRIPTION)}
        </p>
        <BrandButton
          type="button"
          variant="secondary"
          testId="sandbox-add"
          isDisabled={!defaults.data}
          className="flex-shrink-0 whitespace-nowrap"
          onClick={() => setEditing("new")}
        >
          {t(I18nKey.SBOX$ADD)}
        </BrandButton>
      </div>

      {defaults.isError && !defaults.data ? (
        <QueryFeedback onRetry={() => void defaults.refetch()} />
      ) : null}

      {profiles.length === 0 ? (
        <div
          data-testid="sandbox-empty"
          className={extensionModuleEmptyStateClassName}
        >
          <p className="text-sm text-contrast">{t(I18nKey.SBOX$EMPTY)}</p>
        </div>
      ) : (
        <ul className="flex flex-col gap-3">
          {profiles.map((profile) => (
            <li
              key={profile.id}
              data-testid="sandbox-item"
              data-profile-id={profile.id}
              data-status={profile.build_status}
              className={cn(
                "flex flex-col gap-3 p-4",
                extensionModuleCardSurfaceClassName,
              )}
            >
              <header className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="min-w-0 text-sm font-semibold wrap-anywhere">
                  {profile.name}
                  {profile.is_default ? (
                    <span
                      data-testid="sandbox-default-badge"
                      className="ml-2 rounded-full bg-surface-raised px-2 py-0.5 text-2xs text-tertiary-light"
                    >
                      {t(I18nKey.SBOX$DEFAULT)}
                    </span>
                  ) : null}
                </h3>
                <span
                  data-testid="sandbox-status"
                  className={cn(
                    "text-xs",
                    profile.build_status === "failed"
                      ? "text-feedback-error"
                      : "text-tertiary-light",
                  )}
                >
                  {t(STATUS_TEXT[profile.build_status])}
                </span>
              </header>
              {profile.description ? (
                <p className="text-xs wrap-anywhere text-tertiary-light">
                  {profile.description}
                </p>
              ) : null}
              <p className="text-xs text-tertiary-alt">
                {t(I18nKey.SBOX$LIMITS, {
                  cpu: profile.cpu_millicores,
                  memory: profile.memory_mib,
                  pids: profile.pids_limit,
                })}
              </p>
              <div className="flex flex-wrap gap-2">
                <BrandButton
                  type="button"
                  variant="primary"
                  testId="sandbox-build"
                  isDisabled={profile.build_status === "building"}
                  onClick={() => build.mutate(profile.id, { onError: fail })}
                >
                  {t(I18nKey.SBOX$BUILD)}
                </BrandButton>
                {profile.build_status === "ready" && !profile.is_default ? (
                  <BrandButton
                    type="button"
                    variant="secondary"
                    testId="sandbox-make-default"
                    onClick={() =>
                      update.mutate(
                        { id: profile.id, patch: { is_default: true } },
                        { onError: fail },
                      )
                    }
                  >
                    {t(I18nKey.SBOX$MAKE_DEFAULT)}
                  </BrandButton>
                ) : null}
                {profile.is_default ? (
                  <BrandButton
                    type="button"
                    variant="secondary"
                    testId="sandbox-unset-default"
                    onClick={() =>
                      update.mutate(
                        { id: profile.id, patch: { is_default: false } },
                        { onError: fail },
                      )
                    }
                  >
                    {t(I18nKey.SBOX$UNSET_DEFAULT)}
                  </BrandButton>
                ) : null}
                <BrandButton
                  type="button"
                  variant="secondary"
                  testId="sandbox-log-open"
                  onClick={() => setReading(profile.id)}
                >
                  {t(I18nKey.SBOX$LOG)}
                </BrandButton>
                <BrandButton
                  type="button"
                  variant="secondary"
                  testId="sandbox-edit"
                  onClick={() => setEditing(profile)}
                >
                  {t(I18nKey.SBOX$EDIT)}
                </BrandButton>
                <BrandButton
                  type="button"
                  variant="danger"
                  testId="sandbox-delete"
                  onClick={() => setDeleting(profile)}
                >
                  {t(I18nKey.SBOX$DELETE)}
                </BrandButton>
              </div>
            </li>
          ))}
        </ul>
      )}

      {editing ? (
        <SandboxProfileEditor
          defaultDockerfile={defaults.data?.dockerfile ?? ""}
          profile={editing === "new" ? undefined : editing}
          onClose={() => setEditing(null)}
        />
      ) : null}
      {log ? <BuildLog profile={log} onClose={() => setReading(null)} /> : null}
      {deleting ? (
        <ConfirmationModal
          text={t(I18nKey.SBOX$CONFIRM_DELETE, { name: deleting.name })}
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
