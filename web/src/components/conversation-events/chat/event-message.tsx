import React from "react";
import {
  AgentEvent,
  MessageEvent,
  ActionEvent,
} from "#/types/agent-server/core";
import { ThinkAction } from "#/types/agent-server/core/base/action";
import {
  isActionEvent,
  isFinishActionEvent,
  isObservationEvent,
  isUserRejectObservation,
  isAgentErrorEvent,
  isUserMessageEvent,
  isPlanningFileEditorObservationEvent,
  isHookExecutionEvent,
  isACPToolCallEvent,
  isStreamingDeltaEvent,
  isMessageEvent,
} from "#/types/agent-server/type-guards";
import { ChatMessage } from "#/components/features/chat/chat-message";
import { ErrorEventMessage } from "./event-message-components/error-event-message";
import { UserAssistantEventMessage } from "./event-message-components/user-assistant-event-message";
import { FinishEventMessage } from "./event-message-components/finish-event-message";
import { GenericEventMessageWrapper } from "./event-message-components/generic-event-message-wrapper";
import { ThoughtEventMessage } from "./event-message-components/thought-event-message";
import { CollapsibleThinking } from "./event-message-components/collapsible-thinking";
import { HookExecutionEventMessage } from "./event-message-components/hook-execution-event-message";
import { CorrectiveNudgeMessage } from "./event-message-components/corrective-nudge-message";
import {
  createSkillReadyEvent,
  shouldShowSkillReadyEvent,
} from "./event-content-helpers/create-skill-ready-event";
import { parseMessageFromEvent } from "./event-content-helpers/parse-message-from-event";
import { isCorrectiveNudge } from "./event-content-helpers/should-render-event";
import { getReasoningContent, splitInlineThink } from "./event-thought-helpers";
import { useStreamedText } from "#/hooks/use-streamed-text";

interface EventMessageProps {
  event: AgentEvent;
  /**
   * The action paired with an observation. null means the caller performed
   * the lookup and found no action.
   */
  correspondingAction?: ActionEvent | null;
  isLastMessage: boolean;
  isInLast10Actions: boolean;
  replyText?: string;
  replyPartial?: boolean;
  /**
   * When true, do not render the inline `ThoughtEventMessage` for action /
   * observation events. The caller is expected to render the thought
   * separately (e.g. via a hoisted "thought" rendered item) so the message
   * pane and the in-group rendering don't double up on the same content.
   * Has no effect on `ThinkAction`, whose thought IS its action body.
   */
  suppressThought?: boolean;
  suppressReasoning?: boolean;
  canBranch?: boolean;
}

interface CommonProps {
  isLastMessage: boolean;
  isInLast10Actions: boolean;
}

/**
 * Renders a user message with its corresponding Skill Ready event.
 */
const renderUserMessageWithSkillReady = (
  messageEvent: MessageEvent,
  commonProps: CommonProps,
  isLastMessage: boolean,
  canBranch: boolean,
): React.ReactElement => {
  try {
    const skillReadyEvent = createSkillReadyEvent(messageEvent);
    return (
      <>
        <UserAssistantEventMessage
          event={messageEvent}
          isLastMessage={false}
          canBranch={canBranch}
        />
        <GenericEventMessageWrapper
          event={skillReadyEvent}
          isLastMessage={isLastMessage}
        />
      </>
    );
  } catch (error) {
    // If skill ready event creation fails, just render the user message
    return (
      <UserAssistantEventMessage
        event={messageEvent}
        isLastMessage={isLastMessage}
        canBranch={canBranch}
      />
    );
  }
};

