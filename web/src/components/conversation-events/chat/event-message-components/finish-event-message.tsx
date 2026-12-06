import { ActionEvent } from "#/types/agent-server/core";
import { FinishAction } from "#/types/agent-server/core/base/action";
import { ChatMessage } from "../../../features/chat/chat-message";
import {
  MessageReactions,
  useMessageReactions,
} from "../../../features/chat/message-reactions";
import {
  MessageEditedMark,
  useMessageEdit,
} from "../../../features/chat/message-edits";
import { splitInlineThink } from "../event-thought-helpers";
import { CriticResultDisplay } from "./critic-result-display";

interface FinishEventMessageProps {
  event: ActionEvent<FinishAction>;
  replyText?: string;
  replyPartial?: boolean;
}

export function FinishEventMessage({
  event,
  replyText,
  replyPartial,
}: FinishEventMessageProps) {
  const reactions = useMessageReactions(event.id, "agent");
  const editedText = useMessageEdit(event.id);
  const { message } = splitInlineThink(
    editedText ?? event.action.message.trim(),
  );

  return (
    <>
      <ChatMessage
        type="agent"
        message={message}
        timestamp={event.timestamp}
        reply={
          replyText
            ? { id: event.id, text: replyText, partial: replyPartial }
            : undefined
        }
      >
        {editedText !== undefined && <MessageEditedMark />}
        {reactions.visible && <MessageReactions state={reactions} />}
      </ChatMessage>
      {event.critic_result != null && (
        <CriticResultDisplay criticResult={event.critic_result} />
      )}
    </>
  );
}
