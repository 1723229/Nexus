import { Archive, FileText, FolderOpen, Link2 } from "lucide-react";
import { SkillBackButton, SkillPageHeading } from "./skill-document";
import styles from "./skill-library.module.css";
import formStyles from "#/components/features/skills/resource-form.module.css";
import { I18nKey } from "#/i18n/declaration";
import { useTranslation } from "react-i18next";
import React from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { HttpError } from "@nexus/client";
import SkillService, {
  type PackageSource,
  type PackagePreview,
  type SkillScope,
} from "#/api/skill-registry/skill-registry.api";
import { bytesToBase64, looksExecutable } from "#/utils/skill-registry-form";
import { SKILL_REGISTRY_QUERY_KEY } from "#/hooks/query/use-skill-registry";
import { resourceField } from "#/components/features/skills/resource-controls";
import { ResourceFilePicker } from "#/components/features/skills/resource-file-picker";
import { BrandButton } from "#/components/features/settings/brand-button";
import { cn } from "#/utils/utils";

const packageModes = [
  ["directory", I18nKey.CONVERSATION_PANEL$PREVIEW_DIRECTORY, FolderOpen],
  ["zip", I18nKey.RESOURCE$ZIP_ARCHIVE, Archive],
  ["url", I18nKey.RESOURCE$SOURCE_URL, Link2],
] as const;
const sourceExample = "https://raw.githubusercontent.com/…/SKILL.md";

