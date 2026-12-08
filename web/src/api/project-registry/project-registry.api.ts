import { AgentServerClient } from "@nexus/client/clients";
import { getAgentServerClientOptions } from "../agent-server-client-options";

export type ProjectRole = "maintainer" | "member" | "viewer";

export interface ProjectInfo {
  id: number;
  name: string;
  description: string | null;
  created_by: number;
  created_at: string;
  updated_at: string | null;
  my_role: ProjectRole;
}

export interface ProjectMember {
  project_id: number;
  user_id: number;
  role: ProjectRole;
  username: string | null;
  name: string | null;
  created_at: string;
}

export interface ProjectCandidate {
  user_id: number;
  username: string | null;
  name: string | null;
}

export interface MemoryFile {
  name: string;
  size: number;
  updated_at: string;
  revision: string;
}

export interface MemoryFileContent extends MemoryFile {
  content: string;
}

export interface ProjectInput {
  name: string;
  description?: string;
}

export type ProjectPatch = Partial<ProjectInput>;

const BASE = "/api/v1/projects";
const PAGE_SIZE = 100;
const MAX_PAGES = 20;

const client = () => new AgentServerClient(getAgentServerClientOptions());

interface Page<T> {
  data?: T[];
  has_more?: boolean;
}

/** Project details, membership and memory. */
class ProjectRegistryService {
  /** The caller's projects. */
  static async list(): Promise<ProjectInfo[]> {
    const found: ProjectInfo[] = [];
    for (let page = 1; page <= MAX_PAGES; page += 1) {
      const answer = await client().get<Page<ProjectInfo>>(
        `${BASE}?page=${page}&items_per_page=${PAGE_SIZE}`,
      );
      found.push(...(answer.data ?? []));
      if (!answer.has_more) break;
    }
    return found;
  }

  static get(id: number): Promise<ProjectInfo> {
    return client().get<ProjectInfo>(`${BASE}/${id}`);
  }

  static create(input: ProjectInput): Promise<ProjectInfo> {
    return client().post<ProjectInfo>(BASE, input);
  }

  static update(id: number, patch: ProjectPatch): Promise<ProjectInfo> {
    return client().patch<ProjectInfo>(`${BASE}/${id}`, patch);
  }

  static remove(id: number): Promise<void> {
    return client().delete<void>(`${BASE}/${id}`);
  }

  static members(id: number): Promise<ProjectMember[]> {
    return client().get<ProjectMember[]>(`${BASE}/${id}/members`);
  }

  static candidates(
    id: number,
    page: number,
    search: string,
  ): Promise<Page<ProjectCandidate>> {
    return client().get(`${BASE}/${id}/candidates`, {
      params: { page, items_per_page: 30, q: search || undefined },
    });
  }

  static replaceMembers(
    id: number,
    userIds: number[],
    expectedUserIds: number[],
  ): Promise<ProjectMember[]> {
    return client().put(`${BASE}/${id}/members`, {
      user_ids: userIds,
      expected_user_ids: expectedUserIds,
    });
  }

  static memory(id: number): Promise<MemoryFile[]> {
    return client().get<MemoryFile[]>(`${BASE}/${id}/memory`);
  }

  static memoryFile(id: number, name: string): Promise<MemoryFileContent> {
    return client().get<MemoryFileContent>(
      `${BASE}/${id}/memory/${encodeURIComponent(name)}`,
    );
  }
}

export default ProjectRegistryService;
