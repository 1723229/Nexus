import { AgentServerClient } from "@nexus/client/clients";
import { getAgentServerClientOptions } from "../agent-server-client-options";

export type ProjectVisibility = "private" | "listed";
export type ProjectRole = "maintainer" | "member" | "viewer";

export interface ProjectInfo {
  id: number;
  name: string;
  description: string | null;
  visibility: ProjectVisibility;
  created_by: number;
  created_at: string;
  updated_at: string | null;
  /** The caller's role, or null for somebody looking at a listed project they are not in. */
  my_role: ProjectRole | null;
}

export interface ProjectMember {
  project_id: number;
  user_id: number;
  role: ProjectRole;
  username: string | null;
  name: string | null;
  created_at: string;
}

export interface JoinRequest {
  id: number;
  project_id: number;
  user_id: number;
  message: string | null;
  status: string;
  username: string | null;
  name: string | null;
  created_at: string;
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
  visibility: ProjectVisibility;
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

/** The projects of Nexus: who is in them, who asked to join, and the notes their conversations keep. */
class ProjectRegistryService {
  /** Every project the caller may see: listed ones, and the private ones they are in. */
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

  static addMember(
    id: number,
    username: string,
    role: ProjectRole,
  ): Promise<ProjectMember> {
    return client().post<ProjectMember>(`${BASE}/${id}/members`, {
      username,
      role,
    });
  }

  static setRole(
    id: number,
    userId: number,
    role: ProjectRole,
  ): Promise<ProjectMember> {
    return client().patch<ProjectMember>(`${BASE}/${id}/members/${userId}`, {
      role,
    });
  }

  static removeMember(id: number, userId: number): Promise<void> {
    return client().delete<void>(`${BASE}/${id}/members/${userId}`);
  }

  static requests(id: number): Promise<JoinRequest[]> {
    return client().get<JoinRequest[]>(`${BASE}/${id}/join-requests`);
  }

  static askToJoin(id: number, message: string): Promise<JoinRequest> {
    return client().post<JoinRequest>(`${BASE}/${id}/join-requests`, {
      message: message.trim() || null,
    });
  }

  static decide(
    id: number,
    requestId: number,
    status: "approved" | "rejected",
  ): Promise<JoinRequest> {
    return client().post<JoinRequest>(
      `${BASE}/${id}/join-requests/${requestId}/decision`,
      { status },
    );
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
