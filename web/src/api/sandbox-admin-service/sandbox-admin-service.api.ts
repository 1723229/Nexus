import { AgentServerClient } from "@nexus/client/clients";
import { getAgentServerClientOptions } from "../agent-server-client-options";

/** What the platform limits sandboxes to; a ceiling that is null is one the platform does not set. */
export interface PlatformQuota {
  max_live: number;
  max_per_user: number;
  idle_minutes: number;
  retain_days: number;
  planning_memory_mib: number;
  reserve_percent: number;
  memory_mib: number | null;
  cpu_millicores: number | null;
  pids_limit: number | null;
}

/** What one user's row overrides; whatever is null is the platform's. */
export interface UserQuota {
  max_per_user: number | null;
  memory_mib: number | null;
  cpu_millicores: number | null;
  pids_limit: number | null;
}

export type QuotaRow = {
  [Field in keyof PlatformQuota]: PlatformQuota[Field] | null;
} & {
  scope: "platform" | "user";
  user_id: number | null;
  updated_at: string | null;
};

export interface QuotaPage {
  platform: QuotaRow;
  users: QuotaRow[];
}

export interface SandboxInstanceRow {
  conversation_id: string;
  owner_id: number;
  owner: string;
  title: string | null;
  state: string;
  execution_status: string;
  container_id: string | null;
  memory_mib: number | null;
  cpu_millicores: number | null;
  pids_limit: number | null;
  started_at: string | null;
  last_active_at: string | null;
}

export interface SandboxCapacity {
  used: number;
  total: number;
  available: number;
  memory_slots: number;
  cpu_slots: number;
  admin_limit: number;
}

export interface SandboxEventRow {
  id: number;
  kind: string;
  actor_type: "system" | "admin" | "user";
  actor_id: number | null;
  conversation_id: string | null;
  detail: Record<string, unknown>;
  created_at: string;
}

export interface SandboxEventPage {
  items: SandboxEventRow[];
  next_page_id: number | null;
}

const BASE = "/api/admin/sandbox";

const client = () => new AgentServerClient(getAgentServerClientOptions());

/** The administrator's view of the sandboxes: their limits, what is running, and what has happened. */
class SandboxAdminService {
  static quota() {
    return client().get<QuotaPage>(`${BASE}/quota`);
  }

  static setPlatform(quota: PlatformQuota) {
    return client().put<QuotaRow>(`${BASE}/quota`, quota);
  }

  static setUser(userId: number, quota: UserQuota) {
    return client().put<QuotaRow>(`${BASE}/quota/users/${userId}`, quota);
  }

  static async removeUser(userId: number): Promise<void> {
    await client().delete(`${BASE}/quota/users/${userId}`);
  }

  static capacity() {
    return client().get<SandboxCapacity>(`${BASE}/capacity`);
  }

  static instances() {
    return client().get<SandboxInstanceRow[]>(`${BASE}/instances`);
  }

  static async stop(conversationId: string): Promise<void> {
    await client().post(`${BASE}/instances/${conversationId}/stop`, {});
  }

  static events(options: { before?: number; kind?: string } = {}) {
    return client().get<SandboxEventPage>(`${BASE}/events`, {
      params: {
        limit: 50,
        ...(options.before ? { before: options.before } : {}),
        ...(options.kind ? { kind: options.kind } : {}),
      },
    });
  }
}

export default SandboxAdminService;
