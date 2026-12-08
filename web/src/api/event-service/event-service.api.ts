import { AgentServerClient, ConversationClient } from "@nexus/client/clients";
import { RemoteEventsList } from "@nexus/client/events/remote-events-list";
import { AgentEvent } from "#/types/agent-server/core";
import {
  getAgentServerClientOptions,
  getAgentServerHttpClientOptions,
} from "../agent-server-client-options";
import type {
  ConfirmationResponseRequest,
  ConfirmationResponseResponse,
  EventSearchOptions,
  EventSearchPage,
} from "./event-service.types";

/**
 * REST calls target the conversation's host directly via typed client
 * classes, authenticated with `X-Session-API-Key`.
 */
class EventService {
  static async respondToConfirmation(
    conversationId: string,
    conversationUrl: string,
    request: ConfirmationResponseRequest,
    sessionApiKey?: string | null,
  ): Promise<ConfirmationResponseResponse> {
    return new ConversationClient(
      getAgentServerClientOptions({
        conversationUrl,
        sessionApiKey,
      }),
    ).respondToConfirmation<ConfirmationResponseResponse>(
      conversationId,
      request,
    );
  }

  static async getEventCount(
    conversationId: string,
    conversationUrl: string,
    sessionApiKey?: string | null,
  ): Promise<number> {
    return new ConversationClient(
      getAgentServerClientOptions({
        conversationUrl,
        sessionApiKey,
      }),
    ).getEventCount(conversationId);
  }

  /**
   * Read a page of a conversation's events from the platform, which reads them off its data volume.
   * It works while the conversation's sandbox is stopped, and returns the page the live search would,
   * so a caller can show history before the sandbox is back.
   */
  static async readHistory(
    conversationId: string,
    options: Pick<EventSearchOptions, "limit" | "pageId" | "sortOrder"> = {},
  ): Promise<EventSearchPage<AgentEvent>> {
    const page = await new AgentServerClient(getAgentServerClientOptions()).get<
      EventSearchPage<AgentEvent> | undefined
    >(`/api/conversations/${conversationId}/history`, {
      params: {
        limit: options.limit ?? 100,
        ...(options.pageId ? { page_id: options.pageId } : {}),
        ...(options.sortOrder ? { sort_order: options.sortOrder } : {}),
      },
    });

    return {
      items: (page?.items ?? []) as AgentEvent[],
      next_page_id: page?.next_page_id ?? null,
      tail_seq: page?.tail_seq,
    };
  }

  /**
   * Search events for a conversation. Returns the raw page so callers can
   * paginate (via `next_page_id`) and so REST-driven history loading can
   * tell when there are no more older events to load.
   */
  static async searchEvents(
    conversationId: string,
    conversationUrl?: string | null,
    sessionApiKey?: string | null,
    options: EventSearchOptions = {},
  ): Promise<EventSearchPage<AgentEvent>> {
    const limit = options.limit ?? 100;

    const page = await new RemoteEventsList(
      getAgentServerHttpClientOptions({ conversationUrl, sessionApiKey }),
      conversationId,
    ).search({
      limit,
      ...(options.pageId ? { page_id: options.pageId } : {}),
      ...(options.sortOrder ? { sort_order: options.sortOrder } : {}),
      ...(options.timestampGte ? { timestamp__gte: options.timestampGte } : {}),
      ...(options.timestampLt ? { timestamp__lt: options.timestampLt } : {}),
    });

    return {
      items: (page?.items ?? []) as AgentEvent[],
      next_page_id: page?.next_page_id ?? null,
      tail_seq: page?.tail_seq,
    };
  }
}

export default EventService;
