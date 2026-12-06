import styles from "./skill-library.module.css";
import React from "react";
import { HttpError } from "@nexus/client";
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
import { displayErrorToast } from "#/utils/custom-toast-handlers";
import { cn } from "#/utils/utils";
import { formControlMultilineFieldClassName } from "#/utils/form-control-classes";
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
    if (!list) return;
    const picked: PickedFile[] = [];
    for (const file of Array.from(list)) {
      const bytes = new Uint8Array(await file.arrayBuffer());
      const path = file.webkitRelativePath || file.name;
      picked.push({ path, bytes, executable: looksExecutable(path, bytes) });
    }
    setValues((current) => ({
      ...current,
      files: [...current.files, ...picked],
    }));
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
    if (busy || globalWriteBlocked) return;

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
      className={`${styles.article} min-w-0 rounded-xl p-4 sm:p-6`}
      aria-labelledby="skill-editor-heading"
    >
      <SkillBackButton
        onClick={onClose}
        testId="skill-editor-close"
        disabled={busy}
        label={editing?.skill.name}
      />
      <SkillPageHeading
        id="skill-editor-heading"
        className="mb-6 wrap-anywhere font-semibold leading-tight"
      >
        {editing
          ? `${t(I18nKey.SKILLREG$EDIT_DRAFT)} · ${editing.skill.name}`
          : t(I18nKey.SKILLREG$ADD)}
      </SkillPageHeading>
      <form onSubmit={submit} className="flex min-w-0 flex-col gap-5">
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
        <div className="grid gap-2 sm:grid-cols-2">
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
        <div className="grid min-w-0 gap-4 xl:grid-cols-2">
          <label className="flex w-full min-w-0 flex-col gap-2.5">
            <span className="text-sm">{t(I18nKey.SKILLREG$FIELD_CONTENT)}</span>
            <textarea
              data-testid="skill-content"
              rows={13}
              value={values.content}
              onChange={(event) => set("content", event.target.value)}
              className={cn(
                formControlMultilineFieldClassName,
                "resize-y font-mono",
              )}
            />
            {invalid === "content" ? (
              <span className="text-xs text-feedback-error">
                {t(ERROR_TEXT.content)}
              </span>
            ) : null}
          </label>
          <section
            aria-label={t(I18nKey.SKILLREG$PREVIEW)}
            className="flex min-w-0 flex-col gap-2.5"
          >
            <h2 className="text-sm">{t(I18nKey.SKILLREG$PREVIEW)}</h2>
            <div
              className={`${styles.readingPane} max-h-168 min-h-36 min-w-0 flex-1 overflow-auto rounded-lg border border-border p-4`}
            >
              <SkillMarkdown
                version={editing?.draft}
                uploads={showFiles ? values.files : undefined}
                content={values.content}
                testId="skill-editor-preview"
              />
            </div>
          </section>
        </div>
        {editing ? (
          <SettingsInput
            testId="skill-note"
            label={t(I18nKey.SKILLREG$FIELD_NOTE)}
            type="text"
            className="w-full"
            showOptionalTag
            value={values.note}
            onChange={(value) => set("note", value)}
          />
        ) : null}

        <fieldset className="flex min-w-0 flex-col gap-2">
          <legend className="text-sm">{t(I18nKey.SKILLREG$FIELD_FILES)}</legend>
          <p className="text-xs text-tertiary-light">
            {t(I18nKey.SKILLREG$FILES_HINT)}
          </p>
          {editing ? (
            <>
              {editing.draft.files.length > 0 ? (
                <ul
                  data-testid="skill-current-files"
                  className="text-xs text-tertiary-alt"
                >
                  {editing.draft.files.map((file) => (
                    <li key={file.path}>
                      {file.path} · {file.mode.toString(8)}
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
              <input
                data-testid="skill-file-input"
                type="file"
                multiple
                onChange={(event) => {
                  void pick(event.target.files);
                  // So choosing the same file again fires a change.
                  // eslint-disable-next-line no-param-reassign
                  event.target.value = "";
                }}
              />
              {values.files.map((file, index) => (
                <div
                  key={`${file.path}-${index}`}
                  data-testid="skill-file-row"
                  className="flex items-center gap-2"
                >
                  <input
                    data-testid={`skill-file-path-${index}`}
                    aria-label={t(I18nKey.SKILLREG$FIELD_FILES)}
                    value={file.path}
                    onChange={(event) =>
                      changeFile(index, { path: event.target.value })
                    }
                    className="min-w-0 flex-1 rounded-lg border border-control bg-base-secondary px-2 py-1 text-sm"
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
                  <button
                    type="button"
                    data-testid={`skill-file-remove-${index}`}
                    className="text-xs text-tertiary-alt underline"
                    onClick={() =>
                      setValues((current) => ({
                        ...current,
                        files: current.files.filter((_, at) => at !== index),
                      }))
                    }
                  >
                    {t(I18nKey.SKILLREG$FILE_REMOVE)}
                  </button>
                </div>
              ))}
              {invalid === "file" ? (
                <span className="text-xs text-feedback-error">
                  {t(ERROR_TEXT.file)}
                </span>
              ) : null}
            </>
          ) : null}
        </fieldset>

        <label className="flex items-center gap-2 text-sm">
          <input
            data-testid="skill-publish-now"
            type="checkbox"
            checked={publishNow}
            onChange={(event) => setPublishNow(event.target.checked)}
          />
          {t(I18nKey.SKILLREG$PUBLISH_NOW)}
        </label>

        <div className="flex justify-end gap-3">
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
            isDisabled={busy || globalWriteBlocked}
          >
            {t(I18nKey.SKILLREG$SAVE)}
          </BrandButton>
        </div>
      </form>
    </section>
  );
}
