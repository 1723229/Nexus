import { useMemo } from "react";
import { useEventStore } from "#/stores/use-event-store";
import {
  isACPToolCallEvent,
  isObservationEvent,
} from "#/types/agent-server/type-guards";
import type { TaskTrackerObservation } from "#/types/agent-server/core/base/observation";
import type { ObservationEvent } from "#/types/agent-server/core/events/observation-event";

export interface TaskListItem {
  id: string;
  title: string;
  status: "todo" | "in_progress" | "done";
  notes?: string;
}

export function getCodexTaskSnapshot(
  event: ReturnType<typeof useEventStore.getState>["events"][number],
): TaskListItem[] | null {
  if (
    !isACPToolCallEvent(event) ||
    event.title !== "mcp.nexus-workbench-tasks.task_tracker" ||
    event.status !== "completed" ||
    event.is_error
  )
    return null;
  const output = event.raw_output as {
    result?: {
      isError?: boolean;
      structuredContent?: { command?: unknown; task_list?: unknown };
    };
  } | null;
  const snapshot = output?.result?.structuredContent;
  if (
    output?.result?.isError ||
    !snapshot ||
    (snapshot.command !== "plan" && snapshot.command !== "view")
  )
    return null;
  const tasks = snapshot.task_list;
  if (
    !Array.isArray(tasks) ||
    !tasks.every(
      (task) =>
        task &&
        typeof task.title === "string" &&
        typeof task.notes === "string" &&
        ["todo", "in_progress", "done"].includes(task.status),
    )
  )
    return null;
  return tasks.map((task, i) => ({
    id: String(i + 1),
    title: task.title,
    notes: task.notes,
    status: task.status,
  }));
}

export function getAcpTaskSnapshot(
  event: ReturnType<typeof useEventStore.getState>["events"][number],
): TaskListItem[] | null {
  if (
    "kind" in event &&
    event.kind === "ConversationStateUpdateEvent" &&
    event.key === "acp_plan"
  ) {
    return event.value.map((item, i) => ({
      id: String(i + 1),
      title: item.content,
      status: (
        {
          pending: "todo",
          in_progress: "in_progress",
          completed: "done",
        } as const
      )[item.status],
    }));
  }
  return null;
}

function getTaskListFromEvent(
  event: ReturnType<typeof useEventStore.getState>["events"][number],
): TaskListItem[] | null {
  const acpTasks = getAcpTaskSnapshot(event);
  if (acpTasks) return acpTasks;
  if (
    isObservationEvent(event) &&
    event.observation.kind === "TaskTrackerObservation"
  ) {
    const obs = (event as ObservationEvent<TaskTrackerObservation>).observation;
    if (obs.command === "plan") {
      return obs.task_list.map((t, i) => ({
        id: String(i + 1),
        title: t.title,
        status: t.status,
        notes: t.notes || undefined,
      }));
    }
  }

  return null;
}

export function useTaskList() {
  const events = useEventStore((state) => state.events);

  return useMemo(() => {
    let codexTasks: TaskListItem[] | null = null;
    for (let i = events.length - 1; i >= 0; i -= 1) {
      const taskList = getTaskListFromEvent(events[i]);
      if (taskList) {
        return { taskList, hasTaskList: taskList.length > 0 };
      }
      codexTasks ??= getCodexTaskSnapshot(events[i]);
    }

    const taskList = codexTasks ?? [];
    return { taskList, hasTaskList: taskList.length > 0 };
  }, [events]);
}
