import { AgentServerClient } from "@nexus/client/clients";
import { getAgentServerClientOptions } from "../agent-server-client-options";

export type SkillScope = "global" | "user";
export type SkillVersionStatus = "draft" | "published" | "archived";

export interface SkillFileInfo {
  path: string;
  mode: number;
  size: number;
  sha256: string;
}

export interface SkillVersion {
  id: number;
  skill_id: number;
  version: number;
  status: SkillVersionStatus;
  description: string | null;
  content_hash: string;
  source: string;
  category?: string | null;
  triggers?: string[];
  parent_version_id?: number | null;
  source_ref?: string | null;
  note: string | null;
  created_by: number;
  created_at: string;
  published_at: string | null;
  files: SkillFileInfo[];
}

export interface SkillVersionContent extends SkillVersion {
  content: string;
}

export interface SkillBinding {
  id: number;
  skill_id: number;
  scope: SkillScope;
  name: string;
  enabled: boolean;
}

export interface Skill {
  id: number;
  name: string;
  created_by: number;
  published: SkillVersion | null;
  has_draft: boolean;
  bindings: SkillBinding[];
}

/** A file as it travels: its bytes base64 encoded, its Unix permission bits set by the sender. */
export interface SkillFileUpload {
  path: string;
  mode: number;
  content_base64: string;
}

export interface SkillCreateInput {
  name: string;
  scope: SkillScope;
  description?: string;
  category?: string;
  triggers?: string[];
  content: string;
  files: SkillFileUpload[];
}

/** Omitted fields keep what the draft has; `files`, when sent, replaces the whole file set. */
export interface DraftPatch {
  description?: string;
  category?: string;
  triggers?: string[];
  content?: string;
  note?: string;
  files?: SkillFileUpload[];
}

export type PackageSource =
  { files: SkillFileUpload[] } | { zip_base64: string } | { url: string };
export interface PackagePreview {
  name: string;
  digest: string;
  content: string;
  files: SkillFileInfo[];
}

const BASE = "/api/skills";

const client = () => new AgentServerClient(getAgentServerClientOptions());

/** The skill registry of Nexus: a skill is versioned, and only a published version reaches a conversation. */
class SkillRegistryService {
  static list(): Promise<Skill[]> {
    return client().get<Skill[]>(BASE);
  }

  static create(input: SkillCreateInput): Promise<Skill> {
    return client().post<Skill>(BASE, input);
  }

  static preview(source: PackageSource): Promise<PackagePreview> {
    return client().post(`${BASE}/import-preview`, source);
  }

  static importPackage(
    source: PackageSource,
    digest: string,
    name: string,
    scope: SkillScope,
  ): Promise<Skill> {
    return client().post(`${BASE}/import`, { ...source, digest, name, scope });
  }

  static fork(id: number, version: number, name: string): Promise<Skill> {
    return client().post(`${BASE}/${id}/fork`, { name, version });
  }

  static bindPersonal(id: number, enabled: boolean): Promise<Skill> {
    return client().post(`${BASE}/${id}/bindings`, { scope: "user", enabled });
  }

  static inherit(bindingId: number): Promise<void> {
    return client().delete(`${BASE}/bindings/${bindingId}`);
  }

  static rename(id: number, name: string): Promise<Skill> {
    return client().patch<Skill>(`${BASE}/${id}`, { name });
  }

  static remove(id: number): Promise<void> {
    return client().delete<void>(`${BASE}/${id}`);
  }

  static versions(id: number): Promise<SkillVersion[]> {
    return client().get<SkillVersion[]>(`${BASE}/${id}/versions`);
  }

  static version(id: number, version: number): Promise<SkillVersionContent> {
    return client().get<SkillVersionContent>(
      `${BASE}/${id}/versions/${version}`,
    );
  }

  static filePath(version: SkillVersion, path: string): string {
    return `${BASE}/${version.skill_id}/versions/${version.version}/files/${path.split("/").map(encodeURIComponent).join("/")}`;
  }

  static fileUrl(version: SkillVersion, path: string): string {
    return getAgentServerClientOptions().host + this.filePath(version, path);
  }

  static file(
    version: SkillVersion,
    path: string,
    signal?: AbortSignal,
  ): Promise<Blob> {
    return client().get(this.filePath(version, path), {
      responseType: "blob",
      signal,
    });
  }

  static startDraft(id: number): Promise<SkillVersion> {
    return client().post<SkillVersion>(`${BASE}/${id}/versions`);
  }

  static editDraft(id: number, patch: DraftPatch): Promise<SkillVersion> {
    return client().put<SkillVersion>(`${BASE}/${id}/draft`, patch);
  }

  static publish(id: number): Promise<SkillVersion> {
    return client().post<SkillVersion>(`${BASE}/${id}/publish`);
  }

  static rollback(id: number, version: number): Promise<SkillVersion> {
    return client().post<SkillVersion>(
      `${BASE}/${id}/versions/${version}/rollback`,
    );
  }

  static setEnabled(
    bindingId: number,
    enabled: boolean,
  ): Promise<SkillBinding> {
    return client().patch<SkillBinding>(`${BASE}/bindings/${bindingId}`, {
      enabled,
    });
  }
}

export default SkillRegistryService;