export function SkillPackageImport({
  admin,
  onClose,
}: {
  admin: boolean;
  onClose: () => void;
}) {
  const { t } = useTranslation("nexus");
  const client = useQueryClient();
  const [source, setSource] = React.useState<PackageSource>();
  const [preview, setPreview] = React.useState<PackagePreview>();
  const [scope, setScope] = React.useState<SkillScope>("user");
  const [name, setName] = React.useState("");
  const [url, setUrl] = React.useState("");
  const [readError, setReadError] = React.useState("");
  const [sourceName, setSourceName] = React.useState("");
  const fileRead = React.useRef(0);
  const [mode, setMode] = React.useState("directory");
  const read = useMutation({
    mutationFn: SkillService.preview,
    onSuccess: (data) => {
      setPreview(data);
      setName(data.name);
    },
  });
  const save = useMutation({
    mutationFn: () =>
      SkillService.importPackage(source!, preview!.digest, name, scope),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: SKILL_REGISTRY_QUERY_KEY });
      onClose();
    },
  });
  const busy = read.isPending || save.isPending;
  function reset() {
    fileRead.current++;
    setPreview(undefined);
    setSource(undefined);
    setSourceName("");
    setReadError("");
    read.reset();
    save.reset();
  }
  async function selectFiles(list: FileList | null) {
    reset();
    if (!list?.length) return;
    const id = fileRead.current;
    const files = Array.from(list);
    if (
      files.length > 201 ||
      files.reduce((sum, f) => sum + f.size, 0) > 10747904
    ) {
      setReadError(t(I18nKey.RESOURCE$PACKAGE_EXCEEDS_THE_SIZE_LIMIT));
      return;
    }
    try {
      if (mode === "zip") {
        const bytes = new Uint8Array(await files[0].arrayBuffer());
        if (id === fileRead.current) {
          setSource({ zip_base64: bytesToBase64(bytes) });
          setSourceName(files[0].name);
        }
        return;
      }
      const entries = await Promise.all(
        files.map(async (file) => {
          const bytes = new Uint8Array(await file.arrayBuffer());
          return {
            path: file.webkitRelativePath || file.name,
            mode: looksExecutable(file.name, bytes) ? 0o755 : 0o644,
            content_base64: bytesToBase64(bytes),
          };
        }),
      );
      if (id === fileRead.current) {
        setSource({ files: entries });
        setSourceName(entries[0].path.split("/")[0]);
      }
    } catch {
      if (id === fileRead.current)
        setReadError(t(I18nKey.RESOURCE$COULD_NOT_READ_THE_SELECTED_FILES));
    }
  }
  const error = read.error || save.error;
  return (
    <section
      data-testid="skill-package-import"
      className="mx-auto min-w-0 w-full max-w-3xl"
      aria-labelledby="skill-package-title"
    >
      <SkillBackButton
        onClick={onClose}
        testId="skill-package-close"
        disabled={busy}
      />
      <header className="mb-4">
        <SkillPageHeading
          id="skill-package-title"
          className="text-2xl font-semibold tracking-tight"
        >
          {t(I18nKey.RESOURCE$IMPORT_SKILL)}
        </SkillPageHeading>
      </header>
      <fieldset disabled={busy} className="grid min-w-0 gap-4">
        <div
          className={cn(
            formStyles.panel,
            formStyles.fields,
            formStyles.inset,
            "grid gap-4",
          )}
        >
          <div
            role="group"
            aria-label={t(I18nKey.RESOURCE$IMPORT_SKILL)}
            className="flex flex-wrap gap-2"
          >
            {packageModes.map(([id, title, Icon]) => (
              <button
                key={id}
                type="button"
                className="inline-flex min-h-9 items-center gap-2 rounded-lg border border-border bg-canvas-base px-3 text-sm font-medium text-text-secondary hover:bg-interactive-hover aria-pressed:border-contrast aria-pressed:bg-contrast aria-pressed:text-contrast-foreground"
                aria-pressed={mode === id}
                onClick={() => {
                  reset();
                  setMode(id);
                }}
              >
                <Icon size={15} aria-hidden />
                {t(title)}
              </button>
            ))}
          </div>
          {mode === "url" ? (
            <label className="grid gap-2 text-sm">
              {t(I18nKey.RESOURCE$SOURCE_URL)}
              <input
                data-testid="skill-package-url"
                type="url"
                value={url}
                className={resourceField}
                placeholder={sourceExample}
                onChange={(e) => {
                  reset();
                  setUrl(e.target.value);
                  setSource(
                    e.target.value.trim()
                      ? { url: e.target.value.trim() }
                      : undefined,
                  );
                }}
              />
            </label>
          ) : (
            <div className="flex min-w-0 flex-wrap items-center gap-3">
              <ResourceFilePicker
                key={mode}
                label={t(
                  mode === "zip"
                    ? I18nKey.RESOURCE$CHOOSE_FILES
                    : I18nKey.RESOURCE$CHOOSE_DIRECTORY,
                )}
                data-testid="skill-package-files"
                accept={mode === "zip" ? ".zip" : undefined}
                multiple={mode === "directory"}
                directory={mode === "directory"}
                onPick={(files) => void selectFiles(files)}
              />
              {sourceName && (
                <span
                  className="min-w-0 truncate text-sm text-muted"
                  role="status"
                >
                  {sourceName}
                </span>
              )}
            </div>
          )}
          <BrandButton
            type="button"
            variant={preview ? "secondary" : "primary"}
            testId="skill-package-preview"
            isDisabled={busy || !source}
            aria-busy={read.isPending}
            onClick={() => source && read.mutate(source)}
          >
            {t(
              read.isPending
                ? I18nKey.HOME$LOADING
                : I18nKey.RESOURCE$PREVIEW_FILES,
            )}
          </BrandButton>
        </div>
        {(readError || error) && (
          <p
            role="alert"
            className="rounded-lg bg-feedback-error/10 px-3 py-2 text-sm text-feedback-error"
          >
            {readError ||
              (error instanceof HttpError
                ? error.detail
                : t(I18nKey.RESOURCE$IMPORT_FAILED))}
          </p>
        )}
        {preview && (
          <section
            className={cn(formStyles.panel, formStyles.fields, "grid gap-3")}
          >
            <h2 className="text-sm font-semibold">
              {t(I18nKey.SKILLREG$FIELD_FILES)}
            </h2>
            <ul className={cn(styles.fileList, "max-h-48 overflow-auto")}>
              {preview.files.map((f) => (
                <li key={f.path} className={styles.fileRow}>
                  <FileText size={14} aria-hidden />
                  <code className="min-w-0 flex-1 wrap-anywhere">{f.path}</code>
                  <span className="shrink-0 text-xs text-muted">
                    {f.size} B
                  </span>
                </li>
              ))}
            </ul>
            <div className="grid min-w-0 gap-3 sm:grid-cols-2">
              <label className="grid gap-2 text-sm">
                {t(I18nKey.MEP$FIELD_NAME)}
                <input
                  data-testid="skill-package-name"
                  className={resourceField}
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
              </label>
              {admin && (
                <label className="grid gap-2 text-sm">
                  {t(I18nKey.MCP$SCOPE_LABEL)}
                  <select
                    className={resourceField}
                    value={scope}
                    onChange={(e) => setScope(e.target.value as SkillScope)}
                  >
                    <option value="user">
                      {t(I18nKey.MCP$SCOPE_BADGE_USER)}
                    </option>
                    <option value="global">
                      {t(I18nKey.MCP$SCOPE_BADGE_GLOBAL)}
                    </option>
                  </select>
                </label>
              )}
            </div>
            <BrandButton
              testId="skill-package-save"
              isDisabled={busy || !/^[\w-]{1,100}$/.test(name)}
              variant="primary"
              className="justify-self-end"
              type="button"
              onClick={() => save.mutate()}
            >
              {t(I18nKey.RESOURCE$SAVE_DRAFT)}
            </BrandButton>
          </section>
        )}
      </fieldset>
    </section>
  );
}
