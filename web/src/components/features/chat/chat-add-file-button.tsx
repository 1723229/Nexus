import styles from "#/components/features/chat/composer.module.css";
import React from "react";
import { useResourceChoices } from "#/stores/resource-choices";
import { Paperclip, Plus, Blocks } from "lucide-react";
import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";
import { cn } from "#/utils/utils";
import { useOptionalConversationId } from "#/hooks/use-conversation-id";
import { useActiveConversation } from "#/hooks/query/use-active-conversation";
import { useCloseOnEscape } from "#/hooks/use-close-on-escape";
import { useConversationNameContextMenu } from "#/hooks/use-conversation-name-context-menu";
import { ToolsContextMenu } from "#/components/features/controls/tools-context-menu";
import { SystemMessageModal } from "#/components/features/conversation-panel/system-message-modal";
import { ResourcePicker } from "#/components/features/skills/chat-resources";
import { focusContentEditableAtEnd } from "./utils/chat-input.utils";

export interface ChatAddFileButtonProps {
  handleFileIconClick: () => void;
  disabled?: boolean;
  resourceInputRef?: React.RefObject<HTMLDivElement | null>;
}

export function ChatAddFileButton({
  handleFileIconClick,
  disabled = false,
  resourceInputRef,
}: ChatAddFileButtonProps) {
  const { t } = useTranslation("nexus");
  const { conversationId } = useOptionalConversationId();
  const { data: conversation } = useActiveConversation();
  const [menuOpen, setMenuOpen] = React.useState(false);
  const [pickerOpen, setPickerOpen] = React.useState(false);
  const requestPicker = !!resourceInputRef && pickerOpen;
  const triggerRef = React.useRef<HTMLButtonElement>(null);
  useCloseOnEscape(menuOpen, () => setMenuOpen(false), triggerRef);

  const {
    handleShowAgentTools,
    systemModalVisible,
    setSystemModalVisible,
    systemMessage,
    shouldShowAgentTools,
  } = useConversationNameContextMenu({
    conversationId: conversationId ?? undefined,
    executionStatus: conversation?.execution_status,
    showOptions: true,
    onContextMenuToggle: setMenuOpen,
  });

  const handleClick = (event: React.MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
    event.stopPropagation();
    if (disabled) return;
    if (pickerOpen) {
      setPickerOpen(false);
      return;
    }
    setMenuOpen((open) => !open);
  };

  return (
    <div className="relative">
      <button
        ref={triggerRef}
        type="button"
        className={cn(
          styles.tool,
          disabled ? "cursor-not-allowed text-text-subtle" : undefined,
          menuOpen && !disabled && "text-contrast bg-contrast/10",
        )}
        aria-label={t(I18nKey.CHAT_INTERFACE$PLUS_MENU)}
        aria-expanded={menuOpen || requestPicker}
        aria-haspopup={requestPicker ? "dialog" : "menu"}
        data-testid="chat-plus-button"
        onClick={handleClick}
        disabled={disabled}
      >
        <span className="flex h-full w-full items-center justify-center">
          <Plus size={16} strokeWidth={2} />
        </span>
      </button>

      {menuOpen && (
        <ToolsContextMenu
          onClose={() => setMenuOpen(false)}
          onShowAgentTools={handleShowAgentTools}
          shouldShowAgentTools={shouldShowAgentTools}
          footerActions={[
            ...(resourceInputRef
              ? [
                  {
                    testId: "choose-chat-resources",
                    icon: <Blocks className="size-4" aria-hidden />,
                    label: t(I18nKey.RESOURCE$SKILLS_AND_MCP),
                    onClick: () => setPickerOpen(true),
                  },
                ]
              : []),
            {
              testId: "add-files-and-images-button",
              icon: (
                <Paperclip
                  className="h-4 w-4 shrink-0"
                  strokeWidth={2}
                  aria-hidden
                />
              ),
              label: t(I18nKey.CHAT_INTERFACE$ADD_FILES_AND_IMAGES),
              onClick: handleFileIconClick,
            },
          ]}
        />
      )}

      {requestPicker && (
        <ResourcePicker
          triggerRef={triggerRef}
          onClose={() => setPickerOpen(false)}
          onPick={(choice, prompt) => {
            useResourceChoices.getState().add(choice);
            setPickerOpen(false);
            const input = resourceInputRef?.current;
            if (input && prompt && !input.textContent?.trim()) {
              input.textContent = prompt;
              input.dispatchEvent(new Event("input", { bubbles: true }));
            }
            focusContentEditableAtEnd(input ?? null);
          }}
        />
      )}

      <SystemMessageModal
        isOpen={systemModalVisible}
        onClose={() => setSystemModalVisible(false)}
        systemMessage={systemMessage || null}
      />
    </div>
  );
}