function EventMessageComponent({
  event,
  correspondingAction: suppliedCorrespondingAction,
  isLastMessage,
  isInLast10Actions,
  replyText,
  replyPartial,
  suppressThought = false,
  suppressReasoning = false,
  canBranch = true,
}: EventMessageProps) {
  // Smooth live deltas, then show the complete durable reply immediately.
  const finishedReply =
    isMessageEvent(event) && event.source === "agent"
      ? parseMessageFromEvent(event)
      : "";
  const streamedContent = useStreamedText(
    isStreamingDeltaEvent(event) ? (event.content ?? "") : finishedReply,
    isStreamingDeltaEvent(event),
  );

  // Common props for components that need them
  const commonProps = {
    isLastMessage,
    isInLast10Actions,
  };

  // Agent error events
  if (isAgentErrorEvent(event)) {
    return <ErrorEventMessage event={event} {...commonProps} />;
  }

  // Hook execution events
  if (isHookExecutionEvent(event)) {
    return <HookExecutionEventMessage event={event} />;
  }

  // ACP sub-agent tool call events (Claude Code, Codex, Gemini CLI, …)
  // render through the same generic wrapper used for observation events so
  // the card shape, success indicator and markdown rendering all match.
  if (isACPToolCallEvent(event)) {
    return (
      <GenericEventMessageWrapper event={event} isLastMessage={isLastMessage} />
    );
  }

  const renderStreamingReply = (reasoning: string) => {
    // Route an inline <think> block to the thinking section, not the bubble.
    const { reasoning: inlineThink, message } = splitInlineThink(
      streamedContent,
      { streaming: true },
    );
    const reasoningContent = [reasoning, inlineThink]
      .filter(Boolean)
      .join("\n\n");
    return (
      <>
        {!suppressReasoning && reasoningContent && (
          <CollapsibleThinking
            content={reasoningContent}
            expansionId={`reasoning-${event.id}`}
          />
        )}
        {message && (
          <ChatMessage
            type="agent"
            message={message}
            timestamp={event.timestamp}
            isStreaming
          />
        )}
      </>
    );
  };

  if (isStreamingDeltaEvent(event)) {
    return renderStreamingReply(event.reasoning_content ?? "");
  }

  // Finish actions
  if (isFinishActionEvent(event)) {
    return (
      <FinishEventMessage
        event={event}
        replyText={replyText}
        replyPartial={replyPartial}
        {...commonProps}
      />
    );
  }

  // ThinkAction - render the thought inside a collapsible section so it
  // doesn't dominate the chat, especially when the thinking language
  // (usually English) differs from the conversation language.
  if (isActionEvent(event) && event.action.kind === "ThinkAction") {
    const thinkAction = event as ActionEvent<ThinkAction>;
    return (
      <CollapsibleThinking
        content={thinkAction.action.thought}
        expansionId={`reasoning-${thinkAction.id}`}
      />
    );
  }

  // Action events - render thought + action (will be replaced by thought + observation)
  if (isActionEvent(event)) {
    const reasoningContent = getReasoningContent(event);
    return (
      <>
        {!suppressThought && <ThoughtEventMessage event={event} />}
        <GenericEventMessageWrapper
          event={event}
          isLastMessage={isLastMessage}
          reasoning={suppressReasoning ? "" : reasoningContent}
        />
      </>
    );
  }

  // Observation events - find the corresponding action and render thought + observation
  if (isObservationEvent(event)) {
    // Plan-file edits are not rendered: Nexus has no planner.
    if (isPlanningFileEditorObservationEvent(event)) {
      return null;
    }

    // The action that this observation is responding to
    const correspondingAction = suppliedCorrespondingAction ?? undefined;

    // Skip ThoughtEventMessage for ThinkAction (thought IS the action)
    const shouldShowThought =
      !suppressThought &&
      correspondingAction &&
      isActionEvent(correspondingAction) &&
      correspondingAction.action.kind !== "ThinkAction";

    const reasoningContent =
      correspondingAction && isActionEvent(correspondingAction)
        ? getReasoningContent(correspondingAction)
        : "";

    return (
      <>
        {shouldShowThought && (
          <ThoughtEventMessage event={correspondingAction} />
        )}
        <GenericEventMessageWrapper
          event={event}
          isLastMessage={isLastMessage}
          reasoning={suppressReasoning ? "" : reasoningContent}
          correspondingAction={
            correspondingAction && isActionEvent(correspondingAction)
              ? correspondingAction
              : undefined
          }
        />
      </>
    );
  }

  // Rejected actions - render thought + the rejected action
  if (isUserRejectObservation(event)) {
    const correspondingAction = suppliedCorrespondingAction ?? undefined;
    const reasoningContent = correspondingAction
      ? getReasoningContent(correspondingAction)
      : "";

    return (
      <>
        {!suppressThought && correspondingAction && (
          <ThoughtEventMessage event={correspondingAction} />
        )}
        <GenericEventMessageWrapper
          event={event}
          isLastMessage={isLastMessage}
          reasoning={suppressReasoning ? "" : reasoningContent}
          correspondingAction={correspondingAction}
        />
      </>
    );
  }

  // Message events (user and assistant messages)
  if (!isActionEvent(event) && !isObservationEvent(event)) {
    const messageEvent = event as MessageEvent;

    if (isCorrectiveNudge(messageEvent)) {
      return <CorrectiveNudgeMessage event={messageEvent} />;
    }

    // Check if this is a user message that should display a Skill Ready event
    if (isUserMessageEvent(event) && shouldShowSkillReadyEvent(messageEvent)) {
      return renderUserMessageWithSkillReady(
        messageEvent,
        commonProps,
        isLastMessage,
        canBranch,
      );
    }

    // Render normal message event (user or assistant)
    return (
      <UserAssistantEventMessage
        event={messageEvent}
        replyText={replyText}
        replyPartial={replyPartial}
        suppressReasoning={suppressReasoning}
        canBranch={canBranch}
        {...commonProps}
        isLastMessage={isLastMessage}
      />
    );
  }

  // Generic fallback for all other events
  return (
    <GenericEventMessageWrapper event={event} isLastMessage={isLastMessage} />
  );
}

// Messages passes stable event-specific lookup results, so an appended tail
// can update only the wrappers whose event or positional state really changed.
// Context and store subscriptions inside this component still bypass memo.
export const EventMessage = React.memo(EventMessageComponent);
EventMessage.displayName = "EventMessage";
