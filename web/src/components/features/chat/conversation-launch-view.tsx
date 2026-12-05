import { useEffect, useRef } from "react";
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
import { useNavigation } from "#/context/navigation-context";

/** What a new conversation shows while its sandbox starts: the first message, then the progress. */
export function ConversationLaunchView({ launchId }: { launchId: string }) {
  const { navigate, currentPath } = useNavigation();
  const launch = useConversationLaunchStore(
    (state) => state.launches[launchId],
  );
  const editing = useRef(false);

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

  // A reload loses the in-memory launch; there is nothing to show then.
  useEffect(() => {
    if (!launch) navigate("/conversations");
  }, [launch, navigate]);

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
              <ChatMessage type="user" message={launch.message} />
              <ConversationStartupProgress
                key={launch.id}
                error={launch.error}
                retryable={launch.retryable}
                onEdit={() => {
                  if (launch.retry)
                    useConversationLaunchStore
                      .getState()
                      .setHomeDraft(launch.retry);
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
                persistDraft={false}
                hasStartedConversation
                onSubmit={() => {}}
              />
            </div>
          </div>
        </ChatProgressContext.Provider>
      </ConversationMain>
    </div>
  );
}
