import { useEffect, useRef } from "react";
import { Paperclip } from "lucide-react";
import { ChatMessage } from "./chat-message";
import { InteractiveChatBox } from "./interactive-chat-box";
import { ConversationStartupProgress } from "./conversation-startup-progress";
import { ConversationMain } from "../conversation/conversation-main/conversation-main";
import { ChatProgressContext } from "#/context/chat-progress-context";
import {
  CHAT_BODY_CLASS_NAME,
  CHAT_SCROLL_CLASS_NAME,
  CHAT_COMPOSER_CLASS_NAME,
} from "./chat-layout";
import { useConversationLaunchStore } from "#/stores/conversation-launch-store";
import { useConversationStore } from "#/stores/conversation-store";
import { useConversationProjectFilter } from "#/stores/conversation-project-filter-store";
import { useResourceChoices } from "#/stores/resource-choices";
import { useNavigation } from "#/context/navigation-context";
import { useConversationWebSocket } from "#/contexts/conversation-websocket-context";

/** What a new conversation shows while its sandbox starts: the first message, then the progress. */
export function ConversationLaunchView({ launchId }: { launchId: string }) {
  const { navigate, currentPath } = useNavigation();
  const launch = useConversationLaunchStore(
    (state) => state.launches[launchId],
  );
  const editing = useRef(false);
  const socket = useConversationWebSocket();
  const socketReady =
    socket?.isHistoryReady && socket.mainConnectionState === "OPEN";

  useEffect(() => {
    if (socketReady)
      useConversationLaunchStore.getState().update(launchId, { socketReady });
  }, [launchId, socketReady]);

  useEffect(
    () => () => {
      if (editing.current)
        useConversationLaunchStore.getState().remove(launchId);
    },
    [launchId],
  );

  // Follow the launch only while the user is still on it; they may have
  // opened another conversation from the sidebar while the sandbox started.
  useEffect(() => {
    if (!launch?.targetId) return;
    if (currentPath !== `/conversations/${launchId}`) return;
    navigate(`/conversations/${launch.targetId}`, { replace: true });
  }, [launch?.targetId, launchId, navigate, currentPath]);

  // A reload loses the in-memory launch; only the temporary route is then empty.
  useEffect(() => {
    if (!launch && currentPath === `/conversations/${launchId}`)
      navigate("/conversations");
  }, [launch, launchId, currentPath, navigate]);

  if (!launch) return null;

  return (
    <div
      className="flex h-full min-h-0 flex-col"
      data-testid="conversation-launch-view"
    >
      <ConversationMain>
        <ChatProgressContext.Provider value>
          <div className={CHAT_BODY_CLASS_NAME}>
            <div className={CHAT_SCROLL_CLASS_NAME}>
              <ChatMessage type="user" message={launch.message}>
                {launch.attachmentNames.length > 0 && (
                  <ul className="flex max-w-full flex-wrap gap-2">
                    {launch.attachmentNames.map((name) => (
                      <li
                        key={name}
                        className="flex min-w-0 items-center gap-2 text-sm"
                      >
                        <Paperclip
                          size={15}
                          className="shrink-0 text-muted"
                          aria-hidden
                        />
                        <span className="truncate">{name}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </ChatMessage>
              <ConversationStartupProgress
                key={launch.id}
                error={launch.error}
                retryable={launch.retryable}
                onEdit={() => {
                  if (launch.retry) {
                    const projectId = launch.retry.projectId ?? null;
                    useConversationProjectFilter.getState().select(projectId);
                    useResourceChoices.setState({ choices: launch.retry.choices ?? [] });
                    useConversationLaunchStore
                      .getState()
                      .setHomeDraft(projectId, launch.retry);
                  }
                  useConversationStore
                    .getState()
                    .setMessageToSend(launch.message, "home");
                  editing.current = true;
                  navigate("/conversations");
                }}
              />
            </div>
            <div className={CHAT_COMPOSER_CLASS_NAME}>
              <InteractiveChatBox
                disabled
                pending={!launch.error}
                persistDraft={false}
                onSubmit={() => {}}
              />
            </div>
          </div>
        </ChatProgressContext.Provider>
      </ConversationMain>
    </div>
  );
}
