import { AgentServerClient } from "@nexus/client/clients";
import { getAgentServerClientOptions } from "../agent-server-client-options";

export type ScheduleAgentKind = "claude-code" | "codex";
export type ScheduleOverlap = "skip" | "allow";

export type ScheduleRunStatus =
  "queued" | "running" | "succeeded" | "failed" | "skipped" | "cancelled";

export interface ScheduleRun {
  id: number;
  job_id: number;
  tick: string;
  status: ScheduleRunStatus;
  conversation_id: string | null;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface Schedule {
  id: number;
  name: string;
  cron: string;
  timezone: string;
  prompt: string;
  agent_kind: ScheduleAgentKind;
  project_id: number | null;
  overlap_policy: ScheduleOverlap;
  enabled: boolean;
  next_run_at: string | null;
  last_triggered_at: string | null;
  disabled_reason: string | null;
  disabled_detail: string | null;
  disabled_at: string | null;
  created_at: string;
  last_run: ScheduleRun | null;
}

export interface ScheduleInput {
  name: string;
  cron: string;
  timezone: string;
  prompt: string;
  agent_kind: ScheduleAgentKind;
  overlap_policy: ScheduleOverlap;
  enabled?: boolean;
}

export type SchedulePatch = Partial<Omit<ScheduleInput, "enabled">> & {
  enabled?: boolean;
};

const BASE = "/api/schedules";

const client = () => new AgentServerClient(getAgentServerClientOptions());

/** The scheduled tasks of the signed-in account: cron jobs that start a conversation and send it a prompt. */
class ScheduleService {
  static list(): Promise<Schedule[]> {
    return client().get<Schedule[]>(BASE);
  }

  static create(input: ScheduleInput): Promise<Schedule> {
    return client().post<Schedule>(BASE, input);
  }

  static update(id: number, patch: SchedulePatch): Promise<Schedule> {
    return client().patch<Schedule>(`${BASE}/${id}`, patch);
  }

  static remove(id: number): Promise<void> {
    return client().delete<void>(`${BASE}/${id}`);
  }

  /** Queues a run at once; the worker starts it within a minute. */
  static runNow(id: number): Promise<ScheduleRun> {
    return client().post<ScheduleRun>(`${BASE}/${id}/run`);
  }

  static runs(id: number): Promise<ScheduleRun[]> {
    return client().get<ScheduleRun[]>(`${BASE}/${id}/executions`);
  }
}

export default ScheduleService;
