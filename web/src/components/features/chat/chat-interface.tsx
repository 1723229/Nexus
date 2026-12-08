import { useSessionActivities } from "#/hooks/use-session-activities";
import { useSessionActivityStore } from "#/stores/session-activity-store";
import { ChatProgressContext } from "#/context/chat-progress-context";
import {
  CHAT_BODY_CLASS_NAME,
  CHAT_SCROLL_CLASS_NAME,
  CHAT_SCROLL_BOTTOM_PADDING_CLASS_NAME,
  CHAT_COMPOSER_CLASS_NAME,
} from "./chat-layout";
import React from "react";
import { RUNTIME_RECOVERY_TIMEOUT_MS } from "#/api/agent-server-config";
import { AppearancePortal } from "#/components/shared/appearance-portal";
import { useNavigate } from "react-router";
import { useTranslation } from "react-i18next";
import { isAcpAuthErrorCode } from "#/utils/acp-error-codes";
import { convertImageToBase64 } from "#/utils/convert-image-to-base-64";
import { createChatMessage } from "#/services/chat-service";
import { ModelMessages } from "./model-messages";
import { InteractiveChatBox } from "./interactive-chat-box";
import { AgentState } from "#/types/agent-state";
import {
  isAgentStatusConversationStateUpdateEvent,
  isConversationStateUpdateEvent,
  isDisplayableErrorEvent,
  isFullStateConversationStateUpdateEvent,
  isUserMessageEvent,
} from "#/types/agent-server/type-guards";
import { useFilteredEvents } from "#/hooks/use-filtered-events";
import { usePersistHistoryConversationTitle } from "#/hooks/use-history-conversation-title";
import { useScrollToBottom } from "#/hooks/use-scroll-to-bottom";
import { useIsRevealingStreamedText } from "#/hooks/use-streamed-text";
import { useLoadOlderEvents } from "#/hooks/use-load-older-events";
import { useClampDragSelection } from "#/hooks/chat/use-clamp-drag-selection";
import {
  type ScrollAnchor,
  captureScrollAnchor,
  scrollAnchorOffset,
  virtualAnchorOffset,
} from "./scroll-anchor";
import { useAutoRefreshFilesOnEdit } from "#/hooks/use-auto-refresh-files-on-edit";
import { WorkspaceFilesForChatProvider } from "./chat-markdown-path-code";
import { ScrollProvider } from "#/context/scroll-context";
import { useSendMessage } from "#/hooks/use-send-message";
import { useAgentState } from "#/hooks/use-agent-state";
import { useConversationEffort } from "#/hooks/chat/use-conversation-effort";
import { useIsArchivedConversation } from "#/hooks/use-is-archived-conversation";

import { ScrollToBottomButton } from "#/components/shared/buttons/scroll-to-bottom-button";
import { LoadingSpinner } from "#/components/shared/loading-spinner";
import { ChatMessagesSkeleton } from "./chat-messages-skeleton";
import { displayErrorToast } from "#/utils/custom-toast-handlers";
import { useErrorMessageStore } from "#/stores/error-message-store";
import { useOptimisticUserMessageStore } from "#/stores/optimistic-user-message-store";
import { SERVER_CONNECTION_ERROR_MESSAGE } from "#/constants/server-connection-error";
import { ErrorMessageBanner } from "./error-message-banner";
import { ConnectionRecoveryNotice } from "./connection-recovery-notice";
import { LlmNotConfiguredBanner } from "#/components/features/home/llm-not-configured-banner";
import { useLlmConfigured } from "#/hooks/use-llm-configured";
import {
  Messages,
  type MessagesHandle,
} from "#/components/conversation-events/chat/messages";
import { PendingUserMessages } from "./pending-user-messages";
import { ActivityIndicator } from "./delayed-activity";
import { useUnifiedUploadFiles } from "#/hooks/mutation/use-unified-upload-files";
import { validateFiles } from "#/utils/file-validation";
import { useConversationStore } from "#/stores/conversation-store";
import ConfirmationModeEnabled from "./confirmation-mode-enabled";
import { useConversationWebSocket } from "#/contexts/conversation-websocket-context";
import ChatStatusIndicator from "./chat-status-indicator";
import { getStatusColor, getStatusText, cn } from "#/utils/utils";
import { useNewConversationCommand } from "#/hooks/mutation/use-new-conversation-command";
import { useOptionalConversationId } from "#/hooks/use-conversation-id";
import {
  getConversationDraftRevision,
  setConversationState,
} from "#/utils/conversation-local-storage";
import { useActiveConversation } from "#/hooks/query/use-active-conversation";
import { I18nKey } from "#/i18n/declaration";
import { ComposerDockedProvider } from "#/context/composer-docked-context";

