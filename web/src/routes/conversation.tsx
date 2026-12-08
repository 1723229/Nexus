import React from "react";
import { useNavigate, useLocation } from "react-router";
import { useTranslation } from "react-i18next";
import { getApiErrorMessage } from "#/utils/api-error-message";

import { useConversationId } from "#/hooks/use-conversation-id";
import { useConversationPanelRoute } from "#/hooks/use-conversation-panel-route";
import { useAgentStore } from "#/stores/agent-store";
import { useConversationStateStore } from "#/stores/conversation-state-store";
import { useActiveBackendContext } from "#/contexts/active-backend-context";
import {
  clearLastConversationId,
  setLastConversationId,
} from "#/api/backend-registry/last-conversation-store";
import { readBackendSelectionFromUrl } from "#/api/backend-registry/url-selection";
import { AgentState } from "#/types/agent-state";

import { EventHandler } from "../wrapper/event-handler";

import { useActiveConversation } from "#/hooks/query/use-active-conversation";

import { displayErrorToast } from "#/utils/custom-toast-handlers";
import { useIsAuthed } from "#/hooks/query/use-is-authed";
import { ConversationMain } from "#/components/features/conversation/conversation-main/conversation-main";
import { ConversationMobilePanelPage } from "#/components/features/conversation/conversation-main/conversation-mobile-panel-page";

import { WebSocketProviderWrapper } from "#/contexts/websocket-provider-wrapper";
import { useErrorMessageStore } from "#/stores/error-message-store";
import { I18nKey } from "#/i18n/declaration";
import {
  CONVERSATION_LAUNCH_PREFIX,
  useConversationLaunchStore,
} from "#/stores/conversation-launch-store";
import { ConversationLaunchView } from "#/components/features/chat/conversation-launch-view";
import { ConversationOpening } from "#/components/features/conversation/conversation-opening";
import { useConversationProjectFilter } from "#/stores/conversation-project-filter-store";

function RuntimeFailure({
  error,
  onRetry,
}: {
  error: unknown;
  onRetry: () => void;
}) {
  const { t } = useTranslation("nexus");

  return (
    <div role="alert" className="m-auto flex flex-col items-center gap-2">
      {getApiErrorMessage(error, t(I18nKey.CONVERSATION$OPEN_FAILED))}
      <button type="button" onClick={onRetry}>
        {t(I18nKey.CHAT_INTERFACE$MESSAGE_RETRY)}
      </button>
    </div>
  );
}

