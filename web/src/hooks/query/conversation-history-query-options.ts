import { CancelledError, queryOptions } from "@tanstack/react-query";
import EventService from "#/api/event-service/event-service.api";
import { getActiveBackend } from "#/api/backend-registry/active-store";
import type { ResolvedActiveBackend } from "#/api/backend-registry/types";
import type { AppConversation } from "#/api/conversation-service/agent-server-conversation-service.types";
import { getUnreadableEventFileReason } from "#/utils/unreadable-event-file-error";
import type { AgentEvent } from "#/types/agent-server/core";

export const HISTORY_NAVIGATION_FRESHNESS_MS = 1000;

/**
 * Number of events to load on the initial REST history fetch and on each
 * subsequent "scroll-up" page. The agent server caps `limit` at 100.
 */
export const INITIAL_HISTORY_PAGE_SIZE = 50;

export function getConversationHistoryScope(
  active: ResolvedActiveBackend = getActiveBackend(),
): string {
  const { backend } = active;
  return JSON.stringify([
    backend.id,
    backend.host,
    backend.connectionRevision ?? 0,
  ]);
}

export interface ConversationHistoryPage {
  /** Events in chronological (oldest → newest) order. */
  events: AgentEvent[];
  /** True when the server has more events older than this page. */
  hasMore: boolean;
  /** Optional `next_page_id` from the server for keyset pagination. */
  nextPageId: string | null;
  /**
   * Durable sequence at the page's snapshot boundary. Older servers can
   * provide only a conservative lower bound; null replays the entire log.
   */
  afterSeq: number | null;
  /** This conversation's engine returned a paginated page without a cursor. */
  legacyCountFirst?: boolean;
}

/**
 * Loads the most recent conversation events via REST. The server query is
 * sorted `TIMESTAMP_DESC` so we can request just the tail of the conversation;
 * we reverse the result to chronological order before handing it to callers.
 *
 * Older events are loaded on demand by `useLoadOlderEvents` once the user
 * scrolls up. The session socket then resumes from `afterSeq`, so it neither
 * re-receives the history we already have nor misses what landed meanwhile.
 */
export function conversationHistoryQueryOptions(
  conversationId: string | undefined,
  conversation: AppConversation | null | undefined,
  active: ResolvedActiveBackend,
) {
  const scope = getConversationHistoryScope(active);

  return queryOptions<ConversationHistoryPage>({
    queryKey: [
      "conversation-history",
      conversationId,
      // Include the conversation's host + key so a backend swap (or a
      // re-provisioned cloud sandbox with a new URL) re-fetches.
      conversation?.conversation_url ?? null,
      conversation?.session_api_key ?? null,
      // The platform serves a managed conversation's history, the sandbox any other's.
      conversation?.runtime_managed === true,
      scope,
    ],
    enabled: !!conversationId && !!conversation,
    queryFn: async ({ signal, client, queryKey }) => {
      if (!conversationId) {
        return { events: [], hasMore: false, nextPageId: null, afterSeq: null };
      }

      const checkScope = () => {
        signal.throwIfAborted();
        if (getConversationHistoryScope() !== scope)
          throw new CancelledError({ revert: true });
      };
      checkScope();

      const conversationUrl = conversation?.conversation_url ?? null;
      const readCount = async (url: string) => {
        try {
          return await EventService.getEventCount(
            conversationId,
            url,
            conversation?.session_api_key ?? null,
          );
        } catch (error) {
          if (getUnreadableEventFileReason(error)) throw error;
          return null;
        } finally {
          checkScope();
        }
      };
      const countFirst =
        !!conversationUrl &&
        client.getQueryData<ConversationHistoryPage>(queryKey)
          ?.legacyCountFirst === true;
      let count = countFirst ? await readCount(conversationUrl) : null;
      const readPage = async () => {
        const page = await (conversation?.runtime_managed
          ? EventService.readHistory(conversationId, {
              limit: INITIAL_HISTORY_PAGE_SIZE,
              sortOrder: "TIMESTAMP_DESC",
            })
          : EventService.searchEvents(
              conversationId,
              conversationUrl,
              conversation?.session_api_key ?? null,
              {
                limit: INITIAL_HISTORY_PAGE_SIZE,
                sortOrder: "TIMESTAMP_DESC",
                strictPagination: true,
                excludeFullState: true,
              },
            ));
        checkScope();
        if (!Array.isArray(page.items)) {
          throw new Error(
            "Invalid conversation history response: expected page.items to be an array.",
          );
        }
        return page;
      };
      let page = await readPage();
      // When discovering an older engine on a long conversation, repeat
      // the page AFTER counting so an intervening append cannot be skipped.
      // Later opens of the same cached legacy conversation count first.
      if (
        conversationUrl &&
        !countFirst &&
        page.tail_seq == null &&
        page.next_page_id
      ) {
        count = await readCount(conversationUrl);
        // Also recheck access if the count failed between the two reads.
        page = await readPage();
      }

      // Reverse so callers can append in chronological order.
      const events = [...page.items].reverse();
      return {
        events,
        hasMore:
          !!page.next_page_id ||
          (page.tail_seq == null &&
            page.items.length >= INITIAL_HISTORY_PAGE_SIZE),
        nextPageId: page.next_page_id ?? null,
        // If the legacy count is unavailable, the number of items actually
        // read is still a lower bound, including on a log with missing files.
        afterSeq:
          page.tail_seq ??
          (conversationUrl ? (count ?? page.items.length) - 1 : null),
        legacyCountFirst: page.tail_seq == null && !!page.next_page_id,
      };
    },
    staleTime: 0,
    gcTime: 30 * 60 * 1000,
    refetchOnMount: "always",
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    // An unreadable event file fails the same way every time.
    retry: (failureCount, error) =>
      failureCount < 1 && !getUnreadableEventFileReason(error),
    // Socket recovery handles a failed preload and reports connection failures.
    meta: { disableToast: true },
  });
}
