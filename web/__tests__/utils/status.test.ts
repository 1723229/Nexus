import { describe, it, expect } from "vitest";
import { canStopRuntime, getStatusCode } from "#/utils/status";
import { I18nKey } from "#/i18n/declaration";
import { ExecutionStatus } from "#/types/agent-server/core";

describe("getStatusCode", () => {
  it("returns RUNNING_TASK when execution status is running", () => {
    const result = getStatusCode("OPEN", ExecutionStatus.RUNNING);
    expect(result).toBe(I18nKey.AGENT_STATUS$RUNNING_TASK);
  });

  it("returns WAITING_FOR_TASK when execution status is idle", () => {
    const result = getStatusCode("OPEN", ExecutionStatus.IDLE);
    expect(result).toBe(I18nKey.AGENT_STATUS$WAITING_FOR_TASK);
  });

  it("returns STOPPED when execution status is paused", () => {
    const result = getStatusCode("OPEN", ExecutionStatus.PAUSED);
    expect(result).toBe(I18nKey.CHAT_INTERFACE$STOPPED);
  });

  it("returns DISCONNECTED when websocket is closed and no task", () => {
    const result = getStatusCode("CLOSED", ExecutionStatus.IDLE);
    expect(result).toBe(I18nKey.CHAT_INTERFACE$DISCONNECTED);
  });

  it("returns CONNECTING for a first-ever connect (hasConnectedOnce omitted)", () => {
    const result = getStatusCode("CONNECTING", ExecutionStatus.IDLE);
    expect(result).toBe(I18nKey.CHAT_INTERFACE$CONNECTING);
  });

  it("returns CONNECTING, not RECONNECTING, while hasConnectedOnce is false", () => {
    const result = getStatusCode("CONNECTING", ExecutionStatus.IDLE, false);
    expect(result).toBe(I18nKey.CHAT_INTERFACE$CONNECTING);
  });

  it("returns RECONNECTING when a previously-open connection is connecting again", () => {
    const result = getStatusCode("CONNECTING", ExecutionStatus.IDLE, true);
    expect(result).toBe(I18nKey.CHAT_INTERFACE$RECONNECTING);
  });

  it.each(["CLOSED", "CLOSING"] as const)(
    "shows reconnecting during %s retry backoff",
    (state) => {
      expect(getStatusCode(state, ExecutionStatus.IDLE, true)).toBe(
        I18nKey.CHAT_INTERFACE$RECONNECTING,
      );
    },
  );
});

describe("canStopRuntime", () => {
  it("allows stopping while the agent is active", () => {
    expect(canStopRuntime(ExecutionStatus.RUNNING)).toBe(true);
    expect(canStopRuntime(ExecutionStatus.IDLE, null)).toBe(true);
  });

  it("allows stopping a running cloud sandbox after the agent is paused", () => {
    expect(canStopRuntime(ExecutionStatus.PAUSED, "RUNNING")).toBe(true);
  });

  it("hides stop once the sandbox is paused or the local agent is paused", () => {
    expect(canStopRuntime(ExecutionStatus.PAUSED, "PAUSED")).toBe(false);
    expect(canStopRuntime(ExecutionStatus.PAUSED, null)).toBe(false);
    expect(canStopRuntime(null, "MISSING")).toBe(false);
  });
});
