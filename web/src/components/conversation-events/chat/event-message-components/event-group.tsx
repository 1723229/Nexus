import type { SessionActivity } from "#/stores/session-activity-store";
import {
  sessionActivityTitle,
  sessionActivityLiveTitle,
} from "./session-activity";
import React from "react";
import { StyledTooltip } from "#/components/shared/buttons/styled-tooltip";
import { SuccessIndicator } from "#/components/features/chat/success-indicator";
import { getToolEventResult } from "../event-content-helpers/get-observation-result";
import { getACPToolResource } from "../event-content-helpers/get-acp-tool-call-content";
import { formatEventTimestamp } from "#/utils/format-event-timestamp";
import { useTranslation } from "react-i18next";
import { LoaderCircle } from "lucide-react";
import { DelayedActivity } from "#/components/features/chat/delayed-activity";
import { ActionEvent, AgentEvent } from "#/types/agent-server/core";
import {
  isActionEvent,
  isACPToolCallEvent,
  isAgentErrorEvent,
  isObservationEvent,
  isUserRejectObservation,
} from "#/types/agent-server/type-guards";
import { I18nKey } from "#/i18n/declaration";
import {
  getEventGroupSummaryParts,
  getSingleToolEvent,
} from "./event-group-summary";
import { DisclosureCaret } from "#/components/shared/disclosure-caret";
import { getEventContent } from "../event-content-helpers/get-event-content";
import { IsInEventGroupContext } from "../../../features/chat/is-in-event-group-context";
import { PathInteractiveContext } from "../../../features/chat/path-component";
import { buildActionById } from "../event-thought-helpers";

interface EventGroupProps {
  /** The events represented by this group. Used to compute the summary. */
  events: AgentEvent[];
  session?: SessionActivity;
  hasReasoning?: boolean;
  /**
   * Full event history. Used to resolve the action behind each observation so
   * the summary counts it as the right kind of step. Falls back to `events`
   * when omitted.
   */
  allEvents?: AgentEvent[];
  /** Reuse the message list's history index across every visible group. */
  actionById?: ReadonlyMap<string, ActionEvent>;
  /**
   * `true` while this group is the last item of the chat and the agent is
   * running. The header then shows live status instead of the summary.
   */
  isLive?: boolean;
  awaitingConfirmation?: boolean;
  /**
   * Open state kept by the message list, so the group stays open when it
   * remounts. Falls back to local state when omitted.
   */
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  /** The fully-rendered event messages to show when the group is expanded. */
  children: React.ReactNode;
}

/**
 * Collapsible container that wraps a run of consecutive agent action/observation
 * events into a single summary card.
 *
 * The collapsed header shows the current tool when it is executing and a
 * compact record once there are several steps.
 *
 * Expanded: one tool reveals its details directly; multiple tools keep their
 * individual disclosures in a bordered list.
 */
