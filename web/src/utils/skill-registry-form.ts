import type {
  SkillCreateInput,
  SkillFileUpload,
  SkillScope,
} from "#/api/skill-registry/skill-registry.api";

export const EXECUTABLE_MODE = 0o755;
export const PLAIN_MODE = 0o644;

/** A file the user picked, its bytes already read. */
export interface PickedFile {
  path: string;
  executable: boolean;
  bytes: Uint8Array;
}

export interface SkillFormValues {
  name: string;
  scope: SkillScope;
  description: string;
  category?: string;
  triggers?: string;
  content: string;
  note: string;
  files: PickedFile[];
  /** On an existing draft: false keeps its files, true sends `files` in their place. */
  replaceFiles: boolean;
}

export const EMPTY_SKILL_FORM: SkillFormValues = {
  name: "",
  scope: "user",
  description: "",
  content: "",
  note: "",
  files: [],
  replaceFiles: false,
};

export type SkillFormError = "name" | "content" | "file";

const NAME_PATTERN = /^[a-zA-Z0-9_-]+$/;

/** A path inside the skill's folder: relative, no empty or dot segments, no backslash or NUL. */
export function isValidSkillPath(path: string): boolean {
  if (!path || path.length > 500) return false;
  if (path.startsWith("/") || path.includes("\\") || path.includes("\0"))
    return false;
  return path
    .split("/")
    .every((segment) => segment !== "" && segment !== "." && segment !== "..");
}

export function validateSkillForm(
  values: SkillFormValues,
  options: { needsName: boolean },
): SkillFormError | null {
  if (options.needsName && !NAME_PATTERN.test(values.name.trim()))
    return "name";
  if (!values.content.trim()) return "content";
  const sendsFiles = options.needsName || values.replaceFiles;
  if (sendsFiles) {
    const seen = new Set<string>();
    for (const file of values.files) {
      if (!isValidSkillPath(file.path) || seen.has(file.path)) return "file";
      seen.add(file.path);
    }
  }
  return null;
}

/** Standard base64 of raw bytes, in chunks so a large file does not overflow the call stack. */
export function bytesToBase64(bytes: Uint8Array): string {
  let binary = "";
  const chunk = 0x8000;
  for (let at = 0; at < bytes.length; at += chunk) {
    binary += String.fromCharCode(...bytes.subarray(at, at + chunk));
  }
  return btoa(binary);
}

export function toUploads(files: PickedFile[]): SkillFileUpload[] {
  return files.map((file) => ({
    path: file.path,
    mode: file.executable ? EXECUTABLE_MODE : PLAIN_MODE,
    content_base64: bytesToBase64(file.bytes),
  }));
}

export function buildSkillCreate(values: SkillFormValues): SkillCreateInput {
  const input: SkillCreateInput = {
    name: values.name.trim(),
    scope: values.scope,
    content: values.content,
    files: toUploads(values.files),
  };
  if (values.description.trim()) input.description = values.description.trim();
  if (values.category?.trim()) input.category = values.category.trim();
  if (values.triggers?.trim())
    input.triggers = values.triggers
      .split(",")
      .map((word) => word.trim())
      .filter(Boolean);
  return input;
}

/** What to change on a draft: only what differs, and the files only when the user chose to replace them. */
export function buildDraftPatch(
  current: {
    description: string | null;
    content: string;
    category?: string | null;
    triggers?: string[];
  },
  values: SkillFormValues,
): {
  description?: string;
  content?: string;
  note?: string;
  category?: string;
  triggers?: string[];
  files?: SkillFileUpload[];
} {
  const patch: ReturnType<typeof buildDraftPatch> = {};
  if (values.content !== current.content) patch.content = values.content;
  if (values.description.trim() !== (current.description ?? ""))
    patch.description = values.description.trim();
  if (values.note.trim()) patch.note = values.note.trim();
  if ((values.category ?? "").trim() !== (current.category ?? ""))
    patch.category = values.category?.trim() ?? "";
  const keywords = (values.triggers ?? "")
    .split(",")
    .map((word) => word.trim())
    .filter(Boolean);
  if (JSON.stringify(keywords) !== JSON.stringify(current.triggers ?? []))
    patch.triggers = keywords;
  if (values.replaceFiles) patch.files = toUploads(values.files);
  return patch;
}

/** Marks files that look like scripts as executable, as a starting point the user can change. */
export function looksExecutable(path: string, bytes: Uint8Array): boolean {
  if (/\.(sh|bash|py|rb|pl)$/i.test(path)) return true;
  return bytes.length > 1 && bytes[0] === 0x23 && bytes[1] === 0x21;
}
