import type { RefObject } from "react";
import { AgentStatus } from "#/components/features/controls/agent-status";
import { useAgentState } from "#/hooks/use-agent-state";
import { AgentState } from "#/types/agent-state";
import { useComposerDockedMinimal } from "#/context/composer-docked-context";
import { useUnifiedPauseConversation } from "#/hooks/mutation/use-unified-stop-conversation";
import { useOptionalConversationId } from "#/hooks/use-conversation-id";
import { usePauseConversation } from "#/hooks/mutation/use-pause-conversation";
import { useResumeConversation } from "#/hooks/mutation/use-resume-conversation";
import { useActiveConversation } from "#/hooks/query/use-active-conversation";
import { ChatAddFileButton } from "../chat-add-file-button";
import { ChatSendButton } from "../chat-send-button";
import { ChatDictationButton } from "../chat-dictation-button";
import { ContextWindowMeter } from "./context-window-meter";
import { EffortPicker, type EffortPickerProps } from "./effort-picker";

interface ChatInputActionsProps {
  pending?: boolean;
  disabled: boolean;
  effort?: EffortPickerProps;
  canSubmit?: boolean;
  onAddFileClick?: () => void;
  resourceInputRef?: RefObject<HTMLDivElement | null>;
  showButton?: boolean;
  buttonClassName?: string;
  handleSubmit?: () => void;
  onDictationTranscript?: (text: string) => void;
  /** Tracks the text field's editability, not submit availability. */
  isDictationDisabled?: boolean;
}

export function ChatInputActions({
  pending = false,
  disabled,
  effort,
  canSubmit = true,
  onAddFileClick = () => {},
  resourceInputRef,
  showButton = true,
  buttonClassName = "",
  handleSubmit = () => {},
  onDictationTranscript,
  isDictationDisabled = false,
}: ChatInputActionsProps) {
  const isComposerDockedMinimal = useComposerDockedMinimal();
  const unifiedPauseMutation = useUnifiedPauseConversation();
  const pauseConversationMutation = usePauseConversation();
  const resumeConversationMutation = useResumeConversation();
  const { conversationId } = useOptionalConversationId();
  const { data: conversation } = useActiveConversation();
  const sandboxStopped =
    conversation?.runtime_managed === true &&
    (conversation.sandbox_status === "PAUSED" || conversation.sandbox_status === "STARTING");
  const { curAgentState } = useAgentState();
  const stopping =
    showButton && !!conversationId && !sandboxStopped && curAgentState === AgentState.RUNNING;
  const handlePauseAgent = () => {
    if (!conversationId) return;
    pauseConversationMutation.mutate({ conversationId });
  };

  const handleResumeAgentClick = () => {
    if (!conversationId) return;
    resumeConversationMutation.mutate({ conversationId });
  };

  const isPausing =
    unifiedPauseMutation.isPending || pauseConversationMutation.isPending;
  const sendControls = showButton && (
    <>
      {(!stopping || canSubmit) && (
        <ChatSendButton
          key="send"
          buttonClassName={buttonClassName}
          handleSubmit={handleSubmit}
          disabled={
            disabled || !canSubmit || isPausing || effort?.isSaving === true
          }
          isPending={pending}
        />
      )}
      {stopping && (
        <ChatSendButton
          key="stop"
          buttonClassName={buttonClassName}
          handleSubmit={handlePauseAgent}
          disabled={isPausing}
          stopping
          isPending={isPausing}
        />
      )}
    </>
  );

  if (isComposerDockedMinimal) {
    return (
      <div
        data-testid="chat-input-actions-minimal"
        className="w-full min-w-0 flex items-center justify-end gap-2"
      >
        {sendControls}
      </div>
    );
  }

  return (
    <div className="@container w-full min-w-0 flex items-center justify-between gap-2">
      <ChatAddFileButton
        disabled={disabled}
        handleFileIconClick={onAddFileClick}
        resourceInputRef={resourceInputRef}
      />
      <div className="ml-auto flex shrink-0 items-center gap-2">
        {conversationId && !sandboxStopped && (
          <AgentStatus
            stopInComposer={stopping}
            confirmationInChat
            handleStop={handlePauseAgent}
            handleResumeAgent={handleResumeAgentClick}
            disabled={disabled}
            isPausing={isPausing}
          />
        )}
        {effort && (
          <EffortPicker
            {...effort}
            disabled={
              disabled || pending || stopping || isPausing || effort.disabled
            }
          />
        )}
        {!sandboxStopped && <ContextWindowMeter />}
        {onDictationTranscript && (
          <ChatDictationButton
            key={conversationId ?? "new"}
            onTranscript={onDictationTranscript}
            disabled={isDictationDisabled}
          />
        )}
        {sendControls}
      </div>
    </div>
  );
}
