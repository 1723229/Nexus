import React, {
  createContext,
  useContext,
  useEffect,
  useLayoutEffect,
  useState,
  useCallback,
  useMemo,
  useRef,
} from "react";
import { ConversationClient } from "@nexus/client/clients";

import { useQueryClient } from "@tanstack/react-query";
import { useWebSocket, WebSocketHookOptions } from "#/hooks/use-websocket";
import { usePageVisibilityReconnect } from "#/hooks/use-page-visibility-reconnect";
import {
  useConnectionErrorGracePeriod,
  type ConnectionRecoveryState,
} from "#/hooks/use-connection-error-grace-period";
import { useEventStore } from "#/stores/use-event-store";
import { useErrorMessageStore } from "#/stores/error-message-store";
import { useOptimisticUserMessageStore } from "#/stores/optimistic-user-message-store";
import { useConversationStateStore } from "#/stores/conversation-state-store";
import { useBrowserStore } from "#/stores/browser-store";
import {
  isAgentServerEvent,
  isUserMessageEvent,
  isActionEvent,
  isConversationStateUpdateEvent,
  isFullStateConversationStateUpdateEvent,
  isAgentStatusConversationStateUpdateEvent,
  isStatsConversationStateUpdateEvent,
  isDisplayableErrorEvent,
  isBrowserObservationEvent,
  isBrowserNavigateActionEvent,
  isSwitchLLMObservationEvent,
  isClassifyAndSwitchLLMObservationEvent,
} from "#/types/agent-server/type-guards";
import {
  asSessionFrame,
  type SessionFrame,
} from "#/types/agent-server/session-frames";
import {
  createStreamingDeltaBatcher,
  StreamingDeltaBatcher,
} from "#/utils/streaming-delta-batcher";
import { ConversationStateUpdateEventStats } from "#/types/agent-server/core/events/conversation-state-event";
import { ExecutionStatus } from "#/types/agent-server/core/base/common";
import type {
  ConversationErrorEvent,
  ServerErrorEvent,
} from "#/types/agent-server/core/events/conversation-state-event";
import { handleActionEventCacheInvalidation } from "#/utils/cache-utils";
import { buildWebSocketUrl } from "#/utils/websocket-url";
import { createSeqCursor, type SeqCursor } from "#/utils/session-seq-cursor";
import type { SendMessageRequest } from "#/api/conversation-service/agent-server-conversation-service.types";
import { getAgentServerClientOptions } from "#/api/agent-server-client-options";
import { RUNTIME_RECOVERY_TIMEOUT_MS } from "#/api/agent-server-config";
import { buildUsageBreakdown } from "#/utils/conversation-metrics";
import { getUnreadableEventFileReason } from "#/utils/unreadable-event-file-error";
import useMetricsStore, { type MetricsState } from "#/stores/metrics-store";
import {
  useConversationHistory,
  getConversationHistoryScope,
} from "#/hooks/query/use-conversation-history";
import { clearConfirmedConversationDraft } from "#/utils/conversation-local-storage";
import {
  recordModelSwitchMessage,
  seedModelSwitchesFromHistory,
  stampActiveLlmProfile,
} from "#/hooks/chat/record-model-switch-message";
import {
  invalidateConversationQueries,
  updateConversationLlmModelInCache,
} from "#/hooks/mutation/conversation-mutation-utils";

export type WebSocketConnectionState =
  "CONNECTING" | "OPEN" | "CLOSED" | "CLOSING";

interface SendMessageResult {
  queued: boolean; // true if message was queued for later delivery, false if sent immediately
}

interface ConversationWebSocketContextType {
  connectionState: WebSocketConnectionState;
  recoveryState: ConnectionRecoveryState;
  recoveryConversationId?: string;
  /**
   * The main connection's own state, unmerged with the planning connection —
   * see `useMainWebSocketStatus`.
   */
  mainConnectionState: WebSocketConnectionState;
  sendMessage: (message: SendMessageRequest) => Promise<SendMessageResult>;
  isLoadingHistory: boolean;
  /** True once the current main socket has finished its initial history replay. */
  isHistoryReady: boolean;
  supportsAcpCompaction?: boolean;
  reconnect: () => void;
  /**
   * True once the main or planning socket has opened at least once for the
   * current conversation. Lets the UI say "Reconnecting" instead of the
   * first-connect "Connecting" — see `getStatusCode`.
   */
  hasConnectedOnce: boolean;
}

const ConversationWebSocketContext = createContext<
  ConversationWebSocketContextType | undefined
>(undefined);

/**
 * Extract the text body of an echoed user `MessageEvent` for matching against
 * the optimistic pending-message queue. The server wraps the original
 * `args.content` string in one or more `TextContent` entries (alongside any
 * `ImageContent` entries for inline images), so concatenating the `text`
 * fields gives us back the exact prompt we sent.
 */
