import { describe, expect, it, beforeEach } from "vitest";
import { renderHook, act } from "@testing-library/react";
import { useTaskList } from "#/hooks/use-task-list";
import { useEventStore } from "#/stores/use-event-store";
import type { OHEvent } from "#/stores/use-event-store";
import type { MessageEvent } from "#/types/agent-server/core";

function createTaskTrackerObservation(
  id: string,
  command: string,
  taskList: Array<{
    title: string;
    notes: string;
    status: "todo" | "in_progress" | "done";
  }>,
): OHEvent {
  return {
    id,
    timestamp: `2025-07-01T00:00:0${id}Z`,
    source: "environment",
    tool_name: "task_tracker",
    tool_call_id: `call_${id}`,
    action_id: `action_${id}`,
    observation: {
      kind: "TaskTrackerObservation",
      content: "Task list updated",
      command,
      task_list: taskList,
    },
  } as OHEvent;
}

function createUserMessage(id: string): MessageEvent {
  return {
    id,
    timestamp: `2025-07-01T00:00:0${id}Z`,
    source: "user",
    llm_message: {
      role: "user",
      content: [{ type: "text", text: "Hello" }],
    },
    activated_skills: [],
    extended_content: [],
  };
}

beforeEach(() => {
  useEventStore.setState({
    events: [],
    eventIds: new Set(),
    uiEvents: [],
  });
});

it("updates the task panel from native ACP plan notifications", () => {
  const { result } = renderHook(() => useTaskList());
  for (const status of ["pending", "completed"] as const) {
    act(() =>
      useEventStore.getState().addEvent({
        id: status,
        timestamp:
          status === "pending"
            ? "2026-12-04T01:00:00Z"
            : "2026-12-04T01:01:00Z",
        source: "environment",
        kind: "ConversationStateUpdateEvent",
        key: "acp_plan",
        value: [{ content: "Verify the document", status }],
      }),
    );
    expect(result.current.taskList[0]).toMatchObject({
      title: "Verify the document",
      status: status === "pending" ? "todo" : "done",
    });
  }
});

it("uses successful workbench task receipts and preserves a native plan", () => {
  const { result } = renderHook(() => useTaskList());
  const receipt = {
    id: "receipt",
    timestamp: "2026-12-05T00:00:00Z",
    source: "agent",
    kind: "ACPToolCallEvent",
    title: "mcp.nexus-workbench-tasks.task_tracker",
    tool_call_id: "call",
    tool_kind: "execute",
    status: "completed",
    raw_input: null,
    content: null,
    is_error: false,
    raw_output: {
      result: {
        structuredContent: {
          command: "view",
          task_list: [
            { title: "Stored task", notes: "", status: "in_progress" },
          ],
        },
      },
    },
  } as const;
  act(() =>
    useEventStore
      .getState()
      .addEvent({ ...receipt, id: "failed", is_error: true }),
  );
  expect(result.current.hasTaskList).toBe(false);
  act(() => useEventStore.getState().addEvent(receipt));
  expect(result.current.taskList[0]).toMatchObject({
    title: "Stored task",
    status: "in_progress",
  });
  act(() =>
    useEventStore.getState().addEvents([
      {
        id: "native",
        timestamp: "2026-12-05T00:00:01Z",
        source: "environment",
        kind: "ConversationStateUpdateEvent",
        key: "acp_plan",
        value: [{ content: "Native priority", status: "completed" }],
      },
      { ...receipt, id: "later-view", timestamp: "2026-12-05T00:00:02Z" },
    ]),
  );
  expect(result.current.taskList[0]).toMatchObject({
    title: "Native priority",
    status: "done",
  });
});

describe("useTaskList", () => {
  it("returns empty taskList and hasTaskList=false when no events exist", () => {
    const { result } = renderHook(() => useTaskList());

    expect(result.current.taskList).toEqual([]);
    expect(result.current.hasTaskList).toBe(false);
  });

  it("returns empty taskList when no task tracking observations exist", () => {
    const event = createUserMessage("1");
    useEventStore.setState({
      events: [event],
      eventIds: new Set(["1"]),
      uiEvents: [],
    });

    const { result } = renderHook(() => useTaskList());

    expect(result.current.taskList).toEqual([]);
    expect(result.current.hasTaskList).toBe(false);
  });

  it('returns the task list from a TaskTrackerObservation with command="plan"', () => {
    const tasks = [
      { title: "First task", notes: "", status: "todo" as const },
      {
        title: "Second task",
        notes: "some note",
        status: "in_progress" as const,
      },
    ];
    const event = createTaskTrackerObservation("1", "plan", tasks);

    useEventStore.setState({
      events: [event],
      eventIds: new Set(["1"]),
      uiEvents: [event],
    });

    const { result } = renderHook(() => useTaskList());

    expect(result.current.taskList).toEqual([
      { id: "1", title: "First task", notes: undefined, status: "todo" },
      {
        id: "2",
        title: "Second task",
        notes: "some note",
        status: "in_progress",
      },
    ]);
    expect(result.current.hasTaskList).toBe(true);
  });

  it('ignores TaskTrackerObservation with command !== "plan"', () => {
    const tasks = [{ title: "First task", notes: "", status: "todo" as const }];
    const event = createTaskTrackerObservation("1", "view", tasks);

    useEventStore.setState({
      events: [event],
      eventIds: new Set(["1"]),
      uiEvents: [event],
    });

    const { result } = renderHook(() => useTaskList());

    expect(result.current.taskList).toEqual([]);
    expect(result.current.hasTaskList).toBe(false);
  });

  it("returns the latest task list when multiple plan events exist", () => {
    const earlyTasks = [
      { title: "First task", notes: "", status: "todo" as const },
    ];
    const lateTasks = [
      { title: "First task", notes: "", status: "done" as const },
      { title: "New task", notes: "wip", status: "in_progress" as const },
    ];

    const event1 = createTaskTrackerObservation("1", "plan", earlyTasks);
    const event2 = createTaskTrackerObservation("2", "plan", lateTasks);

    useEventStore.setState({
      events: [event1, event2],
      eventIds: new Set(["1", "2"]),
      uiEvents: [event1, event2],
    });

    const { result } = renderHook(() => useTaskList());

    expect(result.current.taskList).toEqual([
      { id: "1", title: "First task", notes: undefined, status: "done" },
      { id: "2", title: "New task", notes: "wip", status: "in_progress" },
    ]);
    expect(result.current.hasTaskList).toBe(true);
  });

  it("updates when new events are added to the store", () => {
    const { result } = renderHook(() => useTaskList());

    expect(result.current.hasTaskList).toBe(false);

    const tasks = [{ title: "New task", notes: "", status: "todo" as const }];
    const event = createTaskTrackerObservation("1", "plan", tasks);

    act(() => {
      useEventStore.setState({
        events: [event],
        eventIds: new Set(["1"]),
        uiEvents: [event],
      });
    });

    expect(result.current.taskList).toEqual([
      { id: "1", title: "New task", notes: undefined, status: "todo" },
    ]);
    expect(result.current.hasTaskList).toBe(true);
  });

  it("returns hasTaskList=false when the latest plan has an empty task list", () => {
    const event = createTaskTrackerObservation("1", "plan", []);

    useEventStore.setState({
      events: [event],
      eventIds: new Set(["1"]),
      uiEvents: [event],
    });

    const { result } = renderHook(() => useTaskList());

    expect(result.current.taskList).toEqual([]);
    expect(result.current.hasTaskList).toBe(false);
  });
});
