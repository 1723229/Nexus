import type { AgentEvent } from "#/types/agent-server/core";
import { ExecutionStatus } from "#/types/agent-server/core/base/common";
import {
  isConversationErrorEvent,
  isConversationStateUpdateEvent,
  isFinishActionEvent,
  isMessageEvent,
  isStreamingDeltaEvent,
  isUserMessageEvent,
} from "#/types/agent-server/type-guards";
import { parseMessageFromEvent } from "./event-content-helpers/parse-message-from-event";
import { splitInlineThink } from "./event-thought-helpers";

type ReplyOutcome = "complete" | "failed" | "interrupted";
type ReplyAction = { text: string; partial: boolean };

function executionOutcome(status: ExecutionStatus): ReplyOutcome | undefined {
  switch (status) {
    case ExecutionStatus.FINISHED:
      return "complete";
    case ExecutionStatus.PAUSED:
      return "interrupted";
    case ExecutionStatus.ERROR:
    case ExecutionStatus.STUCK:
      return "failed";
    default:
      return undefined;
  }
}

/** Resolve each turn against its own durable events, plus the current state for
 * the tail. Tool failures and plan snapshots do not settle a reply. */
export function indexTurnReplies(
  messages: readonly AgentEvent[],
  history: readonly AgentEvent[],
  edits: ReadonlyMap<string, string>,
  hasOlderEvents: boolean,
  currentStatus: ExecutionStatus | null | undefined,
) {
  const visible = new Set(messages.map((event) => event.id));
  const actions = new Map<string, ReplyAction>();
  const outcomes = new Map<string, Exclude<ReplyOutcome, "complete">>();
  let clippedReplyId: string | undefined;
  let hasStart = !hasOlderEvents;
  let anchor: string | undefined;
  let lastText: string | undefined;
  let parts: string[] = [];
  let outcome: ReplyOutcome | undefined;
  let active = false;

  const settle = (result: ReplyOutcome | undefined) => {
    if (!result || !anchor) return;
    if (result !== "complete") outcomes.set(anchor, result);
    if (!lastText) return;
    if (hasStart) {
      actions.set(lastText, {
        text: parts.join("\n\n"),
        partial: result !== "complete",
      });
    } else {
      clippedReplyId = lastText;
    }
  };

  const startTurn = (firstEventId?: string) => {
    hasStart = true;
    anchor = firstEventId;
    lastText = undefined;
    parts = [];
    outcome = undefined;
    active = false;
  };

  for (const event of history) {
    if (
      event.source === "user" &&
      isUserMessageEvent(event) &&
      visible.has(event.id)
    ) {
      // A received follow-up can be queued while the current reply is running.
      if (!active || !anchor) {
        settle(outcome ?? "complete");
        startTurn(event.id);
      }
      continue;
    }
    if (
      isConversationStateUpdateEvent(event) &&
      event.key === "execution_status"
    ) {
      active =
        event.value === ExecutionStatus.RUNNING ||
        event.value === ExecutionStatus.WAITING_FOR_CONFIRMATION;
      outcome = executionOutcome(event.value) ?? (active ? undefined : outcome);
      continue;
    }
    if (
      isConversationErrorEvent(event) ||
      Reflect.get(event, "kind") === "InterruptEvent"
    ) {
      outcome = isConversationErrorEvent(event) ? "failed" : "interrupted";
      active = false;
      continue;
    }
    if (!event.id || !visible.has(event.id)) continue;
    if (isStreamingDeltaEvent(event)) {
      active = true;
      continue;
    }
    const finish = isFinishActionEvent(event);
    const text = finish
      ? event.action.message
      : isMessageEvent(event) && event.source === "agent"
        ? parseMessageFromEvent(event)
        : undefined;
    if (text === undefined) {
      anchor = event.id;
    } else {
      const { message } = splitInlineThink(edits.get(event.id) ?? text);
      if (message.trim()) {
        parts.push(message.trim());
        lastText = event.id;
        anchor = event.id;
      }
    }
    if (finish) {
      settle("complete");
      startTurn();
    }
  }

  // Provisional chunks are kept only in the UI list, outside durable history.
  const tail = messages.at(-1);
  const live =
    (tail && isStreamingDeltaEvent(tail)) ||
    currentStatus === ExecutionStatus.RUNNING ||
    currentStatus === ExecutionStatus.WAITING_FOR_CONFIRMATION;
  const tailOutcome = live
    ? undefined
    : (executionOutcome(currentStatus ?? ExecutionStatus.IDLE) ??
      outcome ??
      (active ? undefined : "complete"));
  settle(tailOutcome);
  return { actions, outcomes, clippedReplyId };
}