function extractMessageEventText(
  event: import("#/types/agent-server/core/events/message-event").MessageEvent,
): string {
  return event.llm_message.content
    .filter(
      (part): part is { type: "text"; text: string } => part.type === "text",
    )
    .map((part) => part.text)
    .join("");
}

/** The execution status a state update reports, if it reports one. */
const reportedExecutionStatus = (
  event: Parameters<typeof isFullStateConversationStateUpdateEvent>[0],
): ExecutionStatus | null => {
  if (isFullStateConversationStateUpdateEvent(event)) {
    return event.value.execution_status;
  }
  if (isAgentStatusConversationStateUpdateEvent(event)) {
    return event.value;
  }
  return null;
};

/**
 * Follow the execution status through a replay: returns the newest status seen
 * so far, and the status to apply when this frame is the replay boundary
 * (`through_seq`). Runs for every replayed frame, including ones already in
 * the store.
 */
const trackReplayStatus = (
  event: { seq?: number } & Parameters<
    typeof isConversationStateUpdateEvent
  >[0],
  throughSeq: number | null,
  pending: ExecutionStatus | null,
): { pending: ExecutionStatus | null; apply: ExecutionStatus | null } => {
  const newest =
    (isConversationStateUpdateEvent(event)
      ? reportedExecutionStatus(event)
      : null) ?? pending;
  if (event.seq === undefined || event.seq !== throughSeq) {
    return { pending: newest, apply: null };
  }
  return { pending: null, apply: newest };
};

/**
 * Route one frame of `/sockets/session/{id}`.
 *
 * Progress frames (`item_started` / `delta` / `item_aborted`) are applied to
 * the streaming slot here and produce no event. Durable and transient frames
 * are unwrapped and returned for the caller's normal event handling; a durable
 * frame also advances the resume cursor and stamps its `seq` on the event, so
 * the UI can place a slot relative to it.
 */
const routeSessionFrame = (
  raw: unknown,
  batcher: StreamingDeltaBatcher | null,
  /** Report a durable frame's `seq` to this socket's resume cursor. */
  advanceCursor: (seq: number) => void,
  replayThroughSeq: number | null,
  onSync: (throughSeq: number | null) => void,
): { event: unknown; isReplay: boolean; isTransient: boolean } | null => {
  const frame: SessionFrame | null = asSessionFrame(raw);
  if (!frame) {
    return null;
  }

  if (frame.type === "delta") {
    batcher?.enqueue(frame);
    return null;
  }

  // Nothing else may overtake text that was streamed ahead of it.
  batcher?.flush();

  switch (frame.type) {
    case "sync":
      onSync(frame.from_seq == null ? null : (frame.through_seq ?? null));
      return null;
    case "item_started":
      useEventStore.getState().openStreamingSlot(frame);
      return null;
    case "item_aborted":
      // Nothing durable is coming to supersede the provisional text.
      useEventStore.getState().abortStreamingSlot(frame.item_id, frame.attempt);
      return null;
    case "durable":
      advanceCursor(frame.seq);
      return {
        event: { ...frame.event, seq: frame.seq },
        isReplay: replayThroughSeq !== null && frame.seq <= replayThroughSeq,
        isTransient: false,
      };
    case "transient":
      return { event: frame.event, isReplay: false, isTransient: true };
    case "error":
      // The server answers a rejected inbound message with an ErrorFrame and
      // keeps the socket open ("not worth dropping over"), so there is no
      // reconnect and nothing else will ever surface this to the user.
      useErrorMessageStore
        .getState()
        .setErrorMessage(frame.detail, "conversation", frame.code);
      return null;
    default:
      return null;
  }
};