export function EventGroup({
  events,
  session,
  hasReasoning = false,
  allEvents,
  actionById,
  isLive = false,
  awaitingConfirmation = false,
  open,
  onOpenChange,
  children,
}: EventGroupProps) {
  const { t, i18n } = useTranslation("nexus");
  const [localExpanded, setLocalExpanded] = React.useState(false);
  const expanded = open ?? localExpanded;
  const toggleExpanded = () =>
    onOpenChange ? onOpenChange(!expanded) : setLocalExpanded(!expanded);
  const contentId = React.useId();
  const buttonId = `${contentId}-toggle`;
  const summaryId = `${contentId}-summary`;
  const lookupSource = allEvents ?? events;
  const resolvedActions = React.useMemo(
    () => actionById ?? buildActionById(lookupSource),
    [actionById, lookupSource],
  );

  if (events.length === 0 && !session && !hasReasoning) {
    return null;
  }

  const parts = getEventGroupSummaryParts(
    events,
    lookupSource,
    resolvedActions,
  );
  const hasTools = parts.length > 0;
  const count = parts.reduce((total, part) => total + part.count, 0);
  let summary: React.ReactNode =
    count > 0
      ? t(I18nKey.REPLY$ACTIVITY_COUNT, { count })
      : t(session ? sessionActivityTitle(session) : I18nKey.THINKING$TITLE);

  const singleTool = getSingleToolEvent(events);
  if (
    singleTool &&
    !(
      isACPToolCallEvent(singleTool) &&
      getACPToolResource(singleTool)?.kind === "discovery"
    )
  ) {
    const actionId =
      isObservationEvent(singleTool) || isUserRejectObservation(singleTool)
        ? singleTool.action_id
        : undefined;
    const action = actionId ? resolvedActions.get(actionId) : undefined;
    summary = (
      <PathInteractiveContext.Provider value={false}>
        {getEventContent(singleTool, action).title}
      </PathInteractiveContext.Provider>
    );
  }

  let running: AgentEvent | undefined;
  if (isLive || awaitingConfirmation) {
    // An action still in the UI events is in flight, unless an AgentErrorEvent
    // resolved it (that event renders on its own and never replaces it).
    const erroredToolCallIds = new Set(
      lookupSource.filter(isAgentErrorEvent).map((e) => e.tool_call_id),
    );
    running = events.find(
      (event) =>
        (isActionEvent(event) && !erroredToolCallIds.has(event.tool_call_id)) ||
        (isACPToolCallEvent(event) &&
          !event.is_error &&
          (event.status === "pending" || event.status === "in_progress")),
    );
    if (awaitingConfirmation && running) {
      const title = isACPToolCallEvent(running)
        ? running.tool_kind === "execute"
          ? t(I18nKey.COMMON$TERMINAL)
          : running.title
        : "";
      summary = (
        <>
          {t(I18nKey.REPLY$WAITING_CONFIRMATION)}
          {title && ` · ${title}`}
        </>
      );
    } else if (running) {
      summary = (
        <PathInteractiveContext.Provider value={false}>
          {getEventContent(running).title}
        </PathInteractiveContext.Provider>
      );
    }
  }

  if (session && session.phase !== "complete")
    summary = t(sessionActivityLiveTitle(session));
  const timestampLabel = formatEventTimestamp(
    singleTool?.timestamp,
    i18n?.language,
  );
  const result = singleTool
    ? getToolEventResult(singleTool)
    : events
        .map(getToolEventResult)
        .find((status) => status === "error" || status === "timeout");
  const busy =
    session?.phase === "pending" ||
    session?.phase === "connecting" ||
    (!awaitingConfirmation && isLive && !!running);
  const betweenSteps =
    isLive &&
    !busy &&
    !awaitingConfirmation &&
    (!session || session.phase === "complete");

  return (
    // Agent text carries a large top margin for paragraph spacing; trim it
    // when the text follows a group so the group sits evenly between them.
    <div
      className="mt-2 w-full py-1 text-sm [&+article]:mt-2"
      data-testid="event-group"
      data-has-tools={hasTools}
    >
      <span
        className="sr-only"
        role="status"
        aria-live="polite"
        aria-atomic="true"
      >
        {busy ? summary : null}
      </span>
      <StyledTooltip
        content={<time dateTime={singleTool?.timestamp}>{timestampLabel}</time>}
        placement="top"
        isDisabled={!timestampLabel}
      >
        <button
          id={buttonId}
          type="button"
          onClick={toggleExpanded}
          aria-controls={contentId}
          aria-describedby={summaryId}
          aria-expanded={expanded}
          aria-label={
            expanded
              ? t(I18nKey.EVENT_GROUP$COLLAPSE)
              : t(I18nKey.EVENT_GROUP$EXPAND)
          }
          data-testid="event-group-toggle"
          className="flex min-h-6 max-w-full cursor-pointer items-center gap-2 text-start text-muted hover:text-contrast focus-visible:outline-2 focus-visible:outline-focus [@media(pointer:coarse)]:min-h-11"
        >
          <span id={summaryId} className="min-w-0 truncate">
            {summary}
          </span>
          {result && <SuccessIndicator status={result} />}
          {singleTool && isUserRejectObservation(singleTool) && (
            <span
              data-testid="rejected-indicator"
              className="shrink-0 text-danger"
            >
              {t(I18nKey.EVENT$REJECTED)}
            </span>
          )}
          {busy && (
            <LoaderCircle
              data-testid="spinner-icon"
              className="h-3.5 w-3.5 flex-shrink-0 animate-spin text-muted motion-reduce:animate-none"
            />
          )}
          <DisclosureCaret open={expanded} />
        </button>
      </StyledTooltip>

      {expanded && (
        <div
          id={contentId}
          role="region"
          aria-labelledby={buttonId}
          className="mt-1.5 flex flex-col divide-y divide-border-subtle/50 rounded-lg border border-border-subtle/50 [&>*]:px-3"
          data-testid="event-group-content"
        >
          <IsInEventGroupContext.Provider value>
            {children}
          </IsInEventGroupContext.Provider>
        </div>
      )}
      {betweenSteps && (
        <DelayedActivity
          label={t(I18nKey.REPLY$GENERATING)}
          testId="live-thinking"
        />
      )}
    </div>
  );
}
