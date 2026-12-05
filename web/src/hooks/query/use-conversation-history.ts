import { useQuery } from "@tanstack/react-query";
import { getActiveBackend } from "#/api/backend-registry/active-store";
import { useUserConversation } from "#/hooks/query/use-user-conversation";
import { conversationHistoryQueryOptions } from "./conversation-history-query-options";

export {
  INITIAL_HISTORY_PAGE_SIZE,
  getConversationHistoryScope,
  type ConversationHistoryPage,
} from "./conversation-history-query-options";

export const useConversationHistory = (conversationId?: string) => {
  const { data: conversation } = useUserConversation(conversationId ?? null);
  return useQuery(
    conversationHistoryQueryOptions(
      conversationId,
      conversation,
      getActiveBackend(),
    ),
  );
};