export function ChatInterface({
  composerDockTarget = null,
  onDockedComposerSubmit,
  minimalComposer = false,
  composerPlaceholder,
}: {
  composerDockTarget?: HTMLElement | null;
  onDockedComposerSubmit?: () => void;
  minimalComposer?: boolean;
  composerPlaceholder?: string;
} = {}) {
  useAutoRefreshFilesOnEdit();

  const { setMessageToSend } = useConversationStore();
  const {
    errorMessage,
    errorType,
    errorCode,
    errorClassification,
    removeErrorMessage,
    setErrorMessage,
  } = useErrorMessageStore();
  const navigate = useNavigate();
  const conversationWebSocket = useConversationWebSocket();
  const { send } = useSendMessage();
  const { renderableEvents, allConversationEvents, totalEvents } =
    useFilteredEvents();
  const enqueuePendingMessage = useOptimisticUserMessageStore(
    (state) => state.enqueuePendingMessage,
  );
  const markPendingMessageError = useOptimisticUserMessageStore(
    (state) => state.markPendingMessageError,
  );
  const pendingMessages = useOptimisticUserMessageStore(
    (state) => state.pendingMessages,
  );
  const confirmedEventIds = useOptimisticUserMessageStore(
    (state) => state.confirmedEventIds,
  );
  const { t } = useTranslation("nexus");
  const scrollRef = React.useRef<HTMLDivElement>(null);
  useClampDragSelection(scrollRef);
  // The message list virtualizes against this element, so it needs the DOM
  // node itself (a ref owned here would never re-render `Messages` once
  // populated). The callback is stable so React attaches it once per mount
  // instead of detaching and re-attaching it on every render.
  const [scrollElement, setScrollElement] =
    React.useState<HTMLDivElement | null>(null);
  const setScrollNode = React.useCallback((node: HTMLDivElement | null) => {
    scrollRef.current = node;
    setScrollElement(node);
  }, []);
  // The list's imperative handle: the "load older" anchor restore uses it to
  // drop a scroll correction still buffered from the prepended rows'
  // measurement, which would otherwise apply the same shift a second time.
  const messagesRef = React.useRef<MessagesHandle>(null);
  // A streamed reply grows inside one event as it is revealed, so follow it
  // frame by frame while it does.
  const isRevealingStreamedText = useIsRevealingStreamedText();
  const {
    scrollDomToBottom,
    onChatBodyScroll,
    hitBottom,
    autoScroll,
    setAutoScroll,
    setHitBottom,
  } = useScrollToBottom(scrollRef, isRevealingStreamedText);
  const {
    mutate: newConversationCommand,
    isPending: isNewConversationPending,
  } = useNewConversationCommand();

  const { curAgentState } = useAgentState();
  const { curAgentState: recoveryAgentState } = useAgentState(
    conversationWebSocket?.recoveryConversationId,
  );

  // Conversations whose sandbox is MISSING or ERROR are read-only: the
  // sandbox is gone and cannot be resumed, so we hide the chat input and
  // show an explanatory banner. sandbox_status is null when the backend
  // does not report one.
  const { data: activeConversation } = useActiveConversation();
  usePersistHistoryConversationTitle(activeConversation);
  const readOnly = activeConversation?.can_write === false;
  const sandboxStatus = activeConversation?.sandbox_status ?? null;
  const sandboxStopped =
    activeConversation?.runtime_managed === true &&
    (sandboxStatus === "PAUSED" || sandboxStatus === "STARTING");
  const isArchivedConversation = useIsArchivedConversation();

  // Block sending in a resumed conversation that has no usable LLM, and show
  // the same setup banner as the home screen so the dead end is explained.
  const { isConfigured: isLlmConfigured, isLoading: isLlmConfigLoading } =
    useLlmConfigured();
  const llmBlocked = !isLlmConfigLoading && !isLlmConfigured;

  const { conversationId } = useOptionalConversationId();
  const [preparingFor, setPreparingFor] = React.useState<string | null>(null);
  const preparing = Boolean(conversationId && preparingFor === conversationId);
  const composerId = React.useRef(conversationId);
  React.useLayoutEffect(() => {
    composerId.current = conversationId;
    return () => {
      composerId.current = null;
    };
  }, [conversationId]);

  const { mutateAsync: uploadFiles } = useUnifiedUploadFiles();

  // Lazy "scroll up to load older events" backfill. Initial REST fetch only
  // returns the most recent page; this hook paginates older events into the
  // store on demand so the chat doesn't load (potentially) thousands of
  // events on first render.
  const {
    isLoading: isLoadingOlderEvents,
    hasMore: hasMoreOlderEvents,
    loadOlder,
  } = useLoadOlderEvents(conversationId);

  // Trigger `loadOlder` and preserve the visual scroll position once the
  // older page is merged in (otherwise prepending events would jump the
  // chat far down). We fire from three places to cover the cases the
  // browser's scroll event misses:
  //
  //   - `onScroll`: normal "user scrolled near the top" path.
  //   - `onWheel`:  user is already pinned at scrollTop=0 and tries to
  //                 wheel further up — no scroll event fires past 0.
  //   - effect:     content is shorter than the viewport (no scrollbar
  //                 at all), so the user has nothing to scroll. Re-runs
  //                 as more pages arrive until there's overflow or the
  //                 server runs out of older events.
  const SCROLL_TOP_THRESHOLD_PX = 80;
  // Frames the "load older" restore may spend scrolling to an anchored row that
  // is outside the virtual window before giving up (see `restoreScrollAnchor`).
  const MAX_ANCHOR_RESTORE_ATTEMPTS = 3;
  const preserveScrollPosition = React.useRef<{
    scrollHeight: number;
    scrollTop: number;
  } | null>(null);
  // Row anchor captured with the height delta. The height delta is exact only
  // while the list is plain; once it virtualizes, the prepended rows are still
  // at the estimate in the commit that applies it, so the reader lands off by
  // the rows' (measured - estimate) sum. A second pass puts the anchored row
  // back once the rows have settled (see the effect below).
  const preserveScrollAnchor = React.useRef<ScrollAnchor | null>(null);
  // The oldest event id when a load started. The older page is known to have
  // landed once this changes; an event arriving mid-fetch leaves it untouched,
  // so the restore is not run (and its anchor not cleared) against the position
  // captured before the page, which would leave the page with no second pass.
  const oldestEventIdRef = React.useRef<string | undefined>(undefined);
  oldestEventIdRef.current = allConversationEvents[0]?.id;
  const oldestEventIdAtLoadRef = React.useRef<string | undefined>(undefined);
  // A follow-up frame of the restore below, scheduled when the anchored row was
  // outside the virtual window. Cancelled when a new load starts, on a
  // conversation switch and on unmount.
  const anchorRetryFrameRef = React.useRef<number | null>(null);
  const cancelAnchorRetry = React.useCallback(() => {
    if (anchorRetryFrameRef.current === null) return;
    cancelAnimationFrame(anchorRetryFrameRef.current);
    anchorRetryFrameRef.current = null;
  }, []);
  const restoreScrollAnchor = React.useCallback(() => {
    const anchor = preserveScrollAnchor.current;
    const element = scrollRef.current;
    preserveScrollAnchor.current = null;
    if (!anchor || !element) return;
    const run = (attempt: number) => {
      anchorRetryFrameRef.current = null;
      const next = scrollAnchorOffset(element, anchor);
      if (next !== null) {
        element.scrollTop = next;
        // The anchor restore already accounts for the prepended rows' real
        // heights. A correction still buffered from measuring those same rows
        // describes the very shift just undone, so applying it on the next
        // frame would move the reader a second time. The restore is
        // authoritative.
        messagesRef.current?.clearPendingScrollCorrection();
        return;
      }
      // No candidate is mounted: the prepended rows came out taller than the
      // estimate by more than the window, pushing the anchored row out of it.
      // Scroll to where the virtualizer places the row, which mounts it, and
      // restore it exactly from the DOM on the next frame.
      if (attempt >= MAX_ANCHOR_RESTORE_ATTEMPTS) return;
      const virtualNext = virtualAnchorOffset(
        anchor,
        (key) => messagesRef.current?.getRowScrollStart(key) ?? null,
      );
      if (virtualNext === null) return;
      element.scrollTop = virtualNext;
      messagesRef.current?.clearPendingScrollCorrection();
      anchorRetryFrameRef.current = requestAnimationFrame(() =>
        run(attempt + 1),
      );
    };
    run(0);
  }, []);

  React.useEffect(() => {
    // A pending history load may be discarded during a conversation switch.
    // Do not let the previous conversation's saved scroll geometry affect the
    // next conversation's scroll restoration.
    preserveScrollPosition.current = null;
    preserveScrollAnchor.current = null;
    cancelAnchorRetry();
  }, [conversationId, cancelAnchorRetry]);
  React.useEffect(() => cancelAnchorRetry, [cancelAnchorRetry]);

  const maybeLoadOlder = React.useCallback(
    (target: HTMLElement, requested = false) => {
      if (isLoadingOlderEvents || !hasMoreOlderEvents) {
        return;
      }

      const atTop = target.scrollTop <= SCROLL_TOP_THRESHOLD_PX;
      const noOverflow =
        target.scrollHeight <= target.clientHeight + SCROLL_TOP_THRESHOLD_PX;
      if (!requested && !atTop && !noOverflow) return;

      preserveScrollPosition.current = {
        scrollHeight: target.scrollHeight,
        scrollTop: target.scrollTop,
      };
      // Captured for both list shapes: the plain path restores from the height
      // delta, the virtualized path also uses it for the settling second pass.
      cancelAnchorRetry();
      preserveScrollAnchor.current = captureScrollAnchor(target);
      oldestEventIdAtLoadRef.current = oldestEventIdRef.current;
      loadOlder().catch((error) => {
        preserveScrollPosition.current = null;
        preserveScrollAnchor.current = null;
        const message =
          error instanceof Error && error.message
            ? error.message
            : t(I18nKey.ERROR$GENERIC);
        setErrorMessage(message);
      });
    },
    [
      cancelAnchorRetry,
      hasMoreOlderEvents,
      isLoadingOlderEvents,
      loadOlder,
      setErrorMessage,
      t,
    ],
  );

  const loadEarlierTurn = React.useCallback(() => {
    if (scrollRef.current) maybeLoadOlder(scrollRef.current, true);
  }, [maybeLoadOlder, scrollRef]);

  const handleWheelForPagination = React.useCallback(
    (e: React.WheelEvent<HTMLDivElement>) => {
      // Browsers don't dispatch a scroll event when scrollTop is already
      // 0 and the user wheels upward, so onScroll alone misses this case.
      if (e.deltaY < 0 && e.currentTarget.scrollTop <= 0) {
        maybeLoadOlder(e.currentTarget);
      }
    },
    [maybeLoadOlder],
  );

  const hasPendingUserMessages = React.useMemo(
    () =>
      conversationId
        ? pendingMessages.some(
            (message) => message.conversationId === conversationId,
          )
        : false,
    [pendingMessages, conversationId],
  );

  const { key: sessionKey, sessions } = useSessionActivities(conversationId);
  const session = sessions.at(-1);
  const isSessionStarting =
    session?.phase === "pending" || session?.phase === "connecting";
  const hasSendingMessages = pendingMessages.some(
    (message) =>
      message.status === "sending" &&
      conversationId &&
      message.conversationId === conversationId,
  );
  React.useLayoutEffect(() => {
    if (
      session?.phase === "connecting" &&
      conversationWebSocket?.connectionState === "OPEN" &&
      !hasSendingMessages
    ) {
      useSessionActivityStore.getState().complete(sessionKey, session.id);
    }
  }, [
    sessionKey,
    session?.id,
    session?.phase,
    conversationWebSocket?.connectionState,
    hasSendingMessages,
  ]);

  let pendingMessageLabel: string | undefined;
  if (activeConversation?.id === conversationId) {
    if (sandboxStatus === "PAUSED" || sandboxStatus === "STARTING") {
      pendingMessageLabel = t(I18nKey.CHAT_INTERFACE$RESUMING_SANDBOX);
    } else if (
      sandboxStatus === "RUNNING" &&
      conversationWebSocket &&
      conversationWebSocket.connectionState !== "OPEN"
    ) {
      pendingMessageLabel = t(I18nKey.CHAT_INTERFACE$CONNECTING);
    }
  }
  // The message echo confirms delivery. The next execution event can arrive
  // separately, so keep the same feedback after the pending bubble is replaced.
  const awaitingReply = React.useMemo(() => {
    if (isSessionStarting || (pendingMessageLabel && hasSendingMessages))
      return false;
    if (hasSendingMessages) return true;
    const tail = renderableEvents.at(-1);
    if (
      errorMessage ||
      !conversationId ||
      !tail ||
      !isUserMessageEvent(tail) ||
      !confirmedEventIds.has(`${conversationId}:${tail.id}`)
    ) {
      return false;
    }
    // Running, finished, and failed turns are owned by the live event stream
    // once it reports an execution status after this prompt.
    for (let i = allConversationEvents.length - 1; i >= 0; i -= 1) {
      const event = allConversationEvents[i];
      if (event.id === tail.id) return true;
      if (
        isDisplayableErrorEvent(event) ||
        (isConversationStateUpdateEvent(event) &&
          (isAgentStatusConversationStateUpdateEvent(event) ||
            isFullStateConversationStateUpdateEvent(event)))
      ) {
        return false;
      }
    }
    return false;
  }, [
    pendingMessageLabel,
    isSessionStarting,
    hasSendingMessages,
    renderableEvents,
    errorMessage,
    conversationId,
    confirmedEventIds,
    allConversationEvents,
  ]);
  const hideConnectionError =
    pendingMessageLabel !== undefined &&
    errorType === "connection" &&
    !errorCode &&
    errorMessage === SERVER_CONNECTION_ERROR_MESSAGE &&
    pendingMessages.some(
      (message) =>
        message.conversationId === conversationId &&
        message.status === "sending",
    );

  // Show V1 messages immediately if events exist in store (e.g., remount),
  // if the user already has a locally-tracked pending bubble (home-page cloud
  // submit while history/WS catch up), or once loading completes. This
  // replaces the old transition-observation pattern (useState + useEffect
  // watching loading→loaded) which always showed skeleton on remount because
  // local state initialized to false.
  const showConversationMessages =
    allConversationEvents.length > 0 ||
    hasPendingUserMessages ||
    !conversationWebSocket?.isLoadingHistory;

  const isReturningToConversation = !!conversationId;
  // Only show loading skeleton when genuinely loading AND no events in store yet.
  // If events exist (e.g., remount after data was already fetched), skip skeleton.
  const isHistoryLoading = !showConversationMessages;
  const isChatLoading = isHistoryLoading;
  const isComposerDocked = Boolean(composerDockTarget);
  const isMinimalComposer = isComposerDocked || minimalComposer;
  const { prepareSend: prepareEffort, ...effort } = useConversationEffort(
    activeConversation,
    !readOnly && !isArchivedConversation && !isMinimalComposer,
  );

  const handleSendMessage = async (
    content: string,
    originalImages: File[],
    originalFiles: File[],
  ) => {
    // Handle /new command for V1 conversations
    if (readOnly || preparing || effort.isSaving) return;
    if (content.trim() === "/new") {
      if (!conversationId) {
        displayErrorToast(t(I18nKey.CONVERSATION$CLEAR_NO_ID));
        return;
      }
      // The command never reaches the agent, so no echo clears its saved
      // draft; clear it here so the cleared composer stays empty.
      setConversationState(conversationId, { draftMessage: null });
      if (totalEvents === 0) {
        displayErrorToast(t(I18nKey.CONVERSATION$CLEAR_EMPTY));
        return;
      }
      if (isNewConversationPending) {
        return;
      }
      void newConversationCommand(activeConversation?.project_id ?? null);
      return;
    }

    // Capture before attachment conversion/upload can yield to a new edit.
    const draftRevision = conversationId
      ? getConversationDraftRevision(conversationId)
      : undefined;

    // Create mutable copies of the arrays
    const images = [...originalImages];
    const files = [...originalFiles];
    // Validate file sizes before any processing
    const allFiles = [...images, ...files];
    const validation = validateFiles(allFiles);

    if (!validation.isValid) {
      displayErrorToast(`Error: ${validation.errorMessage}`);
      return; // Stop processing if validation fails
    }

    const timestamp = new Date().toISOString();
    let imageUrls: string[];
    let uploadedFiles: string[] = [];
    const needsPreparation = !!prepareEffort || files.length > 0 || images.length > 0;
    if (needsPreparation && conversationId) setPreparingFor(conversationId);
    try {
      if (prepareEffort) await prepareEffort();
      imageUrls = images.length
        ? await Promise.all(images.map(convertImageToBase64))
        : [];
      if (files.length > 0) {
        const result = await uploadFiles({
          conversationId: conversationId!,
          files,
        });
        if (result.skipped_files.length) {
          throw new Error(
            result.skipped_files
              .map((f) => `${f.name}: ${f.reason}`)
              .join("\n"),
          );
        }
        uploadedFiles = result.uploaded_files;
      }
    } catch (error) {
      // The input is cleared synchronously on submit. Restore only the original,
      // still-empty composer, never another conversation or a newer edit.
      const composer = useConversationStore.getState();
      if (
        conversationId &&
        composerId.current === conversationId &&
        getConversationDraftRevision(conversationId) === draftRevision &&
        !composer.files.length &&
        !composer.images.length
      ) {
        composer.restoreMessageToInputIfEmpty(content);
        composer.addFiles(files);
        composer.addImages(images);
      }
      displayErrorToast(
        error instanceof Error
          ? error.message
          : t(I18nKey.CHAT_INTERFACE$FAILED_TO_SEND_MESSAGE),
      );
      return;
    } finally {
      if (needsPreparation)
        setPreparingFor((current) => current === conversationId ? null : current);
    }

    const filePrompt = `${t(I18nKey.CHAT_INTERFACE$AUGMENTED_PROMPT_FILES_TITLE)}: ${uploadedFiles.join("\n\n")}`;
    const prompt =
      uploadedFiles.length > 0 ? `${content}\n\n${filePrompt}` : content;

    // Enqueue the message into the local pending queue with status "sending"
    // so the user immediately sees it in the chat with a faded treatment. The
    // entry is removed when the WebSocket echoes back the corresponding
    // `UserMessageEvent`. If the API call to send the message fails, the entry
    // is flipped to "error" with a retry link.
    const pendingId = enqueuePendingMessage({
      conversationId: conversationId!,
      // Allow a backoff interval for the socket to replay an accepted cold send.
      deliveryTimeoutMs: activeConversation?.runtime_managed
        ? RUNTIME_RECOVERY_TIMEOUT_MS + 45_000
        : undefined,
      // `text` is what the user sees in the bubble; `content` is what we
      // actually hand to the server (the prompt may include an appended
      // "Files uploaded: …" block) and is what the echo will be matched
      // against. They're different when there are file attachments.
      text: content,
      content: prompt,
      draftRevision,
      imageUrls,
      fileUrls: uploadedFiles,
      timestamp,
    });
    // Submitting a new prompt should always pull the chat back to the
    // latest message even if the user had scrolled up. This also re-arms
    // autoScroll so the streamed agent reply auto-follows.
    scrollDomToBottom();
    setMessageToSend("");

    try {
      await send(
        createChatMessage(prompt, imageUrls, uploadedFiles, timestamp),
        pendingId,
      );
    } catch (sendError) {
      const sendErrorMessage =
        sendError instanceof Error
          ? sendError.message
          : t(I18nKey.CHAT_INTERFACE$FAILED_TO_SEND_MESSAGE);
      markPendingMessageError(pendingId, sendErrorMessage);
    }
  };

  // Auto-scroll to bottom when new messages arrive — but only if the user is
  // already pinned to the bottom. Scrolling up to load older events also
  // grows `renderableEvents`, and we don't want to yank the user back to the
  // bottom in that case.
  React.useEffect(() => {
    // If a "load older" was just triggered, restore the scroll position so
    // the conversation appears to extend upward instead of jumping. Gate on the
    // older page having landed (the oldest id changed): an event arriving during
    // the fetch must not consume the restore against the pre-page position, or
    // the page then lands with nothing left to run the second pass.
    if (
      preserveScrollPosition.current &&
      scrollRef.current &&
      oldestEventIdRef.current !== oldestEventIdAtLoadRef.current
    ) {
      const { scrollHeight: prevHeight, scrollTop: prevTop } =
        preserveScrollPosition.current;
      const dom = scrollRef.current;
      const delta = dom.scrollHeight - prevHeight;
      if (delta > 0) {
        dom.scrollTop = prevTop + delta;
      }
      preserveScrollPosition.current = null;
      return;
    }

    if (autoScroll) {
      scrollDomToBottom();
    }
    // Note: We intentionally exclude autoScroll from deps because we only want
    // to scroll when message content changes, not when autoScroll state changes.
  }, [renderableEvents.length, hasPendingUserMessages, scrollDomToBottom]);

  // Second pass for the "load older" restore above. The height delta it applies
  // is exact only while the list is plain; once it virtualizes the prepended
  // rows are still at the estimate in that commit, so the reader lands off by
  // their (measured - estimate) sum. Once the prepended rows have reported
  // their sizes (the virtualizer's total height settles), put the anchored row
  // back at its recorded offset. Gated on the older page having landed, and
  // `restoreScrollAnchor` clears the anchor on the first run, so this fires once
  // per load. The anchor is captured for both list shapes, but the plain path
  // already restored from the height delta and holds no drift, so re-applying it
  // is a no-op.
  React.useLayoutEffect(() => {
    if (!preserveScrollAnchor.current) return;
    if (oldestEventIdRef.current === oldestEventIdAtLoadRef.current) return;
    const id = requestAnimationFrame(restoreScrollAnchor);
    return () => cancelAnimationFrame(id);
  }, [renderableEvents.length, hasPendingUserMessages, restoreScrollAnchor]);

  // Auto-load older events when the chat content doesn't overflow the
  // scroll area (no scrollbar to drag, no wheel events past 0). We
  // re-run only when the rendered list grows or `hasMore` flips, NOT
  // when `maybeLoadOlder` re-creates: the underlying hook's `loadOlder`
  // ref changes whenever its internal `isLoading` toggles, so depending
  // on `maybeLoadOlder` would re-fire the effect on every failed page
  // and tight-loop until the server recovered. Driving off
  // `renderableEvents.length` instead means a successful page (events
  // grow) chains the next request, while a failed page (events
  // unchanged) waits for the user to retry.
  const maybeLoadOlderRef = React.useRef(maybeLoadOlder);
  React.useEffect(() => {
    maybeLoadOlderRef.current = maybeLoadOlder;
  });
  React.useEffect(() => {
    const target = scrollRef.current;
    if (!target || allConversationEvents.length === 0) return;
    // Initial scrolling is scheduled for the next frame, so scrollTop may still be zero.
    if (target.scrollHeight > target.clientHeight + SCROLL_TOP_THRESHOLD_PX)
      return;
    maybeLoadOlderRef.current(target);
  }, [
    allConversationEvents.length,
    renderableEvents.length,
    hasMoreOlderEvents,
  ]);

  // Create a ScrollProvider with the scroll hook values
  const scrollProviderValue = {
    scrollRef,
    autoScroll,
    setAutoScroll,
    scrollDomToBottom,
    hitBottom,
    setHitBottom,
    onChatBodyScroll,
  };

  // Get server status indicator props
  const isStartingStatus =
    curAgentState === AgentState.LOADING || curAgentState === AgentState.INIT;
  const isStopStatus = curAgentState === AgentState.STOPPED;
  const isPausing = curAgentState === AgentState.PAUSED;
  const serverStatusColor = getStatusColor({
    isPausing,
    isStartingStatus,
    isStopStatus,
    curAgentState,
  });
  const serverStatusText = getStatusText({
    isPausing,
    isStartingStatus,
    isStopStatus,
    curAgentState,
    errorMessage,
    t,
  });

  const pendingUserMessages = React.useMemo(
    () => (
      <PendingUserMessages
        pendingLabel={pendingMessageLabel}
        showPendingStatus={
          !isSessionStarting && pendingMessageLabel !== undefined
        }
      />
    ),
    [pendingMessageLabel, isSessionStarting],
  );
  const composer = readOnly ? (
    <p role="status" className="px-4 py-3 text-center text-sm text-muted">
      {t(I18nKey.PROJ$CONVERSATION_VIEW_ONLY)}
    </p>
  ) : (
    <ChatProgressContext.Provider
      value={hasPendingUserMessages || curAgentState === AgentState.RUNNING}
    >
      <ComposerDockedProvider
        enabled={isComposerDocked}
        minimal={isMinimalComposer}
      >
        <InteractiveChatBox
          pending={preparing}
          onSubmit={(content, images, files) => {
            if (isComposerDocked) onDockedComposerSubmit?.();
            return handleSendMessage(content, images, files);
          }}
          disabled={isNewConversationPending || llmBlocked || preparing}
          effort={{
            ...effort,
            disabled: hasSendingMessages,
          }}
          placeholder={
            isMinimalComposer
              ? t(I18nKey.AUTOMATION_SETUP$DOCKED_COMPOSER_PLACEHOLDER)
              : composerPlaceholder
          }
        />
      </ComposerDockedProvider>
    </ChatProgressContext.Provider>
  );
  const dockedOrInlineComposer = composerDockTarget ? (
    <AppearancePortal container={composerDockTarget}>
      {composer}
    </AppearancePortal>
  ) : (
    composer
  );

  return (
    <WorkspaceFilesForChatProvider>
      <ScrollProvider value={scrollProviderValue}>
        <div className={CHAT_BODY_CLASS_NAME} data-testid="chat-interface">
          <div
            ref={setScrollNode}
            data-testid="chat-scroll-container"
            onScroll={(e) => {
              onChatBodyScroll(e.currentTarget);
              maybeLoadOlder(e.currentTarget);
            }}
            onWheel={handleWheelForPagination}
            className={cn(
              CHAT_SCROLL_CLASS_NAME,
              CHAT_SCROLL_BOTTOM_PADDING_CLASS_NAME,
            )}
          >
            {isChatLoading && isReturningToConversation && (
              <ChatMessagesSkeleton />
            )}

            {isChatLoading && !isReturningToConversation && (
              <div
                className="flex justify-center"
                data-testid="loading-spinner"
              >
                <LoadingSpinner size="small" />
              </div>
            )}

            {isLoadingOlderEvents && (
              <div
                className="flex items-center justify-center gap-2 py-3 text-sm text-text-tertiary"
                data-testid="loading-older-events"
              >
                <LoadingSpinner size="small" />
                <span>{t(I18nKey.CHAT_INTERFACE$FETCHING_OLDER_MESSAGES)}</span>
              </div>
            )}

            {/*
             * Render whenever there's anything to display. Previously this
             * was gated on `conversationUserEventsExist`, but with the lazy
             * "50 most recent" REST fetch the initial window may not include
             * any `source: "user"` events (long agent runs between user
             * turns). That left the chat blank, leaving the user nothing to
             * scroll — which is why "scroll up to load older" appeared
             * broken.
             */}
            {/* Switches before the first rendered event go above the list. */}
            <ModelMessages
              conversationId={conversationId}
              anchorEventId={null}
            />

            {showConversationMessages && (
              <Messages
                ref={messagesRef}
                hasOlderEvents={hasMoreOlderEvents}
                onLoadOlder={loadEarlierTurn}
                isLoadingOlder={isLoadingOlderEvents}
                messages={renderableEvents}
                allEvents={allConversationEvents}
                readOnly={readOnly}
                canBranch={
                  !readOnly && activeConversation?.runtime_managed !== true
                }
                pendingMessages={pendingUserMessages}
                pendingSessionId={isSessionStarting ? session?.id : undefined}
                awaitingReply={awaitingReply}
                scrollParent={scrollElement}
              />
            )}
          </div>

          <div className={CHAT_COMPOSER_CLASS_NAME}>
            {preparing && (
              <ActivityIndicator
                label={pendingMessageLabel ?? t(I18nKey.CHAT_INTERFACE$MESSAGE_SENDING)}
              />
            )}
            {recoveryAgentState === AgentState.RUNNING &&
              !sandboxStopped &&
              !errorMessage &&
              !isArchivedConversation &&
              !(pendingMessageLabel && hasPendingUserMessages) &&
              conversationWebSocket && (
                <ConnectionRecoveryNotice
                  state={conversationWebSocket.recoveryState}
                  onRetry={conversationWebSocket.reconnect}
                />
              )}
            {errorMessage && !hideConnectionError && (
              <ErrorMessageBanner
                message={errorMessage}
                code={errorCode}
                classification={errorClassification}
                onDismiss={removeErrorMessage}
                onRetry={
                  errorMessage === SERVER_CONNECTION_ERROR_MESSAGE
                    ? () => conversationWebSocket?.reconnect()
                    : undefined
                }
                onReauth={
                  !readOnly &&
                  (errorClassification?.kind === "auth" ||
                    isAcpAuthErrorCode(errorCode))
                    ? () => navigate("/settings/llm")
                    : undefined
                }
              />
            )}

            {llmBlocked && !isArchivedConversation && (
              <LlmNotConfiguredBanner />
            )}

            {isArchivedConversation ? (
              // Archived / sandbox-error: show a read-only notice in place of
              // the chat input. The conversation history above is still visible.
              <div
                data-testid="archived-conversation-banner"
                className="mx-1 px-4 py-3 rounded-lg bg-surface border border-border-subtle"
              >
                <p className="text-xs font-semibold text-foreground">
                  {sandboxStatus === "ERROR"
                    ? t(I18nKey.CHAT_INTERFACE$ERROR_SANDBOX_TITLE)
                    : t(I18nKey.CHAT_INTERFACE$ARCHIVED_SANDBOX_TITLE)}
                </p>
                <p className="text-xs text-muted mt-0.5">
                  {sandboxStatus === "ERROR"
                    ? t(I18nKey.CHAT_INTERFACE$ERROR_SANDBOX_DESCRIPTION)
                    : t(I18nKey.CHAT_INTERFACE$ARCHIVED_SANDBOX_DESCRIPTION)}
                </p>
              </div>
            ) : (
              <div className="relative">
                <div className="pointer-events-none absolute inset-x-0 bottom-full mb-1 z-20">
                  <div className="flex justify-between relative">
                    <div className="flex items-end gap-1 pointer-events-auto">
                      <ConfirmationModeEnabled />
                      {!sandboxStopped && isStartingStatus && !hasPendingUserMessages && (
                        <ChatStatusIndicator
                          statusColor={serverStatusColor}
                          status={serverStatusText}
                        />
                      )}
                    </div>

                    {!hitBottom ? (
                      <div className="absolute left-1/2 transform -translate-x-1/2 bottom-0 pointer-events-auto">
                        <ScrollToBottomButton onClick={scrollDomToBottom} />
                      </div>
                    ) : null}
                  </div>
                </div>

                {dockedOrInlineComposer}
              </div>
            )}
          </div>
        </div>
      </ScrollProvider>
    </WorkspaceFilesForChatProvider>
  );
}
