import { useEffect, useMemo, useRef } from "react";
import { useQueryClient } from "@tanstack/react-query";
import NexusConversationService from "#/api/nexus-conversation/nexus-conversation.api";
import type { AppConversation } from "#/api/conversation-service/agent-server-conversation-service.types";
import { useActiveBackend } from "#/contexts/active-backend-context";
import { useEventStore } from "#/stores/use-event-store";
import { isUserMessageEvent } from "#/types/agent-server/type-guards";
import { shouldRenderEvent } from "#/components/conversation-events/chat/event-content-helpers/should-render-event";
import { parseMessageFromEvent } from "#/components/conversation-events/chat/event-content-helpers/parse-message-from-event";
import { titleFromFirstMessage } from "#/utils/conversation-title";
import { CONVERSATION_QUERY_KEYS } from "./query/query-keys";

/** Only use the first question after the beginning of the transcript is loaded. */
export function useHistoryConversationTitle(conversationId?: string | null) {
  const first = useEventStore((state) =>
    conversationId &&
    state.loadedConversationId === conversationId &&
    state.historyPagination?.hasMore === false
      ? state.events.find(
          (event) =>
            event.source === "user" &&
            isUserMessageEvent(event) &&
            shouldRenderEvent(event),
        )
      : undefined,
  );
  return useMemo(
    () =>
      first && isUserMessageEvent(first)
        ? titleFromFirstMessage(parseMessageFromEvent(first))
        : undefined,
    [first],
  );
}

/** Repairs an older untitled conversation once its first question is available. */
export function usePersistHistoryConversationTitle(
  conversation?: AppConversation | null,
) {
  const title = useHistoryConversationTitle(conversation?.id);
  const queryClient = useQueryClient();
  const { backend } = useActiveBackend();
  const requested = useRef<string | null>(null);
  const conversationId = conversation?.id;
  const shouldSave =
    conversation?.runtime_managed === true &&
    conversation.can_write === true &&
    !conversation.title?.trim();

  useEffect(() => {
    if (!shouldSave || !conversationId || !title) return;
    const key = `${backend.id}:${conversationId}`;
    if (requested.current === key) return;
    requested.current = key;
    void NexusConversationService.saveFallbackTitle(conversationId, title)
      .then(() =>
        Promise.all([
          queryClient.invalidateQueries({
            queryKey: ["user", "conversations"],
          }),
          queryClient.invalidateQueries({
            queryKey: CONVERSATION_QUERY_KEYS.detail(
              conversationId,
              backend.id,
            ),
          }),
        ]),
      )
      .catch(() => {
        if (requested.current === key) requested.current = null;
      });
  }, [backend.id, conversationId, queryClient, shouldSave, title]);
}
