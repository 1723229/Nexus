import type {
  Schedule,
  ScheduleAgentKind,
  ScheduleInput,
  SchedulePatch,
  ScheduleOverlap,
} from "#/api/schedule-service/schedule-service.api";

export interface ScheduleFormValues {
  name: string;
  cron: string;
  timezone: string;
  prompt: string;
  agent_kind: ScheduleAgentKind;
  overlap_policy: ScheduleOverlap;
}

export type ScheduleFormError = "name" | "cron" | "prompt";

/** The browser's own zone, so a new task starts in the zone its owner lives in. */
export function browserTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

export function emptyScheduleForm(
  timezone = browserTimezone(),
): ScheduleFormValues {
  return {
    name: "",
    cron: "0 9 * * *",
    timezone,
    prompt: "",
    agent_kind: "claude-code",
    overlap_policy: "skip",
  };
}

export function formFromSchedule(schedule: Schedule): ScheduleFormValues {
  return {
    name: schedule.name,
    cron: schedule.cron,
    timezone: schedule.timezone,
    prompt: schedule.prompt,
    agent_kind: schedule.agent_kind,
    overlap_policy: schedule.overlap_policy,
  };
}

/** Five whitespace separated fields; the API checks the rest, including that it can ever fire. */
export function looksLikeCron(text: string): boolean {
  return text.trim().split(/\s+/).length === 5;
}

export function validateScheduleForm(
  values: ScheduleFormValues,
): ScheduleFormError | null {
  if (!values.name.trim()) return "name";
  if (!looksLikeCron(values.cron)) return "cron";
  if (!values.prompt.trim()) return "prompt";
  return null;
}

export function buildScheduleInput(values: ScheduleFormValues): ScheduleInput {
  return {
    name: values.name.trim(),
    cron: values.cron.trim().split(/\s+/).join(" "),
    timezone: values.timezone.trim() || "UTC",
    prompt: values.prompt,
    agent_kind: values.agent_kind,
    overlap_policy: values.overlap_policy,
  };
}

/** Only what changed. */
export function buildSchedulePatch(
  schedule: Schedule,
  values: ScheduleFormValues,
): SchedulePatch {
  const next = buildScheduleInput(values);
  const patch: SchedulePatch = {};
  if (next.name !== schedule.name) patch.name = next.name;
  if (next.cron !== schedule.cron) patch.cron = next.cron;
  if (next.timezone !== schedule.timezone) patch.timezone = next.timezone;
  if (next.prompt !== schedule.prompt) patch.prompt = next.prompt;
  if (next.agent_kind !== schedule.agent_kind)
    patch.agent_kind = next.agent_kind;
  if (next.overlap_policy !== schedule.overlap_policy)
    patch.overlap_policy = next.overlap_policy;
  return patch;
}
