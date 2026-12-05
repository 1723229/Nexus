import { describe, expect, it } from "vitest";
import { getStatusColor } from "#/utils/utils";
import { AgentState } from "#/types/agent-state";
import {
  STATUS_ERROR_COLOR,
  STATUS_SUCCESS_COLOR,
} from "#/constants/status-colors";

const PAUSING_COLOR = "#FFD600";
const STOPPED_COLOR = "#ffffff";

describe("getStatusColor", () => {
  const baseOptions = {
    isPausing: false,
    isStartingStatus: false,
    isStopStatus: false,
    curAgentState: AgentState.RUNNING,
  };

  it("shows the pausing color first, before any other signal", () => {
    expect(
      getStatusColor({
        ...baseOptions,
        isPausing: true,
        isStartingStatus: true,
        isStopStatus: true,
        curAgentState: AgentState.ERROR,
      }),
    ).toBe(PAUSING_COLOR);
  });

  it("shows the starting color ahead of stopped and agent error", () => {
    expect(
      getStatusColor({
        ...baseOptions,
        isStartingStatus: true,
        isStopStatus: true,
        curAgentState: AgentState.ERROR,
      }),
    ).toBe(PAUSING_COLOR);
  });

  it("shows the stopped color ahead of agent error", () => {
    expect(
      getStatusColor({
        ...baseOptions,
        isStopStatus: true,
        curAgentState: AgentState.ERROR,
      }),
    ).toBe(STOPPED_COLOR);
  });

  it("shows the error color for an errored agent", () => {
    expect(
      getStatusColor({ ...baseOptions, curAgentState: AgentState.ERROR }),
    ).toBe(STATUS_ERROR_COLOR);
  });

  it("shows the success color by default", () => {
    expect(getStatusColor(baseOptions)).toBe(STATUS_SUCCESS_COLOR);
  });
});