export function ConversationWebSocketProvider({
  children,
  conversationId,
  conversationUrl,
  runtimeUrl = conversationUrl,
  sessionApiKey,
  runtimeManaged = false,
}: {
  children: React.ReactNode;
  conversationId?: string;
  conversationUrl?: string | null;
  runtimeUrl?: string | null;
  sessionApiKey?: string | null;
  runtimeManaged?: boolean;
}) {
  // Separate connection state tracking for each WebSocket
  const [mainConnectionState, setMainConnectionState] =
    useState<WebSocketConnectionState>("CONNECTING");
  // Track if we've ever successfully connected for each connection
  const hasConnectedRefMain = React.useRef(false);
  // Whether the open main socket has delivered any frame yet (see sendMessage).
  const mainServedRef = React.useRef(false);

  const queryClient = useQueryClient();
  const addEvent = useEventStore((state) => state.addEvent);
  const addEvents = useEventStore((state) => state.addEvents);
  const clearEventsForConversation = useEventStore(
    (state) => state.clearEventsForConversation,
  );
  const { setErrorMessage, removeErrorMessage, clearConnectionError } =
    useErrorMessageStore();
  const consumeMatchingPendingMessage = useOptimisticUserMessageStore(
    (state) => state.consumeMatchingPendingMessage,
  );
  const { setExecutionStatus } = useConversationStateStore();
  const resetBrowserStore = useBrowserStore((state) => state.reset);

  // Coalesce streaming deltas to ≤1 store commit/render per frame.
  // Separate batchers keep the main and planning streams from ever merging.
  const mainDeltaBatcherRef = useRef<StreamingDeltaBatcher | null>(null);
  if (mainDeltaBatcherRef.current === null) {
    mainDeltaBatcherRef.current = createStreamingDeltaBatcher((frames) => {
      useEventStore.getState().appendStreamingDeltas(frames);
      // A delta means connectivity recovered — mirror handleNonErrorEvent.
      useErrorMessageStore.getState().clearConnectionError();
    });
  }
  // Resume cursors, one per socket. Started at connect time (see the lazy
  // `queryParams` below) and advanced per durable frame without re-rendering.
  const mainCursorRef = useRef<SeqCursor>(createSeqCursor());
  const mainReplayThroughSeqRef = useRef<number | null>(null);
  // The newest status seen in the replay so far. Applied once the replay
  // reaches its boundary: a run can start after the connect-time snapshot but
  // before `through_seq` is taken (an ACP agent starting its subprocess), and
  // then only the replay knows it is running.
  const mainReplayStatusRef = useRef<ExecutionStatus | null>(null);
  // The server sends its connect-time snapshot (a transient full state taken
  // before `through_seq`) after the replay, so once the replay has set the
  // status, that snapshot is older and must not override it.
  const mainReplayOwnsStatusRef = useRef(false);

  const handleNonErrorEvent = useCallback(() => {
    // A normal event means connectivity recovered: clear a transient connection
    // error, but keep sticky conversation errors (e.g. a wrong API key).
    clearConnectionError();
  }, [clearConnectionError]);

  // Helper function to update metrics from stats event
  const updateMetricsFromStats = useCallback(
    (
      event: ConversationStateUpdateEventStats,
      sourceConversationId: string,
    ) => {
      const usageToMetrics = event.value.usage_to_metrics;
      if (!usageToMetrics) {
        return;
      }

      // usage_to_metrics is keyed by arbitrary LLM usage ids ("default",
      // "condenser", "profile:<name>:<uuid>", …) — combine across all of
      // them, mirroring getCombinedMetrics on the REST path.
      const combined = Object.values(usageToMetrics).reduce<{
        cost: number;
        maxBudgetPerTask: number | null;
        usage: MetricsState["usage"];
      }>(
        (acc, metrics) => {
          acc.cost += metrics.accumulated_cost;
          if (
            acc.maxBudgetPerTask === null &&
            metrics.max_budget_per_task !== null
          ) {
            acc.maxBudgetPerTask = metrics.max_budget_per_task;
          }
          const tokenUsage = metrics.accumulated_token_usage;
          if (tokenUsage) {
            acc.usage = {
              prompt_tokens:
                (acc.usage?.prompt_tokens ?? 0) + tokenUsage.prompt_tokens,
              completion_tokens:
                (acc.usage?.completion_tokens ?? 0) +
                tokenUsage.completion_tokens,
              cache_read_tokens:
                (acc.usage?.cache_read_tokens ?? 0) +
                tokenUsage.cache_read_tokens,
              cache_write_tokens:
                (acc.usage?.cache_write_tokens ?? 0) +
                tokenUsage.cache_write_tokens,
              context_window: Math.max(
                acc.usage?.context_window ?? 0,
                tokenUsage.context_window,
              ),
              per_turn_token: Math.max(
                acc.usage?.per_turn_token ?? 0,
                tokenUsage.per_turn_token,
              ),
            };
          }
          return acc;
        },
        { cost: 0, maxBudgetPerTask: null, usage: null },
      );

      useMetricsStore.getState().setMetrics(
        {
          cost: combined.cost,
          max_budget_per_task: combined.maxBudgetPerTask,
          usage: combined.usage,
          usage_breakdown: buildUsageBreakdown(usageToMetrics),
        },
        sourceConversationId,
      );
    },
    [],
  );

  // Initial REST history load: fetch the most recent events and seed the
  // store. Older events are paginated in via `useLoadOlderEvents` when the
  // user scrolls to the top of the chat. The WebSocket connection waits for
  // this query so it can subscribe with `resend_mode='since'` and avoid
  // re-streaming everything REST already returned.
  const {
    data: preloadedHistory,
    isPending: isPreloadingHistory,
    error: historyError,
  } = useConversationHistory(conversationId);

  // A server that cannot read one of the event files cannot open the
  // conversation, so the socket below would only retry with nothing to show.
  // Say why instead of leaving an empty chat.
  useEffect(() => {
    const reason = getUnreadableEventFileReason(historyError);
    if (reason) {
      useErrorMessageStore.getState().setErrorMessage(reason, "conversation");
    }
  }, [historyError]);

  const historyScope = getConversationHistoryScope();
  const historyConnectionKey = JSON.stringify([
    historyScope,
    conversationId,
    conversationUrl,
    sessionApiKey,
  ]);
  const [reportedCompaction, setReportedCompaction] = useState<{
    connection: string;
    enabled: boolean;
  }>();
  const supportsAcpCompaction =
    reportedCompaction?.connection === historyConnectionKey
      ? reportedCompaction.enabled
      : undefined;
  const [readyHistoryConnectionKey, setReadyHistoryConnectionKey] = useState<
    string | null
  >(null);
  // REST failure releases the socket gate, but does not prove the chat is
  // empty. Readiness belongs to this connection's completed replay instead.
  const isHistoryReady = readyHistoryConnectionKey === historyConnectionKey;
  useEffect(() => {
    // Forget the old connection even if the user switches back before the
    // replacement socket opens and runs its lifecycle callbacks.
    setReadyHistoryConnectionKey(null);
  }, [historyConnectionKey]);
  const visibleHistory = preloadedHistory;

  // Skeleton only on the genuine first load (no cached data yet). On return the
  // cached page is present, so `isPending` is false and we render the
  // last-known discussion immediately while the tail refetch runs in the
  // background — the socket gate below also keys on `isPending`, so that
  // refetch never drops a live socket.
  const isLoadingHistoryMain = !!conversationId && isPreloadingHistory;

  // First-connect cursor from the REST page (see `afterSeq`). Read lazily by
  // the socket's `queryParams`; after the first connect the socket's own
  // cursor takes over.
  const historyAfterSeqRef = useRef<number | null>(null);
  useEffect(() => {
    historyAfterSeqRef.current = preloadedHistory?.afterSeq ?? null;
  }, [preloadedHistory]);

  // Clear the (global, not conversation-scoped) event store when the active
  // conversation changes, BEFORE the preloaded-history effect below re-seeds
  // it. This MUST live here rather than in the route component: a parent's
  // passive effect runs *after* this child's layout effects, so clearing from
  // the route would wipe the freshly seeded history. On a conversation switch
  // the history page is already cached, so `preloadedHistory` is available
  // synchronously — without ordering the clear first, the user's already-echoed
  // message gets seeded then immediately wiped, leaving only the `since`
  // WebSocket resend (the agent's reply). Re-entering the same conversation is
  // a no-op, so the store survives navigating away to Settings and back.
  useLayoutEffect(() => {
    const nextId = conversationId ?? null;
    if (
      useEventStore.getState().loadedConversationId === nextId &&
      useEventStore.getState().loadedConversationScope === historyScope
    ) {
      return;
    }
    // Single atomic action: clears the previous conversation's events and
    // records the new loaded id in one `set`, so no subscriber can observe a
    // half-applied state (events gone but the old id still reported).
    clearEventsForConversation(nextId, historyScope);
    resetBrowserStore();
    // The metrics store is conversation-scoped state too: without a reset the
    // previous conversation's usage/cost keeps rendering in the new
    // conversation's meter until fresh WS stats arrive — and a brand-new
    // conversation sends none, so the stale figure stuck indefinitely.
    useMetricsStore.getState().resetMetrics();
  }, [
    conversationId,
    historyScope,
    clearEventsForConversation,
    resetBrowserStore,
  ]);

  useLayoutEffect(() => {
    if (!visibleHistory) {
      return;
    }
    addEvents(visibleHistory.events, {
      nextPageId: visibleHistory.nextPageId,
      hasMore: visibleHistory.hasMore,
    });

    // A user message that was already persisted reaches us via this REST
    // preload, not over the WebSocket (which subscribes with
    // resend_mode='since' after the latest preloaded timestamp). Consume any
    // matching optimistic "Sending…" bubble here too — mirroring the WS
    // handler — so it doesn't linger as a duplicate of the echo.
    if (conversationId) {
      // Rebuild inline "Switched to" messages from the REST-preloaded history.
      // The live store writers (WS handler / user action) never see preloaded
      // events, so without this past model switches wouldn't render on reload.
      // Read the post-`addEvents` `uiEvents` (actions replaced by observations,
      // Think/Finish observations dropped) — not the raw history — so anchors
      // match the ids the renderer actually mounts.
      seedModelSwitchesFromHistory(
        conversationId,
        useEventStore.getState().uiEvents,
      );

      for (const event of visibleHistory.events) {
        if (isUserMessageEvent(event)) {
          const confirmed = consumeMatchingPendingMessage(
            conversationId,
            extractMessageEventText(event),
            event,
          );
          clearConfirmedConversationDraft(conversationId, confirmed);
        }
      }
    }
  }, [
    visibleHistory,
    addEvents,
    conversationId,
    consumeMatchingPendingMessage,
  ]);

  // Build WebSocket URL from props.
  //
  // We deliberately wait for the FIRST history load (`isPending`: no data for
  // this query key yet) before opening the socket, so the WS subscription can
  // use `resend_mode='since'` with a meaningful `after_timestamp` instead of
  // falling back to `resend_mode='all'`. The gate is intentionally NOT on
  // `isFetching`: background refetches (e.g. the `refetchOnMount` fired when
  // returning to a conversation) must never tear a live socket down — on a
  // flaky link that caused a refetch → teardown → reconnect → refetch loop
  // that kept the conversation stuck at "Connecting" for minutes. Connecting
  // during a background refetch anchors `since` to the cached tail; the
  // overlap with the refetched page is deduped by the event store and the
  // `isDuplicateEvent` guards in the message handlers. A query-key reset
  // (backend swap / new session key) makes `isPending` true again, so a
  // genuine reset still re-gates. If the initial load errors, `isPending`
  // flips false and we fall through to connect with `resend_mode='all'` so
  // the user still sees live events.
  const wsUrl = useMemo(() => {
    if (!conversationId || !conversationUrl) {
      return null;
    }
    if (isPreloadingHistory) {
      return null;
    }
    return buildWebSocketUrl(conversationId, conversationUrl);
  }, [conversationId, conversationUrl, isPreloadingHistory]);

  const connectionState =
    runtimeManaged && !conversationUrl ? "CLOSED" : mainConnectionState;

  // Reset hasConnected flags when the conversation changes.
  useEffect(() => {
    hasConnectedRefMain.current = false;
    // A cursor is a position in one conversation's log; carrying it into the
    // next would skip that conversation's events below it.
    mainCursorRef.current.clear();
  }, [conversationId, historyScope]);

  // Drop buffered deltas on conversation switch/unmount: the store is cleared on
  // switch, so flushing them would leak into the next conversation.
  useEffect(() => {
    const mainBatcher = mainDeltaBatcherRef.current;
    return () => {
      mainBatcher?.reset();
    };
  }, [conversationId]);

  const isLoadingHistory = isLoadingHistoryMain;

  // Separate message handlers for each connection
  const handleMainMessage = useCallback(
    (messageEvent: MessageEvent) => {
      mainServedRef.current = true;
      try {
        const routed = routeSessionFrame(
          JSON.parse(messageEvent.data),
          mainDeltaBatcherRef.current,
          (seq) => {
            const cursor = mainCursorRef.current;
            const previousSeq = cursor.value ?? -1;
            cursor.observe(seq);
            const throughSeq = mainReplayThroughSeqRef.current;
            if (
              throughSeq !== null &&
              previousSeq < throughSeq &&
              (cursor.value ?? -1) >= throughSeq
            ) {
              setReadyHistoryConnectionKey(historyConnectionKey);
            }
          },
          mainReplayThroughSeqRef.current,
          (throughSeq) => {
            mainReplayThroughSeqRef.current = throughSeq;
            mainReplayStatusRef.current = null;
            mainReplayOwnsStatusRef.current = false;
            setReadyHistoryConnectionKey(
              throughSeq === null ||
                (mainCursorRef.current.value ?? -1) >= throughSeq
                ? historyConnectionKey
                : null,
            );
          },
        );
        if (!routed) return;
        const { event, isReplay, isTransient } = routed;

        // History loading for the main conversation is REST-driven now;
        // every durable frame is a new event we add to the store.

        // Use type guard to validate v1 event structure
        if (isAgentServerEvent(event)) {
          // A reconnect replays the backlog from a stale anchor. The store
          // dedups by id, but the side-effects below aren't idempotent, so skip
          // them for replayed events (#1656).
          const isDuplicateEvent = useEventStore
            .getState()
            .eventIds.has(event.id ?? "");
          const switchLLMObservation = isSwitchLLMObservationEvent(event)
            ? event
            : null;
          const classifyAndSwitchLLMObservation =
            isClassifyAndSwitchLLMObservationEvent(event) ? event : null;
          addEvent(event);
          if (isReplay) {
            const replay = trackReplayStatus(
              event,
              mainReplayThroughSeqRef.current,
              mainReplayStatusRef.current,
            );
            mainReplayStatusRef.current = replay.pending;
            if (replay.apply && conversationId) {
              // The replay's newest status is the current one; the connect
              // snapshot that follows it is older.
              setExecutionStatus(conversationId, replay.apply);
              mainReplayOwnsStatusRef.current = true;
            }
          }
          if (isDuplicateEvent) {
            return;
          }

          // Handle displayable error events - show error banner
          // AgentErrorEvent errors are displayed inline in the chat, not as banners
          if (isDisplayableErrorEvent(event)) {
            const errorEvent = event as
              ConversationErrorEvent | ServerErrorEvent;
            const classification =
              "classification" in errorEvent ? errorEvent.classification : null;
            setErrorMessage(
              errorEvent.detail,
              "conversation",
              errorEvent.code,
              classification,
            );
          } else {
            handleNonErrorEvent();
          }

          // Clear optimistic user message when a user message is confirmed.
          // History and live delivery share the same timestamp/identity checks.
          if (isUserMessageEvent(event)) {
            if (conversationId) {
              const confirmed = consumeMatchingPendingMessage(
                conversationId,
                extractMessageEventText(event),
                event,
              );
              clearConfirmedConversationDraft(conversationId, confirmed);
            }
          }

          // Handle cache invalidation for ActionEvent. The main WebSocket only
          // opens when `conversationId` is present (see `wsUrl` below), so it
          // is always defined for events arriving over this socket.
          if (isActionEvent(event) && conversationId) {
            handleActionEventCacheInvalidation(
              event,
              conversationId,
              queryClient,
            );
          }

          if (isConversationStateUpdateEvent(event)) {
            const enabled =
              event.key === "agent_state"
                ? event.value?.acp_can_compact
                : undefined;
            if (!isReplay && typeof enabled === "boolean") {
              setReportedCompaction((previous) =>
                previous?.connection === historyConnectionKey &&
                previous.enabled === enabled
                  ? previous
                  : { connection: historyConnectionKey, enabled },
              );
            }
            const reportedStatus = reportedExecutionStatus(event);
            // A replayed status is applied at the replay boundary instead
            // (trackReplayStatus); a stale connect snapshot is dropped.
            if (reportedStatus && conversationId && !isReplay) {
              if (isTransient && mainReplayOwnsStatusRef.current) {
                mainReplayOwnsStatusRef.current = false;
              } else {
                setExecutionStatus(conversationId, reportedStatus);
              }
            }
            if (isStatsConversationStateUpdateEvent(event) && conversationId) {
              updateMetricsFromStats(event, conversationId);
            }
          }

          // Handle BrowserObservation events - update browser store with screenshot
          if (isBrowserObservationEvent(event)) {
            const { screenshot_data: screenshotData } = event.observation;
            if (screenshotData) {
              const screenshotSrc = screenshotData.startsWith("data:")
                ? screenshotData
                : `data:image/png;base64,${screenshotData}`;
              useBrowserStore.getState().setScreenshotSrc(screenshotSrc);
            }
          }

          // Handle BrowserNavigateAction events - update browser store with URL
          if (isBrowserNavigateActionEvent(event)) {
            useBrowserStore.getState().setUrl(event.action.url);
          }

          if (
            conversationId &&
            switchLLMObservation &&
            !switchLLMObservation.observation.is_error
          ) {
            recordModelSwitchMessage(
              conversationId,
              switchLLMObservation.observation.profile_name,
              undefined,
              {
                id: `history-switch:${switchLLMObservation.id}`,
                initiator: "agent",
                reason: switchLLMObservation.observation.reason,
              },
            );

            // Use the observation timestamp so replaying it will not overwrite the profile stamp.
            stampActiveLlmProfile(
              conversationId,
              switchLLMObservation.observation.profile_name,
              switchLLMObservation.timestamp,
            );

            if (switchLLMObservation.observation.active_model) {
              updateConversationLlmModelInCache(
                queryClient,
                conversationId,
                switchLLMObservation.observation.active_model,
              );
            }

            invalidateConversationQueries(queryClient, conversationId);
          }

          // Router-driven model switch (Router/meta-profile classifier).
          // Same UI semantics as SwitchLLMObservation: update the combobox,
          // stamp the active profile, record the inline "Switched to"
          // message. Per the SDK wire contract, `model` is the saved LLM
          // profile name that was activated and `active_model` is the
          // underlying model string — so the profile stamp and inline
          // message use `model` (mirroring SwitchLLMObservation.profile_name),
          // while the combobox cache update uses `active_model`.
          if (
            conversationId &&
            classifyAndSwitchLLMObservation &&
            !classifyAndSwitchLLMObservation.observation.is_error &&
            classifyAndSwitchLLMObservation.observation.model
          ) {
            const profileName =
              classifyAndSwitchLLMObservation.observation.model;

            recordModelSwitchMessage(conversationId, profileName, undefined, {
              id: `history-classify-switch:${classifyAndSwitchLLMObservation.id}`,
              initiator: "router",
              reason: classifyAndSwitchLLMObservation.observation.chosen_class,
            });

            stampActiveLlmProfile(
              conversationId,
              profileName,
              classifyAndSwitchLLMObservation.timestamp,
            );

            if (classifyAndSwitchLLMObservation.observation.active_model) {
              updateConversationLlmModelInCache(
                queryClient,
                conversationId,
                classifyAndSwitchLLMObservation.observation.active_model,
              );
            }

            invalidateConversationQueries(queryClient, conversationId);
          }
        }
      } catch (error) {
        console.warn("Failed to parse WebSocket message as JSON:", error);
      }
    },
    [
      addEvent,
      setErrorMessage,
      consumeMatchingPendingMessage,
      queryClient,
      conversationId,
      historyConnectionKey,
      setExecutionStatus,
      updateMetricsFromStats,
      handleNonErrorEvent,
    ],
  );

  const mainConnectionError = useConnectionErrorGracePeriod(wsUrl);

  // Separate WebSocket options for main connection
  const mainWebsocketOptions: WebSocketHookOptions = useMemo(() => {
    // `after_seq` replaces the legacy resend_mode/after_timestamp pair, which
    // compared naive local timestamps. Resolved lazily so a reconnect resumes
    // from the newest `seq` this socket actually saw rather than from a value
    // captured at render. The first connect has no cursor and asks for the
    // whole log (`-1`); the REST preload (`useConversationHistory`) still
    // renders instantly and the event store dedupes the overlap by id.
    const queryParams = () => {
      const cursor = mainCursorRef.current;
      cursor.start(cursor.value ?? historyAfterSeqRef.current ?? -1);
      return { after_seq: String(cursor.value) };
    };

    return {
      queryParams,
      sessionApiKey,
      connectionKey: historyConnectionKey,
      reconnect: { enabled: true },
      onOpen: () => {
        mainServedRef.current = false;
        mainReplayThroughSeqRef.current = null;
        setReadyHistoryConnectionKey(null);
        mainConnectionError.cancel();
        setMainConnectionState("OPEN");
        hasConnectedRefMain.current = true; // Mark that we've successfully connected
        clearConnectionError(); // Clear a previous connection error; keep sticky conversation errors
        // Progress frames are never replayed, so any slot left open across the
        // gap can never be retired. Discard and wait: the durable message is
        // coming on the cursor regardless.
        mainDeltaBatcherRef.current?.reset();
        useEventStore.getState().clearStreamingSlots();
      },
      onClose: () => {
        mainServedRef.current = false;
        setReadyHistoryConnectionKey(null);
        setMainConnectionState("CLOSED");
        mainDeltaBatcherRef.current?.reset();
        useEventStore.getState().clearStreamingSlots();
        if (runtimeManaged && conversationId)
          void queryClient.invalidateQueries({
            queryKey: ["user", "conversation", conversationId],
          });
      },
      onError: () => {
        setReadyHistoryConnectionKey(null);
        setMainConnectionState("CLOSED");
        mainConnectionError.report();
      },
      onMessage: handleMainMessage,
    };
  }, [
    handleMainMessage,
    mainConnectionError,
    clearConnectionError,
    sessionApiKey,
    historyConnectionKey,
    runtimeManaged,
    conversationId,
    queryClient,
  ]);

  // Only attempt WebSocket connection when we have a valid URL
  // This prevents connection attempts during task polling phase
  const websocketUrl = wsUrl;
  const {
    socket: mainSocket,
    reconnect: reconnectMain,
    disconnect: disconnectMain,
  } = useWebSocket(websocketUrl || "", mainWebsocketOptions);

  const reconnect = useCallback(() => {
    removeErrorMessage();
    mainConnectionError.cancel();
    reconnectMain();
  }, [reconnectMain, removeErrorMessage, mainConnectionError]);

  // Mobile browsers freeze and discard backgrounded tabs: close cleanly on the way out and reconnect on the way back.
  const disconnectForBackground = useCallback(() => {
    disconnectMain();
  }, [disconnectMain]);

  const reconnectStaleOnForeground = useCallback(() => {
    clearConnectionError();
    if (websocketUrl && mainConnectionState !== "OPEN") {
      reconnectMain();
    }
  }, [websocketUrl, mainConnectionState, reconnectMain, clearConnectionError]);

  usePageVisibilityReconnect({
    enabled: !!websocketUrl,
    disconnect: disconnectForBackground,
    reconnectIfStale: reconnectStaleOnForeground,
  });

  // A sandbox may take longer to restore than the current socket or page lives.
  const [submittedOn, setSubmittedOn] = useState<string | null>(null);
  useEffect(() => {
    if (submittedOn === null) return;
    setSubmittedOn(null);
    if (
      submittedOn === historyConnectionKey &&
      websocketUrl &&
      document.visibilityState !== "hidden" &&
      mainSocket?.readyState !== WebSocket.OPEN &&
      mainSocket?.readyState !== WebSocket.CONNECTING
    ) {
      reconnectMain();
    }
  }, [
    submittedOn,
    historyConnectionKey,
    websocketUrl,
    mainSocket,
    reconnectMain,
  ]);

  const sendMessage = useCallback(
    async (message: SendMessageRequest): Promise<SendMessageResult> => {
      // An open socket the server has not served yet may never read what we send,
      // so until the first frame arrives deliver over HTTP like a closed socket.
      // A previously served socket may also outlive a managed sandbox. The
      // gateway acknowledges the HTTP write after restoring it if needed.
      if (
        runtimeManaged ||
        message.client_message_id ||
        mainSocket?.readyState !== WebSocket.OPEN ||
        !mainServedRef.current
      ) {
        if (!conversationId) {
          const error = new Error("No conversation ID available");
          setErrorMessage(error.message);
          throw error;
        }

        try {
          await new ConversationClient(
            getAgentServerClientOptions({
              conversationUrl: runtimeUrl,
              sessionApiKey,
              ...(runtimeManaged
                ? { timeout: RUNTIME_RECOVERY_TIMEOUT_MS }
                : {}),
            }),
          ).sendEvent(
            conversationId,
            { ...message, role: "user" },
            { run: true },
          );
          if (runtimeManaged) {
            invalidateConversationQueries(queryClient, conversationId);
            if (conversationUrl) setSubmittedOn(historyConnectionKey);
          }
          return { queued: true };
        } catch (error) {
          const errorMessage =
            error instanceof Error
              ? error.message
              : "Failed to queue message for delivery";
          setErrorMessage(errorMessage);
          throw error;
        }
      }

      try {
        mainSocket.send(JSON.stringify({ ...message, run: true }));
        return { queued: false };
      } catch (error) {
        const errorMessage =
          error instanceof Error ? error.message : "Failed to send message";
        setErrorMessage(errorMessage);
        throw error;
      }
    },
    [
      mainSocket,
      runtimeManaged,
      historyConnectionKey,
      setErrorMessage,
      conversationId,
      conversationUrl,
      runtimeUrl,
      queryClient,
      sessionApiKey,
    ],
  );

  // Track main socket state changes
  useEffect(() => {
    // Only process socket updates if we have a valid URL and socket
    if (mainSocket && wsUrl) {
      // Update state based on socket readyState
      const updateState = () => {
        switch (mainSocket.readyState) {
          case WebSocket.CONNECTING:
            setMainConnectionState("CONNECTING");
            break;
          case WebSocket.OPEN:
            setMainConnectionState("OPEN");
            break;
          case WebSocket.CLOSING:
            setMainConnectionState("CLOSING");
            break;
          case WebSocket.CLOSED:
            setMainConnectionState("CLOSED");
            break;
          default:
            setMainConnectionState("CLOSED");
            break;
        }
      };

      updateState();
    }
  }, [mainSocket, wsUrl]);

  const recoveryConversationId = conversationId;
  const recoveryState = mainConnectionError.state;

  const contextValue = useMemo(
    () => ({
      connectionState,
      recoveryState,
      recoveryConversationId,
      mainConnectionState,
      sendMessage,
      isLoadingHistory,
      isHistoryReady,
      supportsAcpCompaction,
      reconnect,
      hasConnectedOnce: hasConnectedRefMain.current,
    }),
    [
      connectionState,
      recoveryState,
      recoveryConversationId,
      mainConnectionState,
      sendMessage,
      isLoadingHistory,
      isHistoryReady,
      supportsAcpCompaction,
      reconnect,
    ],
  );

  return (
    <ConversationWebSocketContext.Provider value={contextValue}>
      {children}
    </ConversationWebSocketContext.Provider>
  );
}

export const useConversationWebSocket =
  (): ConversationWebSocketContextType | null => {
    const context = useContext(ConversationWebSocketContext);
    // Return null instead of throwing when not in provider
    // This allows the hook to be called conditionally based on conversation version
    return context || null;
  };
