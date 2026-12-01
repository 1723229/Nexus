import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ArrowUpRight, X } from 'lucide-react';
import { cn, Button, useLocalize, useFocusTrap, ControlCombobox } from '@librechat/client';
import type { ParentSubagentTaskSummary } from 'librechat-data-provider';
import type { OptionWithIcon } from '@librechat/client';
import type { ReactNode } from 'react';
import type { ActiveSubagentPanel } from '../../react/subagents/state';
import {
  adaptDurableThreadActivity,
  adaptLivePersistedActivity,
  mergeChildConversationTurns,
  adaptDurableThreadConversation,
  retainBoundedMovingWindowTurns,
} from '../../react/subagents/adapters';
import {
  agentAuthor,
  useParentAuthor,
  resolveChildAgent,
  readableSubagentType,
  resolveSubagentAuthor,
  isSelfSpawn as isSelfSpawnType,
} from '../../react/subagents/author';
import {
  ACTIVE_THREAD_REFRESH_MS,
  subagentThreadHasTaskEvidence,
} from '../../react/subagents/thread';
import { useSubagentPanelState, useSubagentPanelActions } from '../../react/subagents/surface';
import { SubagentActivity, SubagentActivityScrollSurface } from './transcript';
import { eventSubagentSelection } from '../../react/subagents/eventSelection';
import { resolveSubagentAgentId } from '../../react/subagents/identity';
import { TaskContentScopeContext } from '../../react/subagents/scope';
import { useParentSubagents } from '../../react/subagents/parents';
import { getSubagentPrompt } from '../../react/subagents/prompt';
import { useSubagentsHost } from '../../react/subagents/host';
import { subagentProgressKey } from '../../core/stream/state';
import { useMessagePartsHost } from '../../react/host';
import SubagentConversation from './conversation';

