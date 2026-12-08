import styles from "./skill-library.module.css";
import formStyles from "#/components/features/skills/resource-form.module.css";
import React from "react";
import { HttpError } from "@nexus/client";
import { Code, Eye, FileText, Paperclip, X } from "lucide-react";
import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";
import {
  SkillBackButton,
  SkillPageHeading,
  SkillMarkdown,
} from "./skill-document";
import { BrandButton } from "#/components/features/settings/brand-button";
import { SettingsInput } from "#/components/features/settings/settings-input";
import { SettingsDropdownInput } from "#/components/features/settings/settings-dropdown-input";
import { ResourceFilePicker } from "#/components/features/skills/resource-file-picker";
import { displayErrorToast } from "#/utils/custom-toast-handlers";
import { cn } from "#/utils/utils";
import { resourceField } from "#/components/features/skills/resource-controls";
import type {
  Skill,
  SkillScope,
  SkillVersionContent,
} from "#/api/skill-registry/skill-registry.api";
import { useSkillRegistryMutations } from "#/hooks/query/use-skill-registry";
import {
  EMPTY_SKILL_FORM,
  buildDraftPatch,
  buildSkillCreate,
  looksExecutable,
  validateSkillForm,
  type PickedFile,
  type SkillFormError,
  type SkillFormValues,
} from "#/utils/skill-registry-form";

interface SkillEditorProps {
  /** The skill whose draft is edited, with that draft; omitted to add a skill. */
  editing?: { skill: Skill; draft: SkillVersionContent };
  canWriteGlobal: boolean;
  onClose: () => void;
}

const ERROR_TEXT: Record<SkillFormError, I18nKey> = {
  name: I18nKey.SKILLREG$ERROR_NAME,
  content: I18nKey.SKILLREG$ERROR_CONTENT,
  file: I18nKey.SKILLREG$ERROR_FILE_PATH,
};

function apiMessage(error: unknown): string | undefined {
  return error instanceof HttpError ? error.detail : undefined;
}

