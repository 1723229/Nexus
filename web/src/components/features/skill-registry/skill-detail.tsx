import styles from "./skill-library.module.css";
import formStyles from "#/components/features/skills/resource-form.module.css";
import React from "react";
import { TrySkillButton } from "./try-skill-button";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { HttpError } from "@nexus/client";
import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";
import {
  ChevronDown,
  CopyPlus,
  Download,
  GitBranch,
  Info,
  X,
} from "lucide-react";
import {
  SkillBackButton,
  SkillPageHeading,
  SkillFileLink,
  SkillIcon,
  SkillMarkdown,
} from "./skill-document";
import { ConfirmationModal } from "#/components/shared/modals/confirmation-modal";
import { BrandButton } from "#/components/features/settings/brand-button";
import { SettingsInput } from "#/components/features/settings/settings-input";
import { displayErrorToast } from "#/utils/custom-toast-handlers";

import SkillService, {
  type Skill,
  type SkillBinding,
  type SkillVersion,
  type SkillVersionStatus,
} from "#/api/skill-registry/skill-registry.api";
import {
  useSkillRegistryMutations,
  useSkillVersion,
  useSkillVersions,
} from "#/hooks/query/use-skill-registry";

interface SkillDetailProps {
  skill: Skill;
  author: string;
  onInherit: (binding: SkillBinding) => void;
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
  author,
  onInherit,
  onEditDraft,
  onClose,
}: SkillDetailProps) {
  const { t } = useTranslation("nexus");
  const versionsRequest = useSkillVersions(skill.id);
  const versions = versionsRequest.data;
  const draft = versions?.find((version) => version.status === "draft");
  const { startDraft, publish, rollback, remove } = useSkillRegistryMutations();
  const [viewing, setViewing] = React.useState<number | null>(null);
  const [confirmDelete, setConfirmDelete] = React.useState(false);
  const previewRef = React.useRef<HTMLElement>(null);
  const versionNumber =
    viewing ?? skill.published?.version ?? draft?.version ?? null;
  const shown = useSkillVersion(skill.id, versionNumber);
  const current =
    shown.data ??
    versions?.find((version) => version.version === versionNumber) ??
    skill.published;
  const selectedVersion = current?.status === "draft" ? null : current;
  const personal = skill.bindings.find((binding) => binding.scope === "user");
  const global = skill.bindings.find((binding) => binding.scope === "global");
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
  const queryClient = useQueryClient();
  const [copyName, setCopyName] = React.useState(skill.name);
  const fork = useMutation({
    mutationFn: () =>
      SkillService.fork(skill.id, selectedVersion!.version, copyName),
    onError: fail,
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["skill-registry"] });
      onClose();
    },
  });

  return (
    <>
      <article
        data-testid="skill-detail"
        aria-labelledby="skill-title"
        className={`${styles.article} min-w-0 rounded-xl p-4 sm:p-6`}
      >
        <div className="mb-7 flex items-center justify-between [&>button]:mb-0">
          <SkillBackButton
            onClick={onClose}
            testId="skill-detail-back"
            disabled={busy}
          />
          <button
            type="button"
            disabled={busy}
            data-testid="skill-detail-close"
            aria-label={t(I18nKey.BUTTON$CLOSE)}
            onClick={onClose}
            className="grid size-9 place-items-center rounded-full hover:bg-interactive-hover"
          >
            <X size={18} aria-hidden />
          </button>
        </div>
        <header className={`${styles.hero} flex items-center gap-4.5`}>
          <SkillIcon name={skill.name} large />
          <div className="grid min-w-0 gap-6.5">
            <div className="flex flex-wrap items-center gap-3">
              <SkillPageHeading
                id="skill-title"
                className="wrap-anywhere leading-tight font-semibold"
              >
                {skill.name}
              </SkillPageHeading>
              {selectedVersion && (
                <TrySkillButton
                  skill={skill}
                  version={selectedVersion}
                  label={I18nKey.SKILLREG$USE}
                  testId="skill-try-once"
                  onStart={onClose}
                />
              )}
            </div>
            <p className="text-base font-semibold text-text-tertiary">
              {t(I18nKey.SKILLREG$CREATED_BY, { author })}
              {" · "}
              {t(
                global
                  ? I18nKey.MCP$SCOPE_BADGE_GLOBAL
                  : I18nKey.MCP$SCOPE_BADGE_USER,
              )}
            </p>
          </div>
        </header>
        {current?.description && (
          <p className="my-7 wrap-anywhere text-base leading-relaxed font-semibold text-text-secondary">
            {current.description}
          </p>
        )}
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

        <section
          ref={previewRef}
          tabIndex={-1}
          className={`${styles.readingPane} my-5 min-w-0 rounded-xl p-4 outline-none sm:p-6.5`}
          aria-label={t(I18nKey.SKILLREG$PREVIEW)}
        >
          <div className="mb-8 flex min-h-13 items-center gap-3 rounded-lg bg-markdown-alert-note/10 px-4 py-2 text-sm font-medium text-markdown-alert-note">
            <Info size={16} aria-hidden />
            {t(I18nKey.SKILLREG$CONTENT_NOTICE)}
          </div>
          {shown.isLoading || (versionsRequest.isLoading && !current) ? (
            <p role="status">{t(I18nKey.HOME$LOADING)}</p>
          ) : null}
          {(shown.isError || versionsRequest.isError) && (
            <p role="alert">
              {t(I18nKey.ERROR$GENERIC)}{" "}
              <button
                type="button"
                className="underline"
                onClick={() => {
                  void versionsRequest.refetch();
                  if (versionNumber !== null) void shown.refetch();
                }}
              >
                {t(I18nKey.LAUNCH$TRY_AGAIN)}
              </button>
            </p>
          )}
          {shown.data && (
            <SkillMarkdown
              version={shown.data}
              content={shown.data.content}
              testId="skill-version-content"
            />
          )}
        </section>
        <section
          className={formStyles.panel}
          aria-labelledby="skill-versions-heading"
        >
          <h2
            id="skill-versions-heading"
            className="mb-3 flex items-center gap-2 text-sm font-semibold"
          >
            <GitBranch size={15} aria-hidden />
            {t(I18nKey.SKILLREG$VERSIONS)}
          </h2>
          <ul className={styles.fileList}>
            {(versions ?? []).map((version) => (
              <li
                key={version.id}
                data-testid={`skill-version-${version.version}`}
                className={`${styles.fileRow} flex-wrap justify-between`}
              >
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <strong>
                      {t(I18nKey.SKILLREG$VERSION, {
                        version: version.version,
                      })}
                    </strong>
                    <span
                      data-testid={`skill-version-status-${version.version}`}
                      className={
                        version.status === "published"
                          ? "rounded-full bg-feedback-success/10 px-2 py-0.5 text-xs text-feedback-success"
                          : "rounded-full bg-surface-raised px-2 py-0.5 text-xs text-muted"
                      }
                    >
                      {t(STATUS_TEXT[version.status])}
                    </span>
                  </div>
                  {version.note && (
                    <p className="mt-1 wrap-anywhere text-xs text-muted">
                      {version.note}
                    </p>
                  )}
                </div>
                <span className="flex flex-wrap gap-2">
                  <BrandButton
                    type="button"
                    variant={
                      version.version === versionNumber
                        ? "tertiary"
                        : "secondary"
                    }
                    testId={`skill-view-${version.version}`}
                    onClick={() => {
                      setViewing(version.version);
                      previewRef.current?.focus();
                    }}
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
        </section>

        {shown.data && (
          <section className={`${formStyles.panel} mt-3 grid gap-3`}>
            <div className="flex flex-wrap gap-2 text-xs text-muted">
              <span>{shown.data.source}</span>
              {shown.data.category && <span>{shown.data.category}</span>}
              {shown.data.triggers?.map((trigger) => (
                <span
                  key={trigger}
                  className="rounded bg-surface-raised px-1.5"
                >
                  {trigger}
                </span>
              ))}
              {shown.data.parent_version_id && (
                <span>
                  {t(I18nKey.RESOURCE$PARENT_VERSION, {
                    id: shown.data.parent_version_id,
                  })}
                </span>
              )}
            </div>
            {shown.data.files.length > 0 && (
              <ul className={styles.fileList}>
                {shown.data.files.map((file) => (
                  <li key={file.path} className={styles.fileRow}>
                    <div className="min-w-0 flex-1 [&_a]:flex [&_a]:items-center [&_a]:gap-2 [&_a:hover]:underline">
                      <SkillFileLink file={file} version={shown.data}>
                        <Download
                          size={14}
                          aria-hidden
                          className="shrink-0 text-muted"
                        />
                        <code className="min-w-0 wrap-anywhere">
                          {file.path}
                        </code>
                      </SkillFileLink>
                    </div>
                    <span className="shrink-0 text-xs text-muted">
                      {file.size} B
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        )}
        {selectedVersion && (
          <details className={`${formStyles.disclosure} my-4`}>
            <summary>
              <CopyPlus size={15} aria-hidden />
              {t(I18nKey.RESOURCE$CREATE_PERSONAL_COPY)}
              <ChevronDown size={15} aria-hidden />
            </summary>
            <div className="flex flex-wrap items-end gap-3 p-3">
              <SettingsInput
                type="text"
                label={t(I18nKey.RESOURCE$COPY_NAME)}
                className="max-w-xs"
                value={copyName}
                onChange={setCopyName}
              />
              <BrandButton
                type="button"
                testId="skill-fork"
                variant="secondary"
                isDisabled={!/^[\w-]{1,100}$/.test(copyName) || fork.isPending}
                onClick={() => fork.mutate()}
              >
                {t(I18nKey.RESOURCE$SAVE_COPY_AS_DRAFT)}
              </BrandButton>
            </div>
          </details>
        )}
        {personal && global && (
          <button
            className="my-2 text-sm underline"
            type="button"
            data-testid={`skill-inherit-${skill.id}`}
            onClick={() => onInherit(personal)}
          >
            {t(I18nKey.RESOURCE$RESTORE_GLOBAL_DEFAULT)}
          </button>
        )}
        {canChange && versions ? (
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
                    onClick={() => publish.mutate(skill.id, { onError: fail })}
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
      </article>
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