const EVENT_TASK_PAGE_SIZE = 3;
export default function SubagentThreadPanel({
  selection,
}: {
  selection: ActiveSubagentPanel;
}): ReactNode {
  /** The shell carries the deployment's answer, so this surface lays out once,
   *  like the composer beside it. */
  const host = useSubagentsHost();
  const { loadThread } = host;
  const { renderAgentAvatar } = useMessagePartsHost();
  const localize = useLocalize();
  const panelStore = useSubagentPanelState();
  const panelActions = useSubagentPanelActions();
  const focusRequest = panelStore.useFocusRequest();
  const navigation = host.useNavigation();
  const panelRef = useRef<HTMLDivElement>(null);
  const returnFocusRef = useRef<HTMLElement | null>(null);
  const isMobile = host.useSheetLayout();
  const [actorPickerOpen, setActorPickerOpen] = useState(false);
  const setSelection = useCallback(
    (next: ActiveSubagentPanel | null) => panelActions?.update(next),
    [panelActions],
  );
  const resetSelection = useCallback(() => setSelection(null), [setSelection]);
  const agentsMap = host.useAgentsMap();
  const { byMessageId, byThreadId, refresh } = useParentSubagents();
  const progress = panelStore.useProgress(
    subagentProgressKey(
      selection.parentMessageId,
      selection.event?.progressKey ?? selection.toolCallId,
      selection.partIndex,
    ),
  );
  const parentAuthor = useParentAuthor(
    selection.parentConversationId,
    selection.parentMessageId,
    localize('com_ui_subagent_parent_agent'),
    selection.toolCallId,
    selection.partIndex,
    selection.durable?.threadId,
  );
  const threadId = selection.durable?.threadId ?? '';
  const taskId = selection.durable?.taskId ?? '';
  const receiptScope = useMemo(
    () =>
      selection.host === 'conversation' && threadId !== '' && taskId !== ''
        ? { parentConversationId: selection.parentConversationId, threadId, taskId }
        : null,
    [selection.host, selection.parentConversationId, threadId, taskId],
  );
  const eventSummary = selection.event == null ? undefined : byThreadId.get(threadId);
  const eventTaskCount = eventSummary?.tasks.length ?? 0;
  const [eventTaskWindow, setEventTaskWindow] = useState(() => ({
    threadId,
    count: EVENT_TASK_PAGE_SIZE,
    taskCount: eventSummary == null ? null : eventTaskCount,
  }));
  useEffect(() => {
    setEventTaskWindow((current) => {
      if (current.threadId !== threadId || current.taskCount == null) {
        return { threadId, count: EVENT_TASK_PAGE_SIZE, taskCount: eventTaskCount };
      }
      const appended = Math.max(0, eventTaskCount - current.taskCount);
      return {
        threadId,
        count: Math.min(eventTaskCount, current.count + appended),
        taskCount: eventTaskCount,
      };
    });
  }, [eventTaskCount, threadId]);
  const visibleEventTaskCount = Math.min(
    eventTaskCount,
    eventTaskWindow.threadId === threadId ? eventTaskWindow.count : EVENT_TASK_PAGE_SIZE,
  );
  const visibleEventTasks = useMemo(
    () => (eventSummary?.tasks ?? []).slice(0, visibleEventTaskCount).reverse(),
    [eventSummary?.tasks, visibleEventTaskCount],
  );
  const hasEarlierRetainedTasks = visibleEventTaskCount < eventTaskCount;
  const eventTaskRunning =
    eventSummary?.tasks.find((task) => task.taskId === taskId)?.status === 'running';
  const eventSiblings = useMemo(() => {
    if (selection.event == null) return [];
    const seen = new Set<string>();
    return (selection.event.siblingParentMessageIds ?? [selection.parentMessageId])
      .flatMap((parentMessageId) => byMessageId.get(parentMessageId) ?? [])
      .filter((child) => {
        if (seen.has(child.threadId)) return false;
        seen.add(child.threadId);
        return true;
      });
  }, [byMessageId, selection.event, selection.parentMessageId]);
  const selectedEventActor = eventSiblings.find((child) => child.threadId === threadId);
  const { data, isLoading, isError, isPreviousData, isReadinessPending, refetch } = host.useThread(
    selection.parentConversationId,
    threadId,
    taskId,
    {
      /** A new delivery re-keys this query to its task. Keeping the previous
       *  thread view mounted while the fresh one loads stops the whole panel
       *  from flashing back to a loading dot on every incoming event. */
      keepPreviousData: true,
      ...(eventTaskRunning ? { refetchInterval: ACTIVE_THREAD_REFRESH_MS } : {}),
    },
  );
  /** Retention crosses every key change, including actor switches. A retained
   *  view is only meaningful while it describes the SAME child thread; within
   *  that thread its turn/history rows stay valid across task re-keys, while
   *  task-scoped fields (selected activity, status, control receipts) must not
   *  be attributed to the newly selected task. */
  const threadView = data?.threadId === threadId ? data : undefined;
  const childKind =
    threadView?.subagentKind ??
    progress?.subagentKind ??
    selection.subagentIdentity?.subagentKind ??
    byThreadId.get(threadId)?.subagentKind;
  const isSelfSpawn = isSelfSpawnType(selection.subagentType, childKind);
  const foregroundAgentId =
    childKind === 'graph'
      ? undefined
      : (resolveSubagentAgentId(progress, selection.subagentIdentity) ??
        byThreadId.get(threadId)?.agentId);
  const foregroundAgent = foregroundAgentId == null ? undefined : agentsMap?.[foregroundAgentId];
  /** Named the way main chat names an agent turn — never by its id. A
   *  self-spawn is the parent agent working on its own behalf. */
  const foregroundTitle =
    foregroundAgent?.name ||
    (isSelfSpawn
      ? parentAuthor.name
      : readableSubagentType(selection.subagentType, foregroundAgentId, childKind)) ||
    localize('com_ui_subagent_actor');
  const selectedEventActorName =
    (selectedEventActor?.agentId == null
      ? undefined
      : agentsMap?.[selectedEventActor.agentId]?.name) ??
    selectedEventActor?.actorId ??
    eventSummary?.actorId ??
    selection.event?.actorId ??
    foregroundTitle;
  const taskView = isPreviousData ? undefined : threadView;
  const latestHistoryGeneration = JSON.stringify([
    threadView?.nextCursor ?? null,
    ...(threadView?.turns?.map((turn) => turn.taskId) ?? []),
  ]);
  const latestHistoryGenerationRef = useRef(latestHistoryGeneration);
  latestHistoryGenerationRef.current = latestHistoryGeneration;
  const durableTerminal =
    subagentThreadHasTaskEvidence(taskView, taskId) &&
    (taskView?.status === 'completed' ||
      taskView?.status === 'failed' ||
      taskView?.status === 'interrupted' ||
      taskView?.status === 'cancelled');
  const priorTerminalRef = useRef(false);
  useEffect(() => {
    if (selection.event == null) return;
    void refresh();
  }, [refresh, selection.event, threadId]);

  useEffect(() => {
    priorTerminalRef.current = false;
  }, [taskId, threadId]);

  useEffect(() => {
    if (selection.event == null) return;
    if (durableTerminal && !priorTerminalRef.current) void refresh();
    priorTerminalRef.current = durableTerminal;
  }, [durableTerminal, refresh, selection.event]);

  useEffect(() => {
    if (selection.event == null || !eventTaskRunning || !durableTerminal) return;
    void refetch();
  }, [durableTerminal, eventTaskRunning, refetch, selection.event]);
  useEffect(() => {
    if (
      selection.event == null ||
      selection.event.pinnedTask === true ||
      eventSummary?.latestTaskId == null ||
      eventSummary.latestTaskId === taskId
    ) {
      return;
    }
    const nextSelection = eventSubagentSelection(
      selection.parentConversationId,
      eventSummary,
      selection.event.siblingParentMessageIds,
    );
    if (nextSelection != null) setSelection(nextSelection);
  }, [eventSummary, selection, setSelection, taskId]);
  const detachedLiveSubmitting =
    selection.durable != null &&
    progress != null &&
    progress.status !== 'stop' &&
    progress.status !== 'error';

  const [turnDetailOverrides, setTurnDetailOverrides] = useState(
    () => new Map<string, ReturnType<typeof adaptDurableThreadActivity>>(),
  );
  const [turnDetailStates, setTurnDetailStates] = useState(
    () => new Map<string, 'idle' | 'loading' | 'unavailable' | 'error'>(),
  );
  const [olderTurns, setOlderTurns] = useState<ReturnType<typeof adaptDurableThreadConversation>>(
    [],
  );
  const [movingWindowTurns, setMovingWindowTurns] = useState<
    ReturnType<typeof adaptDurableThreadConversation>
  >([]);
  const [rebaseTurns, setRebaseTurns] = useState<ReturnType<typeof adaptDurableThreadConversation>>(
    [],
  );
  const [postRebaseTurns, setPostRebaseTurns] = useState<
    ReturnType<typeof adaptDurableThreadConversation>
  >([]);
  const postRebaseTurnsRef = useRef(postRebaseTurns);
  const [historyRebaseActive, setHistoryRebaseActive] = useState(false);
  const historyRebaseActiveRef = useRef(historyRebaseActive);
  const [historyCursor, setHistoryCursor] = useState<string | null | undefined>(undefined);
  const [historyCursorGeneration, setHistoryCursorGeneration] = useState<string>();
  const [historyState, setHistoryState] = useState<'idle' | 'loading' | 'error'>('idle');
  const [historyBoundaryUnavailable, setHistoryBoundaryUnavailable] = useState(false);
  const activeThreadRef = useRef(threadId);
  const selectionThreadRef = useRef(threadId);
  const selectionGenerationRef = useRef(0);
  /** Locally retained turn buffers reset in a passive effect; until it has run
   *  for the current thread they still hold the previous thread's turns and
   *  must not render. Stamped inside that reset effect. */
  const retainedTurnsGenerationRef = useRef(0);
  const turnDetailRequestsRef = useRef(new Set<string>());
  const historyRequestRef = useRef<string | null>(null);
  const historyHasLoadedRef = useRef(false);
  if (selectionThreadRef.current !== threadId) {
    selectionThreadRef.current = threadId;
    selectionGenerationRef.current += 1;
  }
  activeThreadRef.current = threadId;
  useEffect(() => {
    setTurnDetailOverrides(new Map());
    setTurnDetailStates(new Map());
    setOlderTurns([]);
    setMovingWindowTurns([]);
    setRebaseTurns([]);
    setPostRebaseTurns([]);
    retainedTurnsGenerationRef.current = selectionGenerationRef.current;
    postRebaseTurnsRef.current = [];
    setHistoryRebaseActive(false);
    historyRebaseActiveRef.current = false;
    setHistoryCursor(undefined);
    setHistoryCursorGeneration(undefined);
    setHistoryState('idle');
    setHistoryBoundaryUnavailable(false);
    turnDetailRequestsRef.current.clear();
    historyRequestRef.current = null;
    historyHasLoadedRef.current = false;
  }, [threadId]);

  useEffect(() => {
    if (
      threadView != null &&
      (threadView.historyUnavailable === true ||
        (threadView.historyTruncated === true && threadView.nextCursor == null))
    ) {
      setHistoryBoundaryUnavailable(true);
    }
  }, [threadView]);

  const loadTurnDetails = useCallback(
    async (detailTaskId: string) => {
      const requestedThreadId = threadId;
      const requestedGeneration = selectionGenerationRef.current;
      const requestKey = `${requestedGeneration}\u0000${requestedThreadId}\u0000${detailTaskId}`;
      if (
        turnDetailStates.get(detailTaskId) === 'loading' ||
        turnDetailRequestsRef.current.has(requestKey)
      ) {
        return;
      }
      turnDetailRequestsRef.current.add(requestKey);
      setTurnDetailStates((current) => new Map(current).set(detailTaskId, 'loading'));
      try {
        const exact = await loadThread(
          selection.parentConversationId,
          requestedThreadId,
          detailTaskId,
        );
        if (
          activeThreadRef.current !== requestedThreadId ||
          selectionGenerationRef.current !== requestedGeneration
        ) {
          return;
        }
        if (!subagentThreadHasTaskEvidence(exact, detailTaskId)) {
          setTurnDetailStates((current) => new Map(current).set(detailTaskId, 'unavailable'));
          return;
        }
        const detail = adaptDurableThreadActivity(exact, detailTaskId);
        setTurnDetailOverrides((current) => new Map(current).set(detailTaskId, detail));
        setTurnDetailStates((current) =>
          new Map(current).set(
            detailTaskId,
            detail.activityTruncated === true ? 'unavailable' : 'idle',
          ),
        );
      } catch {
        if (
          activeThreadRef.current !== requestedThreadId ||
          selectionGenerationRef.current !== requestedGeneration
        ) {
          return;
        }
        setTurnDetailStates((current) => new Map(current).set(detailTaskId, 'error'));
      } finally {
        turnDetailRequestsRef.current.delete(requestKey);
      }
    },
    [loadThread, selection.parentConversationId, threadId, turnDetailStates],
  );
  const loadEarlierHistory = useCallback(async () => {
    const requestedThreadId = threadId;
    const requestedSelectionGeneration = selectionGenerationRef.current;
    const requestedGeneration = historyRebaseActive
      ? (historyCursorGeneration ?? latestHistoryGeneration)
      : latestHistoryGeneration;
    const startsRebase =
      !historyRebaseActive &&
      historyCursor !== undefined &&
      historyCursorGeneration !== requestedGeneration;
    const recoveringRebase = startsRebase || historyRebaseActive;
    const cursor =
      historyCursor === undefined || startsRebase ? threadView?.nextCursor : historyCursor;
    const requestKey = `${requestedSelectionGeneration}\u0000${requestedThreadId}\u0000${cursor ?? ''}\u0000${requestedGeneration}`;
    if (cursor == null || historyState === 'loading' || historyRequestRef.current != null) {
      return;
    }
    historyRequestRef.current = requestKey;
    setHistoryState('loading');
    try {
      const page = await loadThread(
        selection.parentConversationId,
        requestedThreadId,
        undefined,
        cursor,
      );
      if (
        activeThreadRef.current !== requestedThreadId ||
        selectionGenerationRef.current !== requestedSelectionGeneration
      ) {
        return;
      }
      if (!historyRebaseActive && latestHistoryGenerationRef.current !== requestedGeneration) {
        setHistoryState('idle');
        return;
      }
      const pageTurns = adaptDurableThreadConversation(page);
      let recoveryCompleted = false;
      if (recoveringRebase) {
        const bridgeTurns = startsRebase
          ? retainBoundedMovingWindowTurns(movingWindowTurns, rebaseTurns)
          : movingWindowTurns;
        const nextRebaseTurns = mergeChildConversationTurns(
          pageTurns,
          startsRebase ? [] : rebaseTurns,
        );
        const retainedTaskIds = new Set(
          mergeChildConversationTurns(olderTurns, bridgeTurns, postRebaseTurnsRef.current).map(
            (turn) => turn.taskId,
          ),
        );
        const reconnected = pageTurns.some((turn) => retainedTaskIds.has(turn.taskId));
        const recoveryComplete = reconnected || page.nextCursor == null;
        if (recoveryComplete) {
          recoveryCompleted = true;
          const retainedPostRebaseTurns = postRebaseTurnsRef.current;
          postRebaseTurnsRef.current = [];
          setOlderTurns((current) =>
            mergeChildConversationTurns(
              current,
              bridgeTurns,
              nextRebaseTurns,
              retainedPostRebaseTurns,
            ),
          );
          setMovingWindowTurns([]);
          setRebaseTurns([]);
          setPostRebaseTurns([]);
          setHistoryRebaseActive(false);
          historyRebaseActiveRef.current = false;
        } else {
          if (startsRebase) setMovingWindowTurns(bridgeTurns);
          setRebaseTurns(nextRebaseTurns);
          setHistoryRebaseActive(true);
          historyRebaseActiveRef.current = true;
        }
      } else {
        setOlderTurns((current) => mergeChildConversationTurns(pageTurns, current));
      }
      historyHasLoadedRef.current = true;
      setHistoryCursor(page.nextCursor ?? null);
      setHistoryCursorGeneration(
        recoveryCompleted ? latestHistoryGenerationRef.current : requestedGeneration,
      );
      setHistoryBoundaryUnavailable(
        (current) =>
          current ||
          page.historyUnavailable === true ||
          (page.historyTruncated && page.nextCursor == null),
      );
      setHistoryState('idle');
    } catch {
      if (
        activeThreadRef.current !== requestedThreadId ||
        selectionGenerationRef.current !== requestedSelectionGeneration
      ) {
        return;
      }
      setHistoryState('error');
    } finally {
      if (historyRequestRef.current === requestKey) historyRequestRef.current = null;
    }
  }, [
    loadThread,
    threadView?.nextCursor,
    historyCursor,
    historyCursorGeneration,
    historyRebaseActive,
    historyState,
    latestHistoryGeneration,
    movingWindowTurns,
    olderTurns,
    rebaseTurns,
    selection.parentConversationId,
    threadId,
  ]);

  const close = useCallback(() => {
    resetSelection();
    requestAnimationFrame(() => {
      const available = (element: HTMLElement | null | undefined) =>
        element != null &&
        element.isConnected &&
        !element.matches(':disabled, [aria-disabled="true"]') &&
        element.closest('[hidden], [inert], [aria-hidden="true"]') == null;
      const trigger = Array.from(
        document.querySelectorAll<HTMLElement>('[data-subagent-tool-call]'),
      ).find(
        (element) =>
          element.dataset.subagentToolCall === selection.toolCallId &&
          element.dataset.subagentParentMessage === selection.parentMessageId &&
          element.dataset.subagentPartIndex === String(selection.partIndex) &&
          available(element),
      );
      const disclosure = document.querySelector<HTMLElement>(
        '[data-testid="header-background-tasks-button"]',
      );
      const destination =
        (available(returnFocusRef.current) ? returnFocusRef.current : null) ??
        trigger ??
        (available(disclosure) ? disclosure : null);
      destination?.focus({ preventScroll: true });
    });
  }, [resetSelection, selection.parentMessageId, selection.partIndex, selection.toolCallId]);

  useEffect(() => {
    const activeElement = document.activeElement;
    if (
      activeElement instanceof HTMLElement &&
      activeElement !== document.body &&
      !panelRef.current?.contains(activeElement)
    ) {
      returnFocusRef.current = activeElement;
    }
  }, [focusRequest]);

  /** Escape is not handed to the trap's own native listener: that listener sits
   *  on this panel, so it runs BEFORE any React handler inside it and would close
   *  the whole panel out from under a nested popover that meant to dismiss only
   *  itself. Listening on the document instead runs after React has dispatched the
   *  key through the panel, so an inner control can still stop it or mark it handled. */
  useFocusTrap(panelRef, isMobile);
  useEffect(() => {
    if (!isMobile) panelRef.current?.focus({ preventScroll: true });
  }, [focusRequest, isMobile]);
  useEffect(() => {
    if (!isMobile) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      const panel = panelRef.current;
      if (panel == null || !(event.target instanceof Node) || !panel.contains(event.target)) return;
      event.preventDefault();
      close();
    };
    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [close, isMobile]);

  useEffect(() => {
    const activeElement = document.activeElement;
    if (!isMobile || !(activeElement instanceof HTMLElement)) return;
    return () => {
      if (activeElement.isConnected) activeElement.focus();
    };
  }, [isMobile]);

  /** A previewed call renders nothing until its stored part arrives: the preview's output is a
   *  shortened copy and its transcript is absent, so neither may stand in for the activity. */
  const awaitsStoredPart = selection.contentPreview != null;
  const storedPart = host.useToolCallPart(
    {
      conversationId: selection.parentConversationId,
      messageId: selection.parentMessageId,
      partIndex: selection.partIndex,
      toolCallId: selection.toolCallId || undefined,
      stepId: selection.contentPreview?.stepId,
      agentId: selection.contentPreview?.agentId,
    },
    { enabled: awaitsStoredPart },
    selection.contentPreview?.revision,
  );
  const storedToolCall = awaitsStoredPart ? storedPart.data?.tool_call : undefined;
  const persistedContent = storedToolCall?.subagent_content ?? selection.persistedContent;
  const prompt =
    (storedToolCall == null ? undefined : getSubagentPrompt(storedToolCall.args)) ??
    selection.prompt;
  let legacyOutput = selection.legacyOutput;
  if (awaitsStoredPart && legacyOutput != null) {
    legacyOutput = storedToolCall?.output;
  }

  const liveActivity = useMemo(
    () =>
      adaptLivePersistedActivity({
        title: foregroundTitle,
        prompt,
        progress,
        persistedContent,
        attachments: selection.attachments,
        isDetached: selection.durable != null,
        legacyOutput,
        // A detached parent tool step closes as soon as dispatch succeeds;
        // its terminal status does not describe the still-running child.
        initialProgress: selection.durable == null ? selection.initialProgress : 0,
        isSubmitting: selection.durable == null ? selection.isSubmitting : detachedLiveSubmitting,
        runStepStatus: selection.durable == null ? selection.runStepStatus : undefined,
      }),
    [
      detachedLiveSubmitting,
      foregroundTitle,
      legacyOutput,
      persistedContent,
      progress,
      prompt,
      selection,
    ],
  );
  const activity = useMemo(() => {
    if (selection.durable == null) return liveActivity;
    if (taskView == null) {
      return progress == null ? { ...liveActivity, status: 'dispatched' as const } : liveActivity;
    }
    const durable = adaptDurableThreadActivity(taskView, selection.durable.taskId);
    const useLiveItems =
      (durable.status === 'running' || durable.status === 'dispatched') &&
      (liveActivity.content?.length ?? liveActivity.items.length) > 0;
    const mergedItems =
      !useLiveItems && durable.items.length > 0 ? durable.items : liveActivity.items;
    const merged = {
      ...durable,
      prompt: durable.prompt ?? liveActivity.prompt,
      items: mergedItems,
      attachments: durable.attachments ?? liveActivity.attachments,
      content: !useLiveItems && durable.items.length > 0 ? durable.content : liveActivity.content,
    };
    return merged;
  }, [liveActivity, progress, selection.durable, taskView]);
  const selectedActorAgentId =
    selectedEventActor?.agentId ?? threadView?.agentId ?? foregroundAgentId;
  const selectedActorAgent = resolveChildAgent(
    selectedActorAgentId,
    selection.subagentType,
    parentAuthor.agent,
    agentsMap,
    childKind,
  );
  /** One author for the header, the composer and every child turn, so the three
   *  can never name the child differently. */
  const childAuthor = useMemo(
    () =>
      selection.event != null
        ? agentAuthor(selectedActorAgent, selectedEventActorName)
        : resolveSubagentAuthor(
            {
              agentId: selectedActorAgentId,
              subagentType: selection.subagentType,
              subagentKind: childKind,
              title: threadView?.title ?? byThreadId.get(threadId)?.title,
            },
            parentAuthor,
            agentsMap,
            localize('com_ui_subagent_actor'),
          ),
    [
      agentsMap,
      byThreadId,
      childKind,
      localize,
      parentAuthor,
      selectedActorAgent,
      selectedActorAgentId,
      selectedEventActorName,
      selection.event,
      selection.subagentType,
      threadId,
      threadView?.title,
    ],
  );
  /**
   * Who a child's brief came from. A self-spawn is briefed by the agent it runs as, and its
   * enclosing message can belong to another agent on a parallel lane, so the child's author is
   * the one to show; any other child is briefed by the agent that dispatched it.
   */
  const dispatcher = isSelfSpawn && selection.event == null ? childAuthor : parentAuthor;
  const panelTitle = childAuthor.name;
  const actorOptions = useMemo<OptionWithIcon[]>(() => {
    if (selection.event == null) return [];
    return (
      eventSiblings
        /** An actor with no task has nothing to open, and this list has no
         *  disabled state — leave it out rather than offering a dead row. The
         *  selected thread stays listed whatever the index currently says. */
        .filter((child) => child.latestTaskId != null || child.threadId === threadId)
        .map((child) => {
          const agent = child.agentId == null ? undefined : agentsMap?.[child.agentId];
          const name =
            agent?.name ||
            child.actorId ||
            readableSubagentType(child.subagentType, child.agentId, child.subagentKind) ||
            localize('com_ui_subagent_actor');
          return {
            value: child.threadId,
            label:
              agent?.name != null && child.actorId != null ? `${name} · ${child.actorId}` : name,
            icon: renderAgentAvatar(agent),
          };
        })
    );
  }, [agentsMap, eventSiblings, localize, renderAgentAvatar, selection.event, threadId]);
  const selectedActorLabel =
    actorOptions.find((option) => option.value === threadId)?.label ?? panelTitle;
  /** The picker's own glyph, matching the rows it lists. */
  const selectedActorIcon = renderAgentAvatar(selectedActorAgent);
  const latestConversationTurns = useMemo(
    () => (threadView == null ? [] : adaptDurableThreadConversation(threadView)),
    [threadView],
  );
  const previousLatestTurnsRef = useRef({
    threadId,
    generation: latestHistoryGeneration,
    turns: latestConversationTurns,
  });
  useEffect(() => {
    if (threadView == null) return;
    const previous = previousLatestTurnsRef.current;
    if (previous.threadId === threadId) {
      const latestTaskIds = new Set(latestConversationTurns.map((turn) => turn.taskId));
      const displaced = previous.turns.filter((turn) => !latestTaskIds.has(turn.taskId));
      if (displaced.length > 0 && historyHasLoadedRef.current) {
        if (historyRebaseActiveRef.current) {
          const retained = retainBoundedMovingWindowTurns(postRebaseTurnsRef.current, displaced);
          postRebaseTurnsRef.current = retained;
          setPostRebaseTurns(retained);
        } else {
          setMovingWindowTurns((current) => retainBoundedMovingWindowTurns(current, displaced));
        }
      }
    }
    previousLatestTurnsRef.current = {
      threadId,
      generation: latestHistoryGeneration,
      turns: latestConversationTurns,
    };
  }, [historyRebaseActive, latestConversationTurns, latestHistoryGeneration, threadId, threadView]);
  const retainedTurnsValid = retainedTurnsGenerationRef.current === selectionGenerationRef.current;
  const selectedOutcome = useMemo(
    () =>
      taskView?.messages.find(
        (message) => message.messageId === `${taskId}:assistant` && message.role === 'assistant',
      ),
    [taskView, taskId],
  );
  const conversationTurns = useMemo(() => {
    const durableTurns = retainedTurnsValid
      ? mergeChildConversationTurns(
          olderTurns,
          movingWindowTurns,
          rebaseTurns,
          postRebaseTurns,
          latestConversationTurns,
        )
      : mergeChildConversationTurns(latestConversationTurns);
    if (durableTurns.length > 0) {
      const selectedTurnIndex = durableTurns.findIndex((turn) => turn.taskId === taskId);
      if (selectedTurnIndex >= 0) {
        return durableTurns.map((turn, index) => {
          const selected =
            index === selectedTurnIndex
              ? { ...turn, activity, outcome: selectedOutcome ?? turn.outcome }
              : turn;
          const override = turnDetailOverrides.get(turn.taskId);
          return override == null ? selected : { ...selected, activity: override };
        });
      }
      /** A turn absent from the durable window is either the thread's newest
       *  delivery whose fetch has not landed yet (place it at the END, where
       *  it will settle — a new event must not appear at the top and then
       *  jump to the bottom) or an older selection displaced from the bounded
       *  window (keep it ahead of the retained newer continuation). */
      const indexedChild = byThreadId.get(threadId);
      const selectedTaskCreatedAt = indexedChild?.tasks.find(
        (task) => task.taskId === taskId,
      )?.createdAt;
      const synthesizedTurn = {
        taskId: taskId || `${selection.parentMessageId}:${selection.toolCallId}`,
        ...(selectedOutcome == null ? {} : { outcome: selectedOutcome }),
        trigger: {
          kind:
            selection.event == null
              ? ('parent_continuation' as const)
              : ('external_event' as const),
          summary: prompt ?? activity.prompt ?? '',
          ...(selectedTaskCreatedAt == null ? {} : { createdAt: selectedTaskCreatedAt }),
        },
        activity,
      };
      /** Order by trigger time when both sides carry one; the separately
       *  polled discovery index is only the fallback authority, since it can
       *  briefly lag or lead the thread view. */
      const lastDurableCreatedAt = durableTurns[durableTurns.length - 1]?.trigger.createdAt;
      const appendSynthesized =
        selectedTaskCreatedAt != null && lastDurableCreatedAt != null
          ? selectedTaskCreatedAt >= lastDurableCreatedAt
          : indexedChild?.latestTaskId === taskId;
      const retained = appendSynthesized
        ? [...durableTurns, synthesizedTurn]
        : [synthesizedTurn, ...durableTurns];
      return retained.map((turn) => {
        const override = turnDetailOverrides.get(turn.taskId);
        return override == null ? turn : { ...turn, activity: override };
      });
    }
    return [
      {
        taskId: taskId || `${selection.parentMessageId}:${selection.toolCallId}`,
        ...(selectedOutcome == null ? {} : { outcome: selectedOutcome }),
        trigger: {
          kind:
            selection.event == null ? ('parent_dispatch' as const) : ('external_event' as const),
          summary: prompt ?? activity.prompt ?? '',
        },
        activity,
      },
    ];
  }, [
    activity,
    byThreadId,
    latestConversationTurns,
    movingWindowTurns,
    olderTurns,
    postRebaseTurns,
    prompt,
    rebaseTurns,
    retainedTurnsValid,
    threadId,
    selection,
    selectedOutcome,
    taskId,
    turnDetailOverrides,
  ]);
  const effectiveTurnDetailStates = useMemo(() => {
    const states = new Map(turnDetailStates);
    if (activity.activityTruncated === true && taskId !== '') states.set(taskId, 'unavailable');
    return states;
  }, [activity.activityTruncated, taskId, turnDetailStates]);
  const historyCursorUsesLatest =
    !historyRebaseActive &&
    (historyCursor === undefined || historyCursorGeneration !== latestHistoryGeneration);
  const effectiveHistoryCursor = historyCursorUsesLatest ? threadView?.nextCursor : historyCursor;
  const showUnavailableHistoryBoundary =
    historyBoundaryUnavailable ||
    threadView?.historyUnavailable === true ||
    (historyCursorUsesLatest &&
      threadView?.historyTruncated === true &&
      threadView.nextCursor == null);
  /** During a rolling deployment an older API replica can omit `turns`. Keep
   * that response readable through the same deep activity renderer; every
   * current host otherwise enters the conversation-native rendering seam. */
  const hasConversationProjection =
    selection.durable == null || threadView == null || Array.isArray(threadView.turns);
  const selectActor = useCallback(
    (nextThreadId: string) => {
      const next = eventSiblings.find((child) => child.threadId === nextThreadId);
      if (next == null) return;
      const nextSelection = eventSubagentSelection(
        selection.parentConversationId,
        next,
        selection.event?.siblingParentMessageIds,
      );
      if (nextSelection != null) setSelection(nextSelection);
    },
    [
      eventSiblings,
      selection.event?.siblingParentMessageIds,
      selection.parentConversationId,
      setSelection,
    ],
  );
  let panelState: 'ready' | 'loading' | 'error' = 'ready';
  if (awaitsStoredPart && selection.durable == null && storedToolCall == null) {
    panelState = storedPart.isError ? 'error' : 'loading';
  } else if (
    selection.durable != null &&
    (liveActivity.content?.length ?? liveActivity.items.length) === 0 &&
    (isLoading || isReadinessPending)
  ) {
    panelState = 'loading';
  } else if (
    selection.durable != null &&
    (liveActivity.content?.length ?? liveActivity.items.length) === 0 &&
    isError
  ) {
    panelState = 'error';
  }
  const renderEventTask = (task: ParentSubagentTaskSummary) => {
    if (task.taskId === taskId) {
      return (
        <SubagentActivity
          key={task.taskId}
          activityId={`${selection.parentMessageId}\u0000${selection.toolCallId}\u0000${task.taskId}`}
          activity={activity}
          state={panelState}
          embedded
        />
      );
    }
    return (
      <HistoricalEventTaskActivity
        key={task.taskId}
        selection={selection}
        task={task}
        title={activity.title}
      />
    );
  };
  const loadEarlierEventTasks = () => {
    setEventTaskWindow({
      threadId,
      count: Math.min(eventTaskCount, visibleEventTaskCount + EVENT_TASK_PAGE_SIZE),
      taskCount: eventTaskCount,
    });
  };
  let timelinePrefix: ReactNode = null;
  if (hasEarlierRetainedTasks) {
    timelinePrefix = (
      <div className="border-border-light flex justify-center border-b px-4 py-2">
        <Button type="button" variant="ghost" size="sm" onClick={loadEarlierEventTasks}>
          {localize('com_ui_load_more')}
        </Button>
      </div>
    );
  } else if (eventSummary?.tasksTruncated === true) {
    timelinePrefix = (
      <div
        role="status"
        aria-label={localize('com_ui_subagent_thread_history_truncated')}
        className="border-border-light text-text-tertiary flex h-7 items-center justify-center border-b"
      >
        <span aria-hidden>•••</span>
      </div>
    );
  }
  const conversationStateByTask = useMemo(
    () => new Map([[taskId || conversationTurns[0]?.taskId || '', panelState] as const]),
    [conversationTurns, panelState, taskId],
  );

  const droppedNotice =
    (progress?.droppedCount ?? 0) > 0 ? (
      <div role="status" className="text-text-secondary px-4 py-2 text-sm">
        {localize(
          progress!.droppedCount === 1
            ? 'com_ui_subagent_activity_dropped_one'
            : 'com_ui_subagent_activity_dropped',
          { count: progress!.droppedCount! },
        )}
      </div>
    ) : null;
  const storedPartRetry =
    awaitsStoredPart && storedToolCall == null && storedPart.isError ? (
      <div role="alert" className="flex items-center justify-center gap-2 px-4 py-2 text-sm">
        <span className="text-text-secondary">{localize('com_ui_tool_content_error')}</span>
        <Button type="button" variant="ghost" size="sm" onClick={() => void storedPart.refetch()}>
          {localize('com_ui_retry')}
        </Button>
      </div>
    ) : null;
  const activityNotice =
    droppedNotice == null && storedPartRetry == null ? null : (
      <>
        {droppedNotice}
        {storedPartRetry}
      </>
    );
  let activityPanel: ReactNode;
  if (hasConversationProjection) {
    activityPanel = (
      <SubagentActivityScrollSurface padded={false} headerInset>
        {activityNotice}
        {showUnavailableHistoryBoundary && (
          <div
            role="status"
            aria-label={localize('com_ui_subagent_thread_history_truncated')}
            className="border-border-light text-text-tertiary flex h-7 items-center justify-center border-b"
          >
            <span aria-hidden>•••</span>
          </div>
        )}
        {effectiveHistoryCursor != null && historyState !== 'error' && (
          <div className="border-border-light flex justify-center border-b px-4 py-2">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              disabled={historyState === 'loading'}
              onClick={() => void loadEarlierHistory()}
            >
              {historyState === 'loading'
                ? localize('com_ui_loading')
                : localize('com_ui_load_more')}
            </Button>
          </div>
        )}
        {historyState === 'error' && (
          <div className="border-border-light flex justify-center border-b px-4 py-2">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => void loadEarlierHistory()}
            >
              {localize('com_ui_retry')}
            </Button>
          </div>
        )}
        <SubagentConversation
          turns={conversationTurns}
          author={childAuthor}
          parentAuthor={dispatcher}
          conversationId={threadId || selection.parentConversationId}
          interactive={selection.host === 'conversation' && selection.durable == null}
          recovery={
            selection.durable == null
              ? undefined
              : { parentConversationId: selection.parentConversationId, threadId }
          }
          stateByTask={conversationStateByTask}
          detailStateByTask={effectiveTurnDetailStates}
          onLoadTurnDetails={loadTurnDetails}
        />
      </SubagentActivityScrollSurface>
    );
  } else if (
    selection.event != null &&
    ((eventSummary?.tasks.length ?? 0) > 1 || eventSummary?.tasksTruncated === true)
  ) {
    activityPanel = (
      <SubagentActivityScrollSurface padded={false} headerInset>
        {activityNotice}
        <div data-subagent-thread-timeline>
          {timelinePrefix}
          {visibleEventTasks.map(renderEventTask)}
        </div>
      </SubagentActivityScrollSurface>
    );
  } else {
    activityPanel = (
      <SubagentActivity
        key={`${selection.parentMessageId}\u0000${selection.toolCallId}\u0000${selection.partIndex}`}
        activityId={`${selection.parentMessageId}\u0000${selection.toolCallId}\u0000${selection.partIndex}`}
        activity={activity}
        state={panelState}
        showPrompt={false}
        headerInset
        notice={activityNotice}
      />
    );
  }

  return (
    <aside
      ref={panelRef}
      tabIndex={-1}
      role={isMobile ? 'dialog' : 'region'}
      aria-modal={isMobile || undefined}
      aria-label={localize('com_ui_subagent_thread_panel')}
      className="bg-surface-primary-alt text-text-primary relative flex h-full w-full flex-col overflow-hidden"
    >
      {/* The main chat header's own shape: a 3.25rem bar that floats over the
          thread and fades into it, so the conversation scrolls under it and
          more of it is on screen. Gradient stops track THIS surface rather
          than the chat's, since the panel sits on its own background. */}
      <header className="from-surface-primary-alt via-surface-primary-alt/70 text-text-primary absolute top-0 z-10 flex h-[3.25rem] w-full items-center gap-2 bg-gradient-to-b to-transparent p-2 font-semibold">
        {actorOptions.length > 1 ? (
          /* The agent builder's picker, so switching actors here reads as the
             same control as every other agent selection in the app — avatar,
             searchable list, and the shared theming that comes with it.

             The wrapper keeps an Escape aimed at the open popover from reaching
             the panel's focus trap, which closes the whole panel on Escape and
             would take the composer's text with it. */
          <div
            className="flex min-w-0 flex-1"
            onKeyDown={(event) => {
              if (event.key === 'Escape' && actorPickerOpen) event.stopPropagation();
            }}
          >
            <ControlCombobox
              isCollapsed={false}
              selectedValue={threadId}
              setValue={selectActor}
              displayValue={selectedActorLabel}
              selectPlaceholder={selectedActorLabel}
              searchPlaceholder={localize('com_agents_search_name')}
              ariaLabel={localize('com_ui_subagent_actor')}
              items={actorOptions}
              SelectIcon={selectedActorIcon}
              /** In the panel, not in a portal: on mobile this `aside` is a
                  modal whose focus trap only knows its own descendants, so a
                  portaled search field would let Tab escape to the page
                  behind it. */
              portal={false}
              onOpenChange={setActorPickerOpen}
              variant="field"
              containerClassName="min-w-0 flex-1"
              className="h-9 w-full"
              showCarat
            />
          </div>
        ) : (
          <>
            {/* The `MessageRow` author glyph, one size up: the same face the
                child's turns below carry. */}
            <div className="flex h-8 w-8 shrink-0 items-center justify-center overflow-hidden rounded-full">
              {childAuthor.icon}
            </div>
            <h2 className="min-w-0 flex-1 truncate text-sm font-semibold" title={panelTitle}>
              {panelTitle}
            </h2>
          </>
        )}
        <Button
          type="button"
          variant="ghost"
          size="icon"
          onClick={() => navigation.openConversationId(selection.parentConversationId)}
          aria-label={localize('com_ui_subagent_go_to_parent')}
          title={localize('com_ui_subagent_go_to_parent')}
          className="h-8 w-8 shrink-0"
        >
          <ArrowUpRight className="size-[1.0625rem]" aria-hidden="true" />
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          onClick={close}
          aria-label={localize('com_ui_close')}
          className="h-8 w-8 shrink-0"
        >
          <X className="size-[1.0625rem]" aria-hidden="true" />
        </Button>
      </header>

      {/* Keep the foreground panel's existing nested-tool approval controls
          coordinated within this invocation. Detached activity projections
          never include approval payloads. */}
      {host.renderApprovalScope({
        scopeKey: `${selection.parentMessageId}\u0000${selection.toolCallId}\u0000${selection.partIndex}`,
        children: (
          <TaskContentScopeContext.Provider value={receiptScope}>
            {activityPanel}
          </TaskContentScopeContext.Provider>
        ),
      })}
    </aside>
  );
}

