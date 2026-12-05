import type {
  SandboxProfile,
  SandboxProfileInput,
  SandboxProfilePatch,
} from "#/api/sandbox-profile-service/sandbox-profile-service.api";

export interface BuildFileRow {
  path: string;
  content: string;
}

export interface SandboxProfileFormValues {
  name: string;
  description: string;
  dockerfile: string;
  files: BuildFileRow[];
  /** One `NAME=value` per line. */
  environment: string;
  cpu: string;
  memory: string;
  pids: string;
}

export type SandboxProfileFormError =
  "name" | "dockerfile" | "environment" | "cpu" | "memory" | "pids" | "files";

const NAME = /^[A-Za-z0-9_-]{1,100}$/;
const VARIABLE = /^[A-Za-z_][A-Za-z0-9_]{0,127}$/;

export function emptyProfileForm(dockerfile: string): SandboxProfileFormValues {
  return {
    name: "",
    description: "",
    dockerfile,
    files: [],
    environment: "",
    cpu: "1500",
    memory: "2048",
    pids: "512",
  };
}

export function environmentToText(environment: Record<string, string>) {
  return Object.entries(environment)
    .map(([name, value]) => `${name}=${value}`)
    .join("\n");
}

/** `NAME=value` lines to a map; null when a line is not one. Blank lines are skipped. */
export function parseEnvironment(text: string): Record<string, string> | null {
  const result: Record<string, string> = {};
  for (const line of text.split("\n")) {
    if (line.trim() === "") continue;
    const at = line.indexOf("=");
    if (at < 1) return null;
    const name = line.slice(0, at).trim();
    if (!VARIABLE.test(name)) return null;
    result[name] = line.slice(at + 1).replace(/\r$/, "");
  }
  return result;
}

export function formFromProfile(
  profile: SandboxProfile,
): SandboxProfileFormValues {
  return {
    name: profile.name,
    description: profile.description ?? "",
    dockerfile: profile.dockerfile,
    files: Object.entries(profile.build_files).map(([path, content]) => ({
      path,
      content,
    })),
    environment: environmentToText(profile.environment),
    cpu: String(profile.cpu_millicores),
    memory: String(profile.memory_mib),
    pids: String(profile.pids_limit),
  };
}

function whole(text: string): number | null {
  return /^\d+$/.test(text.trim()) ? Number(text.trim()) : null;
}

function filesToMap(rows: BuildFileRow[]): Record<string, string> | null {
  const map: Record<string, string> = {};
  for (const row of rows) {
    const path = row.path.trim();
    if (path === "" && row.content === "") continue;
    if (path === "" || path in map) return null;
    map[path] = row.content;
  }
  return map;
}

export function validateProfileForm(
  values: SandboxProfileFormValues,
): SandboxProfileFormError | null {
  if (!NAME.test(values.name.trim())) return "name";
  if (values.dockerfile.trim() === "") return "dockerfile";
  if (filesToMap(values.files) === null) return "files";
  if (parseEnvironment(values.environment) === null) return "environment";
  if (whole(values.cpu) === null) return "cpu";
  if (whole(values.memory) === null) return "memory";
  if (whole(values.pids) === null) return "pids";
  return null;
}

/** The request body for a valid form; call after {@link validateProfileForm} found nothing wrong. */
export function buildProfileInput(
  values: SandboxProfileFormValues,
): SandboxProfileInput {
  return {
    name: values.name.trim(),
    description: values.description.trim() || null,
    dockerfile: values.dockerfile,
    build_files: filesToMap(values.files) ?? {},
    environment: parseEnvironment(values.environment) ?? {},
    cpu_millicores: Number(values.cpu),
    memory_mib: Number(values.memory),
    pids_limit: Number(values.pids),
  };
}

function sameMap(a: Record<string, string>, b: Record<string, string>) {
  const keys = Object.keys(a);
  return (
    keys.length === Object.keys(b).length &&
    keys.every((key) => a[key] === b[key])
  );
}

/** Only what differs from the stored profile, so an untouched Dockerfile does not reset its build. */
export function buildProfilePatch(
  profile: SandboxProfile,
  values: SandboxProfileFormValues,
): SandboxProfilePatch {
  const next = buildProfileInput(values);
  const patch: SandboxProfilePatch = {};
  if (next.name !== profile.name) patch.name = next.name;
  if (next.description !== profile.description)
    patch.description = next.description;
  if (next.dockerfile !== profile.dockerfile)
    patch.dockerfile = next.dockerfile;
  if (!sameMap(next.build_files, profile.build_files))
    patch.build_files = next.build_files;
  if (!sameMap(next.environment, profile.environment))
    patch.environment = next.environment;
  if (next.cpu_millicores !== profile.cpu_millicores)
    patch.cpu_millicores = next.cpu_millicores;
  if (next.memory_mib !== profile.memory_mib)
    patch.memory_mib = next.memory_mib;
  if (next.pids_limit !== profile.pids_limit)
    patch.pids_limit = next.pids_limit;
  return patch;
}
