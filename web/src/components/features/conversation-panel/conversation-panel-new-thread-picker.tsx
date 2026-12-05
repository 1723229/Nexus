import { useTranslation } from "react-i18next";
import { FolderPlus } from "lucide-react";
import { I18nKey } from "#/i18n/declaration";
import { cn } from "#/utils/utils";
import React from "react";
import { useCreateConversation } from "#/hooks/mutation/use-create-conversation";
import { useNavigation } from "#/context/navigation-context";
import { ConversationWorkspaceDialog } from "#/components/features/project-registry/conversation-workspace-dialog";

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
  const ariaLabel = t(I18nKey.PROJ$CHOOSE_WORKSPACE);
  const [open, setOpen] = React.useState(false);
  const create = useCreateConversation();
  const { navigate } = useNavigation();

  return (
    <>
      <button
        type="button"
        className={triggerClassName}
        aria-label={ariaLabel}
        disabled={create.isPending}
        data-testid="conversation-panel-new-thread-picker"
        onClick={() => setOpen(true)}
      >
        <FolderPlus className="h-4 w-4 shrink-0" aria-hidden strokeWidth={2} />
      </button>
      {open && (
        <ConversationWorkspaceDialog
          pending={create.isPending}
          onClose={() => setOpen(false)}
          onSelect={(projectId) =>
            create.mutate(
              { projectId, entryPoint: "sidebar_new_conversation" },
              {
                onSuccess: (result) => {
                  setOpen(false);
                  navigate(`/conversations/${result.conversation_id}`);
                },
              },
            )
          }
        />
      )}
    </>
  );
}
