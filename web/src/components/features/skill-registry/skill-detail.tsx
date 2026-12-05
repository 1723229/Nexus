import React from "react";
import { HttpError } from "@nexus/client";
import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";
import { ModalBackdrop } from "#/components/shared/modals/modal-backdrop";
import { ModalCloseButton } from "#/components/shared/modals/modal-close-button";
import { ConfirmationModal } from "#/components/shared/modals/confirmation-modal";
import { BrandButton } from "#/components/features/settings/brand-button";
import { displayErrorToast } from "#/utils/custom-toast-handlers";
import { cn } from "#/utils/utils";
import { modalTitleLgClassName } from "#/utils/modal-classes";
import type {
  Skill,
  SkillVersion,
  SkillVersionStatus,
} from "#/api/skill-registry/skill-registry.api";
import {
  useSkillRegistryMutations,
  useSkillVersion,
  useSkillVersions,
} from "#/hooks/query/use-skill-registry";

interface SkillDetailProps {
  skill: Skill;
  /** Whether the account may change this skill; others only read it. */
  canChange: boolean;
  /** Opens the editor on the skill's open draft. */
  onEditDraft: (draft: SkillVersion) => void;
  onClose: () => void;
}

const STATUS_TEXT: Record<SkillVersionStatus, I18nKey> = {
  draft: I18nKey.SKILLREG$STATUS_DRAFT,
  published: I18nKey.SKILLREG$STATUS_PUBLISHED,
  archived: I18nKey.SKILLREG$STATUS_ARCHIVED,
};

/** One skill's versions: read any of them, edit the draft, publish it, or make an older one current again. */
export function SkillDetail({
  skill,
  canChange,
  onEditDraft,
  onClose,
}: SkillDetailProps) {
  const { t } = useTranslation("nexus");
  const { data: versions } = useSkillVersions(skill.id);
  const { startDraft, publish, rollback, remove } = useSkillRegistryMutations();
  const [viewing, setViewing] = React.useState<number | null>(null);
  const [confirmDelete, setConfirmDelete] = React.useState(false);
  const shown = useSkillVersion(skill.id, viewing);
  const busy =
    startDraft.isPending ||
    publish.isPending ||
    rollback.isPending ||
    remove.isPending;

  const fail = (error: unknown) =>
    displayErrorToast(
      (error instanceof HttpError ? error.detail : undefined) ??
        t(I18nKey.SKILLREG$SAVE_FAILED),
    );

  const draft = versions?.find((version) => version.status === "draft");

  return (
    <>
      <ModalBackdrop
        onClose={busy ? undefined : onClose}
        closeOnEscape={!busy}
        aria-label={skill.name}
      >
        <div
          data-testid="skill-detail"
          className="relative max-h-[90vh] w-130 max-w-[90vw] overflow-y-auto rounded-xl border border-border bg-base-secondary p-6 custom-scrollbar"
        >
          <ModalCloseButton
            onClose={onClose}
            testId="skill-detail-close"
            disabled={busy}
          />
          <h2 className={cn("mb-2 pr-6", modalTitleLgClassName)}>
            {skill.name}
          </h2>
          {canChange ? null : (
            <p
              data-testid="skill-readonly-hint"
              className="mb-3 text-sm text-tertiary-light"
            >
              {t(I18nKey.SKILLREG$READONLY)}
            </p>
          )}
          {skill.published ? null : (
            <p className="mb-3 text-sm text-tertiary-light">
              {t(I18nKey.SKILLREG$NO_PUBLISHED_VERSION)}
            </p>
          )}

          <h3 className="mb-2 text-sm font-semibold">
            {t(I18nKey.SKILLREG$VERSIONS)}
          </h3>
          <ul className="flex flex-col gap-2">
            {(versions ?? []).map((version) => (
              <li
                key={version.id}
                data-testid={`skill-version-${version.version}`}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border px-3 py-2 text-sm"
              >
                <span>
                  {t(I18nKey.SKILLREG$VERSION, { version: version.version })}
                  {" · "}
                  <span data-testid={`skill-version-status-${version.version}`}>
                    {t(STATUS_TEXT[version.status])}
                  </span>
                  {version.note ? ` · ${version.note}` : ""}
                </span>
                <span className="flex gap-2">
                  <BrandButton
                    type="button"
                    variant="secondary"
                    testId={`skill-view-${version.version}`}
                    onClick={() => setViewing(version.version)}
                  >
                    {t(I18nKey.SKILLREG$VIEW)}
                  </BrandButton>
                  {canChange && version.status === "archived" ? (
                    <BrandButton
                      type="button"
                      variant="secondary"
                      testId={`skill-rollback-${version.version}`}
                      isDisabled={busy}
                      onClick={() =>
                        rollback.mutate(
                          { id: skill.id, version: version.version },
                          { onError: fail },
                        )
                      }
                    >
                      {t(I18nKey.SKILLREG$ROLLBACK)}
                    </BrandButton>
                  ) : null}
                </span>
              </li>
            ))}
          </ul>

          {shown.data ? (
            <pre
              data-testid="skill-version-content"
              className="mt-3 max-h-64 overflow-auto whitespace-pre-wrap rounded-lg border border-border p-3 text-xs"
            >
              {shown.data.content}
            </pre>
          ) : null}

          {canChange ? (
            <div className="mt-4 flex flex-wrap justify-between gap-3">
              <BrandButton
                type="button"
                variant="danger"
                testId="skill-delete"
                isDisabled={busy}
                onClick={() => setConfirmDelete(true)}
              >
                {t(I18nKey.BUTTON$DELETE)}
              </BrandButton>
              <div className="flex gap-3">
                {draft ? (
                  <>
                    <BrandButton
                      type="button"
                      variant="secondary"
                      testId="skill-edit-draft"
                      isDisabled={busy}
                      onClick={() => onEditDraft(draft)}
                    >
                      {t(I18nKey.SKILLREG$EDIT_DRAFT)}
                    </BrandButton>
                    <BrandButton
                      type="button"
                      variant="primary"
                      testId="skill-publish"
                      isDisabled={busy}
                      onClick={() =>
                        publish.mutate(skill.id, { onError: fail })
                      }
                    >
                      {t(I18nKey.SKILLREG$PUBLISH)}
                    </BrandButton>
                  </>
                ) : (
                  <BrandButton
                    type="button"
                    variant="primary"
                    testId="skill-new-draft"
                    isDisabled={busy}
                    onClick={() =>
                      startDraft.mutate(skill.id, {
                        onSuccess: onEditDraft,
                        onError: fail,
                      })
                    }
                  >
                    {t(I18nKey.SKILLREG$NEW_DRAFT)}
                  </BrandButton>
                )}
              </div>
            </div>
          ) : null}
        </div>
      </ModalBackdrop>
      {confirmDelete ? (
        <ConfirmationModal
          text={t(I18nKey.SKILLREG$CONFIRM_DELETE)}
          isConfirming={remove.isPending}
          onCancel={() => setConfirmDelete(false)}
          onConfirm={() =>
            remove.mutate(skill.id, {
              onSuccess: onClose,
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
