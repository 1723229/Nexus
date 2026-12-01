/**
 * The stored history of a conversation over REST, which the client reads before it follows the live socket.
 * Shaped after OpenHands (MIT), src/hooks/query/conversation-history-query-options.ts, for GET /conversations/{id}/events
 * and react-query v4 (cacheTime, no queryOptions helper).
 *
 * The newest page is read first. The socket then continues after the last seq of that page, so it neither sends again what
 * the page holds nor misses what was stored while the page was being read: that has a higher seq and is replayed, and the
 * event store ignores what it has seen.
 */
import { request } from 'librechat-data-provider';
import type { SessionEventRecord } from './frames';
import { eventsUrl } from './urls';

export const HISTORY_PAGE_SIZE = 50;

interface EventsResponse {
  events: SessionEventRecord[];
  before_seq: number | null;
  after_seq: number | null;
  has_more: boolean;
}

export interface HistoryPage {
  /** Oldest first. */
  events: SessionEventRecord[];
  /** Where older history continues: pass it as before_seq to fetchOlderHistory. Null when the page is empty. */
  beforeSeq: number | null;
  /** The seq the socket continues after; 0 for a conversation with no events. */
  afterSeq: number;
  hasMore: boolean;
}

function toPage(response: EventsResponse): HistoryPage {
  const events = Array.isArray(response.events) ? response.events : [];
  return {
    events,
    beforeSeq: events.length ? events[0].seq : null,
    afterSeq: events.length ? events[events.length - 1].seq : 0,
    hasMore: response.has_more === true,
  };
}

/** The newest events of the conversation. */
export async function fetchHistoryTail(conversationId: string, limit = HISTORY_PAGE_SIZE): Promise<HistoryPage> {
  return toPage(await request.get<EventsResponse>(eventsUrl(conversationId, { limit })));
}

/** The events before beforeSeq, for a client that scrolls back. */
export async function fetchOlderHistory(
  conversationId: string,
  beforeSeq: number,
  limit = HISTORY_PAGE_SIZE,
): Promise<HistoryPage> {
  return toPage(await request.get<EventsResponse>(eventsUrl(conversationId, { before_seq: beforeSeq, limit })));
}

export const historyQueryKey = (conversationId: string | undefined) => ['session-history', conversationId] as const;

/** Options for useQuery: always read the tail again on mount, and keep the result only briefly once it is unused. */
export function historyQueryOptions(conversationId: string | undefined) {
  return {
    queryKey: historyQueryKey(conversationId),
    queryFn: () => fetchHistoryTail(conversationId as string),
    enabled: !!conversationId,
    staleTime: 0,
    cacheTime: 5 * 60 * 1000,
    refetchOnMount: 'always' as const,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  };
}
