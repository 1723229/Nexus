import { useTranslation } from "react-i18next";
import { FolderPlus } from "lucide-react";
import { I18nKey } from "#/i18n/declaration";
import { cn } from "#/utils/utils";

import { NewConversationLauncher } from "./new-conversation-launcher";

const triggerClassName = cn(
  "inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-md",
  "text-muted transition-colors",
  "hover:bg-surface-raised hover:text-contrast",
  "focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-border",
  "disabled:cursor-not-allowed disabled:opacity-50",
);

/** Compact "new conversation" control for the conversation panel header. */
export function ConversationPanelNewThreadPicker() {
  const { t } = useTranslation("nexus");
  return (
    <NewConversationLauncher
      trigger={({ onClick, disabled }) => (
        <button
          type="button"
          className={triggerClassName}
          aria-label={t(I18nKey.SIDEBAR$NEW_CHAT)}
          disabled={disabled}
          data-testid="conversation-panel-new-thread-picker"
          onClick={onClick}
        >
          <FolderPlus
            className="h-4 w-4 shrink-0"
            aria-hidden
            strokeWidth={2}
          />
        </button>
      )}
    />
  );
}
