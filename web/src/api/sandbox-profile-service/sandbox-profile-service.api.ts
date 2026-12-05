import { AgentServerClient } from "@nexus/client/clients";
import { getAgentServerClientOptions } from "../agent-server-client-options";

export type BuildStatus = "none" | "building" | "ready" | "failed";

/** What any account may know of a profile: enough to choose one. */
export interface SandboxProfileSummary {
  id: number;
  name: string;
  description: string | null;
  build_status: BuildStatus;
  is_default: boolean;
  cpu_millicores: number;
  memory_mib: number;
  pids_limit: number;
}

/** The whole profile, which only administrators receive. */
export interface SandboxProfile extends SandboxProfileSummary {
  dockerfile: string;
  build_files: Record<string, string>;
  environment: Record<string, string>;
  image_tag: string | null;
  build_log: string | null;
  probed_at: string | null;
}

export interface SandboxProfileInput {
  name: string;
  description: string | null;
  dockerfile: string;
  build_files: Record<string, string>;
  environment: Record<string, string>;
  cpu_millicores: number;
  memory_mib: number;
  pids_limit: number;
}

export type SandboxProfilePatch = Partial<SandboxProfileInput> & {
  is_default?: boolean;
};

const BASE = "/api/sandbox-profiles";

const client = () => new AgentServerClient(getAgentServerClientOptions());

/** The sandbox images conversations can start from. */
class SandboxProfileService {
  static buildDefaults() {
    return client().get<{ dockerfile: string }>(`${BASE}/build-defaults`);
  }

  /** For an administrator every profile with its inside; for anyone else the built ones, summarised. */
  static list(): Promise<SandboxProfile[] | SandboxProfileSummary[]> {
    return client().get<SandboxProfile[] | SandboxProfileSummary[]>(BASE);
  }

  static create(input: SandboxProfileInput): Promise<SandboxProfile> {
    return client().post<SandboxProfile>(BASE, input);
  }

  static update(
    id: number,
    patch: SandboxProfilePatch,
  ): Promise<SandboxProfile> {
    return client().patch<SandboxProfile>(`${BASE}/${id}`, patch);
  }

  static async remove(id: number): Promise<void> {
    await client().delete(`${BASE}/${id}`);
  }

  /** Starts the build; it runs on the server and the status says how it went. */
  static build(id: number): Promise<SandboxProfile> {
    return client().post<SandboxProfile>(`${BASE}/${id}/build`, {});
  }
}

export default SandboxProfileService;
