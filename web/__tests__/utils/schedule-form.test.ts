import { describe, expect, it } from "vitest";
import type { Schedule } from "#/api/schedule-service/schedule-service.api";
import {
  buildSchedulePatch,
  buildScheduleInput,
  emptyScheduleForm,
  formFromSchedule,
  looksLikeCron,
  validateScheduleForm,
} from "#/utils/schedule-form";

const schedule: Schedule = {
  id: 1,
  name: "morning",
  cron: "0 9 * * *",
  timezone: "Asia/Shanghai",
  prompt: "Summarize",
  agent_kind: "claude-code",
  project_id: null,
  overlap_policy: "skip",
  enabled: true,
  next_run_at: null,
  last_triggered_at: null,
  disabled_reason: null,
  disabled_detail: null,
  disabled_at: null,
  created_at: "2026-12-03T00:00:00Z",
  last_run: null,
};

describe("looksLikeCron", () => {
  it.each(["0 9 * * *", "*/5 * * * 1-5", "  0   9 * * *  "])(
    "accepts %j",
    (text) => expect(looksLikeCron(text)).toBe(true),
  );
  it.each(["", "0 9 * *", "0 9 * * * *", "daily"])("refuses %j", (text) =>
    expect(looksLikeCron(text)).toBe(false),
  );
});

describe("validateScheduleForm", () => {
  const valid = { ...emptyScheduleForm("UTC"), name: "a", prompt: "b" };

  it("accepts a named task with a prompt", () => {
    expect(validateScheduleForm(valid)).toBeNull();
  });

  it("names the first thing wrong", () => {
    expect(validateScheduleForm({ ...valid, name: " " })).toBe("name");
    expect(validateScheduleForm({ ...valid, cron: "x" })).toBe("cron");
    expect(validateScheduleForm({ ...valid, prompt: "" })).toBe("prompt");
  });
});

describe("a new form", () => {
  it("starts in the given zone, at 09:00 daily, for Claude Code", () => {
    expect(emptyScheduleForm("Europe/Paris")).toMatchObject({
      cron: "0 9 * * *",
      timezone: "Europe/Paris",
      agent_kind: "claude-code",
      overlap_policy: "skip",
    });
  });
});

describe("buildScheduleInput", () => {
  it("trims, collapses the cron's spaces and falls back to UTC", () => {
    expect(
      buildScheduleInput({
        ...emptyScheduleForm("UTC"),
        name: " a ",
        cron: " 0   9 * * * ",
        timezone: " ",
        prompt: "go",
      }),
    ).toEqual({
      name: "a",
      cron: "0 9 * * *",
      timezone: "UTC",
      prompt: "go",
      agent_kind: "claude-code",
      overlap_policy: "skip",
    });
  });
});

describe("buildSchedulePatch", () => {
  it("is empty for a form as it was loaded", () => {
    expect(buildSchedulePatch(schedule, formFromSchedule(schedule))).toEqual(
      {},
    );
  });

  it("holds only what changed", () => {
    expect(
      buildSchedulePatch(schedule, {
        ...formFromSchedule(schedule),
        cron: "30  8 * * 1-5",
        overlap_policy: "allow",
      }),
    ).toEqual({ cron: "30 8 * * 1-5", overlap_policy: "allow" });
  });
});
