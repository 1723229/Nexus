import { SkillPageHeading } from "./skill-document";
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
import {
  resourceField,
  resourceButton,
  resourcePanel,
} from "#/components/features/skills/resource-controls";

const packageModes = [
  ["directory", I18nKey.CONVERSATION_PANEL$PREVIEW_DIRECTORY],
  ["zip", I18nKey.RESOURCE$ZIP_ARCHIVE],
  ["url", I18nKey.RESOURCE$SOURCE_URL],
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
        if (id === fileRead.current)
          setSource({ zip_base64: bytesToBase64(bytes) });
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
      if (id === fileRead.current) setSource({ files: entries });
    } catch {
      if (id === fileRead.current)
        setReadError(t(I18nKey.RESOURCE$COULD_NOT_READ_THE_SELECTED_FILES));
    }
  }
  const error = read.error || save.error;
  return (
    <section
      data-testid="skill-package-import"
      className={`${resourcePanel} space-y-3`}
    >
      <header className="flex items-center justify-between">
        <SkillPageHeading className="font-semibold">
          {t(I18nKey.RESOURCE$IMPORT_SKILL)}
        </SkillPageHeading>
        <button
          type="button"
          className={resourceButton}
          disabled={busy}
          onClick={onClose}
        >
          {t(I18nKey.BUTTON$CLOSE)}
        </button>
      </header>
      <fieldset disabled={busy} className="space-y-3">
        <div className="flex gap-2">
          {packageModes.map(([id, title]) => (
            <button
              key={id}
              type="button"
              className={resourceButton}
              aria-pressed={mode === id}
              onClick={() => {
                reset();
                setMode(id);
              }}
            >
              {t(title)}
            </button>
          ))}
        </div>
        {mode === "url" ? (
          <label className="block text-sm">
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
                setSource({ url: e.target.value });
              }}
            />
          </label>
        ) : (
          <input
            key={mode}
            aria-label={mode}
            data-testid="skill-package-files"
            type="file"
            accept={mode === "zip" ? ".zip" : undefined}
            multiple={mode === "directory"}
            {...(mode === "directory" ? { webkitdirectory: "" } : {})}
            onChange={(e) => void selectFiles(e.target.files)}
          />
        )}
        <button
          type="button"
          className={resourceButton}
          data-testid="skill-package-preview"
          disabled={!source}
          onClick={() => source && read.mutate(source)}
        >
          {t(I18nKey.RESOURCE$PREVIEW_FILES)}
        </button>
        {preview && (
          <div className="space-y-3 border-t border-border pt-3">
            <ul className="max-h-48 overflow-auto font-mono text-xs">
              {preview.files.map((f) => (
                <li key={f.path} className="flex justify-between gap-2 py-1">
                  <span>{f.path}</span>
                  <span>{f.size} B</span>
                </li>
              ))}
            </ul>
            <label>
              {t(I18nKey.MEP$FIELD_NAME)}
              <input
                data-testid="skill-package-name"
                className={resourceField}
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </label>
            {admin && (
              <select
                aria-label={t(I18nKey.RESOURCE$SCOPE)}
                value={scope}
                onChange={(e) => setScope(e.target.value as SkillScope)}
              >
                <option value="user">{t(I18nKey.MCP$SCOPE_BADGE_USER)}</option>
                <option value="global">
                  {t(I18nKey.MCP$SCOPE_BADGE_GLOBAL)}
                </option>
              </select>
            )}
            <button
              data-testid="skill-package-save"
              disabled={!/^[\w-]{1,100}$/.test(name)}
              className={resourceButton}
              type="button"
              onClick={() => save.mutate()}
            >
              {t(I18nKey.RESOURCE$SAVE_DRAFT)}
            </button>
          </div>
        )}
      </fieldset>
      {(readError || error) && (
        <p role="alert">
          {readError ||
            (error instanceof HttpError
              ? error.detail
              : t(I18nKey.RESOURCE$IMPORT_FAILED))}
        </p>
      )}
    </section>
  );
}