function HistoricalEventTaskActivity({
  selection,
  task,
  title,
}: {
  selection: ActiveSubagentPanel;
  task: ParentSubagentTaskSummary;
  title: string;
}) {
  const threadId = selection.durable?.threadId ?? '';
  const receiptScope = useMemo(
    () =>
      selection.host === 'conversation' && threadId !== ''
        ? { parentConversationId: selection.parentConversationId, threadId, taskId: task.taskId }
        : null,
    [selection.host, selection.parentConversationId, threadId, task.taskId],
  );
  const { data, isLoading, isError, isReadinessPending } = useSubagentsHost().useThread(
    selection.parentConversationId,
    threadId,
    task.taskId,
    {},
  );
  const activity = useMemo(
    () =>
      data == null
        ? { title, status: task.status, items: [], controls: [] }
        : adaptDurableThreadActivity(data, task.taskId),
    [data, task.status, task.taskId, title],
  );
  let state: 'ready' | 'loading' | 'error' = 'ready';
  if (isError) {
    state = 'error';
  } else if (isLoading || isReadinessPending) {
    state = 'loading';
  }

  return (
    <TaskContentScopeContext.Provider value={receiptScope}>
      <SubagentActivity
        activityId={`${selection.parentMessageId}\u0000${selection.toolCallId}\u0000${task.taskId}`}
        activity={activity}
        state={state}
        showPrompt={false}
        embedded
      />
    </TaskContentScopeContext.Provider>
  );
}
