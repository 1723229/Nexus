import { useCallback } from "react";
import { CustomChatInput } from "./custom-chat-input";
import { useChatAttachmentUpload } from "#/hooks/chat/use-chat-attachment-upload";
import { AgentState } from "#/types/agent-state";
import { useConversationStore } from "#/stores/conversation-store";
import { useAgentState } from "#/hooks/use-agent-state";
import { partitionImagesForUpload } from "#/components/features/chat/utils/chat-input.utils";

interface InteractiveChatBoxProps {
  home?: boolean;
  pending?: boolean;
  onSubmit: (message: string, images: File[], files: File[]) => void;
  disabled?: boolean;
  placeholder?: string;
  /** Whether the composer saves and restores a draft; see CustomChatInput. */
  persistDraft?: boolean;
}

export function InteractiveChatBox({
  onSubmit,
  home = false,
  pending = false,
  disabled = false,
  placeholder,
  persistDraft = true,
}: InteractiveChatBoxProps) {
  const { images, files, imagesMarkedUploadAsFile, clearAllFiles } =
    useConversationStore();
  const { curAgentState } = useAgentState();

  const { handleUpload } = useChatAttachmentUpload();

  const handleSubmit = useCallback(
    (message: string) => {
      const { imagesToEmbed, imagesAsFiles } = partitionImagesForUpload(
        images,
        imagesMarkedUploadAsFile,
      );
      onSubmit(message, imagesToEmbed, [...files, ...imagesAsFiles]);
      clearAllFiles();
    },
    [images, imagesMarkedUploadAsFile, files, onSubmit, clearAllFiles],
  );

  const isDisabled =
    disabled || curAgentState === AgentState.AWAITING_USER_CONFIRMATION;

  return (
    <div data-testid="interactive-chat-box">
      <CustomChatInput
        home={home}
        pending={pending}
        disabled={isDisabled}
        isNewConversationPending={disabled}
        placeholder={placeholder}
        persistDraft={persistDraft}
        onSubmit={handleSubmit}
        onFilesPaste={handleUpload}
      />
    </div>
  );
}