function AppContent() {
  const { t } = useTranslation("nexus");
  const { conversationId } = useConversationId();
  const showsMobilePanelPage = useConversationPanelRoute(conversationId);
  const launch = useConversationLaunchStore((state) =>
    Object.values(state.launches).find(
      (entry) => entry.targetId === conversationId,
    ),
  );
  const pendingLaunch = launch && !launch.sent ? launch.id : undefined;
  React.useEffect(() => {
    if (launch?.sent) useConversationLaunchStore.getState().remove(launch.id);
  }, [launch]);

  // The conversationId in the URL belongs to whichever backend was active
  // when the route arrived at it, unless the URL pins its owner with
  // `?backend=`. If the user switches backends while this route is still
  // mounted, the id is meaningless under the new backend — disable the
  // active-conversation fetch (and its 404 toast) so we don't fire a request
  // that the BackendSelector's redirect will immediately navigate away from
  // anyway. A navigation that lands on a conversation of the new backend
  // (switching DigitalOcean sessions goes straight to one) re-anchors the
  // owner instead of staying blank until a remount. Mirrors the same guard
  // in `routes/automation-detail.tsx`.
  const { backends, active } = useActiveBackendContext();
  const navigate = useNavigate();
  const location = useLocation();
  const owner = React.useRef({
    conversationId,
    backendId: active.backend.id,
  });
  const pinned = readBackendSelectionFromUrl(backends, location.search);
  const isPinnedToActive = pinned?.backendId === active.backend.id;
  if (owner.current.conversationId !== conversationId || isPinnedToActive) {
    owner.current = {
      conversationId,
      backendId: active.backend.id,
    };
  }
  const backendChanged = owner.current.backendId !== active.backend.id;

  const metadata = useActiveConversation();
  const { data: conversation, isSuccess } = metadata;
  const projectId = conversation?.project_id;
  React.useEffect(() => {
    if (!backendChanged && projectId !== undefined)
      useConversationProjectFilter.getState().select(projectId);
  }, [backendChanged, conversationId, projectId]);
  const { data: isAuthed } = useIsAuthed();
  const resetConversationRuntimeState = useConversationStateStore(
    (state) => state.reset,
  );
  const setCurrentAgentState = useAgentStore(
    (state) => state.setCurrentAgentState,
  );
  const removeErrorMessage = useErrorMessageStore(
    (state) => state.removeErrorMessage,
  );

  const resetForConversation = React.useRef<string | null>(null);

  // Per-conversation UI/runtime resets. The event store is cleared separately,
  // inside ConversationWebSocketProvider, so the clear is ordered *before* the
  // preloaded-history re-seed (see the note there) — clearing it here would run
  // too late and wipe the freshly seeded history on a conversation switch.
  React.useEffect(() => {
    if (resetForConversation.current === conversationId) return;
    resetForConversation.current = conversationId;
    resetConversationRuntimeState();
    setCurrentAgentState(AgentState.LOADING);
    removeErrorMessage();
  }, [
    conversationId,
    resetConversationRuntimeState,
    setCurrentAgentState,
    removeErrorMessage,
  ]);

  // The BackendSelector is in the middle of redirecting us away from
  // this route — don't toast/navigate based on a 404 that's just
  // "this id doesn't exist on the new backend".
  const ownerLookupMissed =
    isSuccess && !!isAuthed && !backendChanged && !conversation;

  // The miss is reported once per conversation id. The effect below also
  // depends on `navigate` and `t`, whose identities can change after the
  // toast and before the redirect lands (a lazy chunk or translation bundle
  // finishing), and each re-run would otherwise toast the same miss again.
  const reportedMissRef = React.useRef<string | null>(null);

  React.useEffect(() => {
    if (!ownerLookupMissed) {
      reportedMissRef.current = null;
      return;
    }
    if (reportedMissRef.current === conversationId) return;
    reportedMissRef.current = conversationId ?? null;
    // Clear the per-backend "last selected" slot so the next switch
    // to this backend doesn't try to revisit a stale id.
    clearLastConversationId(active.backend.id);
    displayErrorToast(t(I18nKey.CONVERSATION$NOT_EXIST_OR_NO_PERMISSION));
    navigate("/conversations");
  }, [ownerLookupMissed, conversationId, navigate, t, active.backend.id]);

  // Remember the most recently selected conversation for the current
  // backend so flipping back to this backend later restores the
  // user to where they left off. Skip while a backend switch is in
  // flight: the id in the URL is from the previous backend and would
  // otherwise overwrite the new backend's memory.
  React.useEffect(() => {
    if (backendChanged) return;
    if (!conversationId) return;
    setLastConversationId(active.backend.id, conversationId);
  }, [conversationId, backendChanged, active.backend.id]);

  // A backend switch is in flight (BackendSelector flips the active backend
  // and redirects to /conversations on the next tick). The conversationId in
  // the URL belongs to the *previous* backend, so unmount the whole
  // conversation subtree now — before any per-conversation query (history,
  // metrics, sub-conversations, runtime info, …) re-fires against a backend
  // the id is foreign to. Those foreign fetches fail response validation and
  // surface "agent server returned data this UI does not understand". This is
  // deterministic regardless of the navigate-vs-setActive render race: React
  // re-renders this parent before its children, so returning null removes them
  // before they can issue the request.
  if (backendChanged) {
    return null;
  }

  if (metadata.isError) {
    return (
      <RuntimeFailure
        error={metadata.error}
        onRetry={() => void metadata.refetch()}
      />
    );
  }
  if (!conversation) {
    return pendingLaunch ? (
      <ConversationLaunchView launchId={pendingLaunch} />
    ) : (
      <ConversationOpening />
    );
  }
  return (
    <WebSocketProviderWrapper conversationId={conversationId}>
      <EventHandler>
        <div data-testid="app-route" className="flex h-full min-h-0 flex-col">
          {pendingLaunch ? (
            <ConversationLaunchView launchId={pendingLaunch} />
          ) : showsMobilePanelPage ? (
            <ConversationMobilePanelPage
              onNavigateBack={() =>
                navigate(`/conversations/${conversationId}`)
              }
            />
          ) : (
            <ConversationMain />
          )}
        </div>
      </EventHandler>
    </WebSocketProviderWrapper>
  );
}

export function ConversationView() {
  const { conversationId } = useConversationId();
  if (conversationId.startsWith(CONVERSATION_LAUNCH_PREFIX))
    return <ConversationLaunchView launchId={conversationId} />;
  return <AppContent />;
}

export default ConversationView;
