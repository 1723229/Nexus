import { ConversationPanel } from "#/components/features/conversation-panel/conversation-panel";

interface SidebarConversationListProps {
  /**
   * Whether the surrounding sidebar rail is rendering in its collapsed icon-
   * only variant. Passed from `SidebarRailBody` so the mobile drawer (which
   * renders an expanded rail regardless of the persisted desktop state) can
   * force this list back on.
   */
  collapsed: boolean;
}

/**
 * Conversation list section rendered inside the sidebar nav. The list itself
 * scrolls independently from the rest of the nav; it is left out of the
 * collapsed rail.
 */
export function SidebarConversationList({
  collapsed,
}: SidebarConversationListProps) {
  if (collapsed) {
    return null;
  }

  return (
    <div className="mt-4 flex min-h-0 flex-1 flex-col">
      <ConversationPanel />
    </div>
  );
}
