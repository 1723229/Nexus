import styles from "#/components/features/chat/composer.module.css";
import React, { useEffect, useRef } from "react";
import { useChatInputLogic } from "#/hooks/chat/use-chat-input-logic";
import { useFileHandling } from "#/hooks/chat/use-file-handling";
import { useGripResize } from "#/hooks/chat/use-grip-resize";
import { useChatInputEvents } from "#/hooks/chat/use-chat-input-events";
import { useChatSubmission } from "#/hooks/chat/use-chat-submission";
import { useSlashCommand } from "#/hooks/chat/use-slash-command";
import { useConversationMentionPicker } from "#/hooks/chat/use-conversation-mention-picker";
import { ChatInputGrip } from "./components/chat-input-grip";
import { ChatInputContainer } from "./components/chat-input-container";
import { HiddenFileInput } from "./components/hidden-file-input";
import { useConversationStore } from "#/stores/conversation-store";
import { cn } from "#/utils/utils";
import { ChatResources } from "#/components/features/skills/chat-resources";
import type { EffortPickerProps } from "./components/effort-picker";

export interface CustomChatInputProps {
  home?: boolean;
  pending?: boolean;
  disabled?: boolean;
  isNewConversationPending?: boolean;
  showButton?: boolean;
  /** Overrides the input's default placeholder text. */
  placeholder?: string;
  /**
   * Whether this composer saves and restores a draft. Defaults to true; turn
   * it off for composers that must not share the Home draft.
   */
  persistDraft?: boolean;
  effort?: EffortPickerProps;
  onSubmit: (message: string) => void;
  onFocus?: () => void;
  onBlur?: () => void;
  onFilesPaste?: (
    files: File[],
    options?: import("#/hooks/chat/use-chat-attachment-upload").ChatAttachmentUploadOptions,
  ) => void;
  className?: React.HTMLAttributes<HTMLDivElement>["className"];
  buttonClassName?: React.HTMLAttributes<HTMLButtonElement>["className"];
}

