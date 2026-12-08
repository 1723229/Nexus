import styles from "#/components/features/chat/composer.module.css";
import React from "react";
import { DragOver } from "../drag-over";
import { UploadedFiles } from "../uploaded-files";
import { ChatInputRow } from "./chat-input-row";
import { ChatInputActions } from "./chat-input-actions";
import { SlashCommandMenu } from "./slash-command-menu";
import { ConversationMentionMenu } from "./conversation-mention-menu";
import { SlashCommandItem } from "#/hooks/chat/use-slash-command";
import { ConversationMentionItem } from "#/hooks/chat/use-conversation-mention-picker";
import { insertTextAtCaret } from "../utils/chat-input.utils";
import type { EffortPickerProps } from "./effort-picker";

interface ChatInputContainerProps {
  leading?: React.ReactNode;
  pending?: boolean;
  chatContainerRef: React.RefObject<HTMLDivElement | null>;
  isDragOver: boolean;
  disabled: boolean;
  effort?: EffortPickerProps;
  canSubmit: boolean;
  isNewConversationPending?: boolean;
  showButton: boolean;
  buttonClassName: string;
  chatInputRef: React.RefObject<HTMLDivElement | null>;
  placeholder?: string;
  handleFileIconClick: (isDisabled: boolean) => void;
  handleSubmit: () => void;
  onDragOver: (e: React.DragEvent, isDisabled: boolean) => void;
  onDragLeave: (e: React.DragEvent, isDisabled: boolean) => void;
  onDrop: (e: React.DragEvent, isDisabled: boolean) => void;
  onInput: () => void;
  onPaste: (e: React.ClipboardEvent) => void;
  onKeyDown: (e: React.KeyboardEvent) => void;
  onFocus?: () => void;
  onBlur?: () => void;
  isSlashMenuOpen?: boolean;
  slashItems?: SlashCommandItem[];
  slashSelectedIndex?: number;
  onSlashHover?: (index: number) => void;
  onSlashSelect?: (item: SlashCommandItem) => void;
  isMentionMenuOpen?: boolean;
  mentionItems?: ConversationMentionItem[];
  mentionSelectedIndex?: number;
  onMentionSelect?: (item: ConversationMentionItem) => void;
}

export function ChatInputContainer({
  leading,
  pending = false,
  chatContainerRef,
  isDragOver,
  disabled,
  effort,
  canSubmit,
  isNewConversationPending = false,
  showButton,
  buttonClassName,
  chatInputRef,
  placeholder,
  handleFileIconClick,
  handleSubmit,
  onDragOver,
  onDragLeave,
  onDrop,
  onInput,
  onPaste,
  onKeyDown,
  onFocus,
  onBlur,
  isSlashMenuOpen = false,
  slashItems = [],
  slashSelectedIndex = 0,
  onSlashHover,
  onSlashSelect,
  isMentionMenuOpen = false,
  mentionItems = [],
  mentionSelectedIndex = 0,
  onMentionSelect,
}: ChatInputContainerProps) {
  return (
    <div
      ref={chatContainerRef}
      data-testid="composer-surface"
      className={styles.surface}
      onDragOver={(e) => onDragOver(e, disabled)}
      onDragLeave={(e) => onDragLeave(e, disabled)}
      onDrop={(e) => onDrop(e, disabled)}
    >
      {/* Drag Over UI */}
      {isDragOver && <DragOver />}

      <UploadedFiles />
      {leading}

      {/* Wrapper so the slash menu anchors just above the input row,
          not above the entire (possibly resized) container */}
      <div className="relative w-full">
        {isSlashMenuOpen && onSlashSelect && (
          <SlashCommandMenu
            items={slashItems}
            selectedIndex={slashSelectedIndex}
            onHover={onSlashHover}
            onSelect={onSlashSelect}
          />
        )}
        {isMentionMenuOpen && onMentionSelect && (
          <ConversationMentionMenu
            items={mentionItems}
            selectedIndex={mentionSelectedIndex}
            onSelect={onMentionSelect}
          />
        )}

        <ChatInputRow
          chatInputRef={chatInputRef}
          isNewConversationPending={isNewConversationPending}
          placeholder={placeholder}
          onInput={onInput}
          onPaste={onPaste}
          onKeyDown={onKeyDown}
          onFocus={onFocus}
          onBlur={onBlur}
        />
      </div>

      <ChatInputActions
        pending={pending}
        disabled={disabled}
        effort={effort}
        canSubmit={canSubmit}
        onAddFileClick={() => handleFileIconClick(disabled)}
        resourceInputRef={leading ? chatInputRef : undefined}
        showButton={showButton}
        buttonClassName={buttonClassName}
        handleSubmit={handleSubmit}
        onDictationTranscript={(text) =>
          insertTextAtCaret(chatInputRef.current, text)
        }
        isDictationDisabled={isNewConversationPending}
      />
    </div>
  );
}