/** Creates a skill, or edits the open draft of one; a published version is never edited. */
export function SkillEditor({
  editing,
  canWriteGlobal,
  onClose,
}: SkillEditorProps) {
  const { t } = useTranslation("nexus");
  const { create, publish, editDraft } = useSkillRegistryMutations();
  const [values, setValues] = React.useState<SkillFormValues>(
    editing
      ? {
          ...EMPTY_SKILL_FORM,
          name: editing.skill.name,
          description: editing.draft.description ?? "",
          content: editing.draft.content,
          category: editing.draft.category ?? "",
          triggers: (editing.draft.triggers ?? []).join(", "),
        }
      : EMPTY_SKILL_FORM,
  );
  // A new skill is published when it is saved; an existing draft is only saved, so it can be reviewed first.
  const [publishNow, setPublishNow] = React.useState(!editing);
  const [invalid, setInvalid] = React.useState<SkillFormError | null>(null);
  const [readingFiles, setReadingFiles] = React.useState(false);
  const [fileReadError, setFileReadError] = React.useState(false);
  const busy = create.isPending || publish.isPending || editDraft.isPending;
  const globalWriteBlocked =
    !editing && values.scope === "global" && !canWriteGlobal;
  const showFiles = !editing || values.replaceFiles;

  const set = <K extends keyof SkillFormValues>(
    key: K,
    value: SkillFormValues[K],
  ) => setValues((current) => ({ ...current, [key]: value }));

  const fail = (error: unknown) =>
    displayErrorToast(apiMessage(error) ?? t(I18nKey.SKILLREG$SAVE_FAILED));

  const pick = async (list: FileList | null) => {
    if (!list?.length) return;
    setReadingFiles(true);
    setFileReadError(false);
    try {
      const picked = await Promise.all(
        Array.from(list, async (file) => {
          const bytes = new Uint8Array(await file.arrayBuffer());
          const path = file.webkitRelativePath || file.name;
          return { path, bytes, executable: looksExecutable(path, bytes) };
        }),
      );
      setValues((current) => ({
        ...current,
        files: [...current.files, ...picked],
      }));
    } catch {
      setFileReadError(true);
    } finally {
      setReadingFiles(false);
    }
  };

  const changeFile = (index: number, change: Partial<PickedFile>) =>
    setValues((current) => ({
      ...current,
      files: current.files.map((file, at) =>
        at === index ? { ...file, ...change } : file,
      ),
    }));

  const finish = (skillId: number, thenPublish: boolean) => {
    if (!thenPublish) {
      onClose();
      return;
    }
    publish.mutate(skillId, { onSuccess: onClose, onError: fail });
  };

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    if (busy || readingFiles || globalWriteBlocked) return;

    const problem = validateSkillForm(values, { needsName: !editing });
    setInvalid(problem);
    if (problem) return;

    if (!editing) {
      create.mutate(buildSkillCreate(values), {
        onSuccess: (skill) => finish(skill.id, publishNow),
        onError: fail,
      });
      return;
    }
    editDraft.mutate(
      { id: editing.skill.id, patch: buildDraftPatch(editing.draft, values) },
      { onSuccess: () => finish(editing.skill.id, publishNow), onError: fail },
    );
  };

  const scopes: { key: SkillScope; label: string }[] = [
    { key: "user", label: t(I18nKey.MCP$SCOPE_USER) },
    { key: "global", label: t(I18nKey.MCP$SCOPE_GLOBAL) },
  ];

  return (
    <section
      data-testid="skill-editor"
      className={formStyles.editor}
      aria-labelledby="skill-editor-heading"
    >
      <header className="mb-4 flex flex-wrap items-center gap-x-3 gap-y-1 [&>button]:mb-0">
        <SkillBackButton
          onClick={onClose}
          testId="skill-editor-close"
          disabled={busy}
        />
        <SkillPageHeading
          id="skill-editor-heading"
          className="min-w-0 wrap-anywhere text-2xl font-semibold tracking-tight"
        >
          {editing
            ? `${t(I18nKey.SKILLREG$EDIT_DRAFT)} · ${editing.skill.name}`
            : t(I18nKey.SKILLREG$ADD)}
        </SkillPageHeading>
      </header>
      <form onSubmit={submit} className="flex min-w-0 flex-col gap-4">
        <div className={cn(formStyles.panel, formStyles.fields, "grid gap-3")}>
          {!editing && (
            <div className="grid min-w-0 gap-4 sm:grid-cols-2">
              <SettingsInput
                testId="skill-name"
                label={t(I18nKey.SKILLREG$FIELD_NAME)}
                type="text"
                className="w-full"
                value={values.name}
                onChange={(value) => set("name", value)}
                error={invalid === "name" ? t(ERROR_TEXT.name) : undefined}
              />
              <SettingsDropdownInput
                testId="skill-scope"
                isClearable={false}
                name="scope"
                label={t(I18nKey.MCP$SCOPE_LABEL)}
                items={scopes}
                selectedKey={values.scope}
                onSelectionChange={(key) =>
                  key && set("scope", key as SkillScope)
                }
              />
            </div>
          )}
          {globalWriteBlocked ? (
            <p role="status" className="text-xs text-feedback-error">
              {t(I18nKey.COMMON$GLOBAL_SCOPE_ADMIN_ONLY)}
            </p>
          ) : null}
          <SettingsInput
            testId="skill-description"
            label={t(I18nKey.SKILLREG$FIELD_DESCRIPTION)}
            type="text"
            className="w-full"
            showOptionalTag
            value={values.description}
            onChange={(value) => set("description", value)}
          />
          <div className="grid min-w-0 gap-4 sm:grid-cols-2">
            <SettingsInput
              testId="skill-category"
              label={t(I18nKey.RESOURCE$CATEGORY)}
              type="text"
              value={values.category ?? ""}
              onChange={(v) => set("category", v)}
            />
            <SettingsInput
              testId="skill-triggers"
              label={t(I18nKey.RESOURCE$TRIGGERS_COMMA_SEPARATED)}
              type="text"
              value={values.triggers ?? ""}
              onChange={(v) => set("triggers", v)}
            />
          </div>
        </div>
        <div className={styles.documentEditor}>
          <label className={styles.editorPane}>
            <span className={styles.editorBar}>
              <Code size={15} aria-hidden />
              {t(I18nKey.SKILLREG$FIELD_CONTENT)}
            </span>
            <textarea
              data-testid="skill-content"
              rows={8}
              value={values.content}
              onChange={(event) => set("content", event.target.value)}
              aria-invalid={invalid === "content"}
              aria-describedby={
                invalid === "content" ? "skill-content-error" : undefined
              }
              className={styles.sourceEditor}
            />
            {invalid === "content" ? (
              <span
                id="skill-content-error"
                role="alert"
                className="px-4 pb-3 text-xs text-feedback-error"
              >
                {t(ERROR_TEXT.content)}
              </span>
            ) : null}
          </label>
          <section
            aria-label={t(I18nKey.SKILLREG$PREVIEW)}
            className={styles.editorPane}
          >
            <h2 className={styles.editorBar}>
              <Eye size={15} aria-hidden />
              {t(I18nKey.SKILLREG$PREVIEW)}
            </h2>
            <div className={styles.editorPreview}>
              {values.content.trim() ? (
                <SkillMarkdown
                  version={editing?.draft}
                  uploads={showFiles ? values.files : undefined}
                  content={values.content}
                  testId="skill-editor-preview"
                />
              ) : (
                <p className={styles.previewEmpty}>
                  <FileText size={21} aria-hidden />
                  {t(I18nKey.SKILLREG$EMPTY_PREVIEW)}
                </p>
              )}
            </div>
          </section>
        </div>
        <section
          aria-labelledby="skill-files-heading"
          className={cn(
            formStyles.panel,
            formStyles.fields,
            formStyles.inset,
            "grid gap-3",
          )}
        >
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0 flex-1">
              <h2
                id="skill-files-heading"
                className="flex items-center gap-2 text-sm font-semibold"
              >
                <Paperclip size={15} aria-hidden />
                {t(I18nKey.SKILLREG$FIELD_FILES)}
              </h2>
              <p className="mt-1.5 text-xs leading-5 text-muted">
                {t(I18nKey.SKILLREG$FILES_HINT)}
              </p>
            </div>
            {showFiles && (
              <ResourceFilePicker
                data-testid="skill-file-input"
                label={t(I18nKey.RESOURCE$CHOOSE_FILES)}
                multiple
                clearAfterPick
                disabled={busy || readingFiles}
                onPick={(files) => void pick(files)}
              />
            )}
          </div>
          {editing ? (
            <>
              {editing.draft.files.length > 0 ? (
                <ul
                  data-testid="skill-current-files"
                  className={styles.fileList}
                >
                  {editing.draft.files.map((file) => (
                    <li key={file.path} className={styles.fileRow}>
                      <FileText size={14} aria-hidden />
                      <code className="min-w-0 flex-1 wrap-anywhere">
                        {file.path}
                      </code>
                      <span className="text-muted">
                        {file.mode.toString(8)}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : null}
              <label className="flex items-center gap-2 text-sm">
                <input
                  data-testid="skill-replace-files"
                  type="checkbox"
                  checked={values.replaceFiles}
                  onChange={(event) =>
                    set("replaceFiles", event.target.checked)
                  }
                />
                {values.replaceFiles
                  ? t(I18nKey.SKILLREG$FILES_REPLACE)
                  : t(I18nKey.SKILLREG$FILES_KEEP)}
              </label>
            </>
          ) : null}
          {showFiles ? (
            <>
              {values.files.length > 0 && (
                <ul className={styles.fileList}>
                  {values.files.map((file, index) => (
                    <li
                      key={index}
                      data-testid="skill-file-row"
                      className={styles.fileRow}
                    >
                      <FileText size={14} aria-hidden />
                      <input
                        data-testid={`skill-file-path-${index}`}
                        aria-label={t(I18nKey.SKILLREG$FIELD_FILES)}
                        value={file.path}
                        onChange={(event) =>
                          changeFile(index, { path: event.target.value })
                        }
                        className={cn(resourceField, "w-auto flex-1 font-mono")}
                      />
                      <label className="flex items-center gap-1 text-xs">
                        <input
                          data-testid={`skill-file-executable-${index}`}
                          type="checkbox"
                          checked={file.executable}
                          onChange={(event) =>
                            changeFile(index, {
                              executable: event.target.checked,
                            })
                          }
                        />
                        {t(I18nKey.SKILLREG$FILE_EXECUTABLE)}
                      </label>
                      <BrandButton
                        type="button"
                        variant="secondary"
                        testId={`skill-file-remove-${index}`}
                        ariaLabel={t(I18nKey.SKILLREG$FILE_REMOVE)}
                        className="size-8 min-h-8 px-0"
                        onClick={() =>
                          setValues((current) => ({
                            ...current,
                            files: current.files.filter(
                              (_, at) => at !== index,
                            ),
                          }))
                        }
                      >
                        <X size={15} aria-hidden />
                      </BrandButton>
                    </li>
                  ))}
                </ul>
              )}
              {fileReadError && (
                <p role="alert" className="text-xs text-feedback-error">
                  {t(I18nKey.RESOURCE$COULD_NOT_READ_THE_SELECTED_FILES)}
                </p>
              )}
              {invalid === "file" ? (
                <span role="alert" className="text-xs text-feedback-error">
                  {t(ERROR_TEXT.file)}
                </span>
              ) : null}
            </>
          ) : null}
        </section>
        {editing ? (
          <SettingsInput
            testId="skill-note"
            label={t(I18nKey.SKILLREG$FIELD_NOTE)}
            type="text"
            showOptionalTag
            value={values.note}
            onChange={(value) => set("note", value)}
          />
        ) : null}
        <div className={formStyles.footer}>
          <label className="flex items-center gap-2 text-sm">
            <input
              data-testid="skill-publish-now"
              type="checkbox"
              className={formStyles.check}
              checked={publishNow}
              onChange={(event) => setPublishNow(event.target.checked)}
            />
            {t(I18nKey.SKILLREG$PUBLISH_NOW)}
          </label>

          <div className="ml-auto flex flex-wrap justify-end gap-2">
            <BrandButton
              type="button"
              variant="secondary"
              testId="skill-cancel"
              isDisabled={busy}
              onClick={onClose}
            >
              {t(I18nKey.BUTTON$CANCEL)}
            </BrandButton>
            <BrandButton
              type="submit"
              variant="primary"
              testId="skill-save"
              isDisabled={busy || readingFiles || globalWriteBlocked}
            >
              {t(I18nKey.SKILLREG$SAVE)}
            </BrandButton>
          </div>
        </div>
      </form>
    </section>
  );
}