export function CustomChatInput({
  home = false,
  pending = false,
  disabled = false,
  isNewConversationPending = false,
  showButton = true,
  placeholder,
  persistDraft = true,
  effort,
  onSubmit,
  onFocus,
  onBlur,
  onFilesPaste,
  className = "",
  buttonClassName = "",
}: CustomChatInputProps) {
  const [canSubmit, setCanSubmit] = React.useState(false);
  const {
    submittedMessage,
    clearAllFiles,
    setSubmittedMessage,
    images,
    files,
    loadingFiles,
    loadingImages,
  } = useConversationStore();

  // Note: we intentionally do NOT disable the input when the conversation is
  // in an ERROR/STUCK execution state. Users should be able to send a follow-up
  // message to recover the conversation; the message will be delivered
  // immediately via the WebSocket if connected, or queued via REST otherwise.
  const isDisabled = disabled;
  const submitBlocked = isDisabled || effort?.isSaving === true;

  // Always call the latest `onSubmit` without making the effect re-run when
  // its identity changes. `onSubmit` (typically `handleSendMessage`) is a
  // fresh function on every parent render, and the parent re-renders
  // whenever the pending-message queue updates synchronously inside
  // `onSubmit` itself. Listing it in the dep array caused the effect to
  // fire twice — once for the original submit and again from the
  // mid-submit re-render, before `setSubmittedMessage(null)` was applied —
  // producing a duplicate "Sending…" bubble.
  const onSubmitRef = useRef(onSubmit);
  useEffect(() => {
    onSubmitRef.current = onSubmit;
  }, [onSubmit]);

  // Listen to submittedMessage state changes
  useEffect(() => {
    if (!submittedMessage || submitBlocked) {
      return;
    }
    onSubmitRef.current(submittedMessage);
    setSubmittedMessage(null);
  }, [submittedMessage, submitBlocked, setSubmittedMessage]);

  // Custom hooks
  const { chatInputRef, messageToSend, checkIsContentEmpty, saveDraft } =
    useChatInputLogic({ persistDraft });

  const syncCanSubmit = React.useCallback(() => {
    const text = chatInputRef.current?.innerText ?? "";
    const hasAttachments = images.length > 0 || files.length > 0;
    setCanSubmit(
      !loadingFiles.length &&
        !loadingImages.length &&
        (text.trim().length > 0 || hasAttachments),
    );
  }, [chatInputRef, images, files, loadingFiles.length, loadingImages.length]);

  const {
    fileInputRef,
    chatContainerRef,
    isDragOver,
    handleFileIconClick,
    handleFileInputChange,
    handleDragOver,
    handleDragLeave,
    handleDrop,
  } = useFileHandling(onFilesPaste);

  const {
    canResize,
    smartResize,
    handleGripMouseDown,
    handleGripTouchStart,
    increaseHeightForEmptyContent,
    resetManualResize,
  } = useGripResize(
    chatInputRef as React.RefObject<HTMLDivElement | null>,
    messageToSend,
  );

  const { handleSubmit } = useChatSubmission(
    chatInputRef as React.RefObject<HTMLDivElement | null>,
    fileInputRef as React.RefObject<HTMLInputElement | null>,
    smartResize,
    onSubmit,
    resetManualResize,
  );
  const handleSubmitAndSync = React.useCallback(() => {
    if (submitBlocked) return;
    handleSubmit();
    syncCanSubmit();
  }, [handleSubmit, submitBlocked, syncCanSubmit]);

  const { handleInput, handlePaste, handleKeyDown, handleBlur, handleFocus } =
    useChatInputEvents(
      chatInputRef as React.RefObject<HTMLDivElement | null>,
      smartResize,
      increaseHeightForEmptyContent,
      () => checkIsContentEmpty() && !images.length && !files.length,
      onFocus,
      onBlur,
    );

  const {
    isMenuOpen: isSlashMenuOpen,
    filteredItems: slashItems,
    selectedIndex: slashSelectedIndex,
    updateSlashMenu,
    selectItem: selectSlashItem,
    handleSlashKeyDown,
    closeMenu: closeSlashMenu,
    restoreTags: restoreSkillTags,
    setSelectedIndex: setSlashSelectedIndex,
  } = useSlashCommand(chatInputRef as React.RefObject<HTMLDivElement | null>);

  const {
    isMenuOpen: isMentionMenuOpen,
    items: mentionItems,
    selectedIndex: mentionSelectedIndex,
    updateMentionMenu,
    selectItem: selectMentionItem,
    handleMentionKeyDown,
    closeMenu: closeMentionMenu,
  } = useConversationMentionPicker(
    chatInputRef as React.RefObject<HTMLDivElement | null>,
  );

  useEffect(() => clearAllFiles, [clearAllFiles]);
  useEffect(() => {
    restoreSkillTags();
    smartResize();
    syncCanSubmit();
  }, [restoreSkillTags, messageToSend, smartResize, syncCanSubmit]);
  useEffect(() => {
    if (messageToSend?.target === "home") saveDraft();
  }, [messageToSend, saveDraft]);
  return (
    <div className={cn("w-full", className)}>
      {/* Hidden file input */}
      <HiddenFileInput
        fileInputRef={fileInputRef}
        onChange={handleFileInputChange}
      />

      {/* Container with grip */}
      <div className={styles.frame}>
        <ChatInputGrip
          canResize={canResize}
          handleGripMouseDown={handleGripMouseDown}
          handleGripTouchStart={handleGripTouchStart}
        />

        <ChatInputContainer
          pending={pending}
          leading={home && <ChatResources inputRef={chatInputRef} />}
          chatContainerRef={chatContainerRef}
          isDragOver={isDragOver}
          disabled={isDisabled}
          effort={effort}
          canSubmit={canSubmit}
          isNewConversationPending={isNewConversationPending}
          showButton={showButton}
          buttonClassName={buttonClassName}
          chatInputRef={chatInputRef}
          placeholder={placeholder}
          handleFileIconClick={handleFileIconClick}
          handleSubmit={handleSubmitAndSync}
          onDragOver={handleDragOver}
          onDragLeave={handleDragLeave}
          onDrop={handleDrop}
          onInput={() => {
            handleInput();
            updateSlashMenu();
            updateMentionMenu();
            saveDraft();
            syncCanSubmit();
          }}
          onPaste={handlePaste}
          onKeyDown={(e) => {
            if (e.nativeEvent.isComposing || e.nativeEvent.keyCode === 229)
              return;
            if (handleSlashKeyDown(e)) return;
            if (handleMentionKeyDown(e)) return;
            handleKeyDown(e, submitBlocked, handleSubmitAndSync);
          }}
          onFocus={handleFocus}
          onBlur={() => {
            handleBlur();
            closeSlashMenu();
            closeMentionMenu();
            syncCanSubmit();
          }}
          isSlashMenuOpen={isSlashMenuOpen}
          slashItems={slashItems}
          slashSelectedIndex={slashSelectedIndex}
          onSlashHover={setSlashSelectedIndex}
          onSlashSelect={selectSlashItem}
          isMentionMenuOpen={isMentionMenuOpen}
          mentionItems={mentionItems}
          mentionSelectedIndex={mentionSelectedIndex}
          onMentionSelect={selectMentionItem}
        />
      </div>
    </div>
  );
}
