/* eslint-disable @typescript-eslint/no-explicit-any */
import { useRef } from "react";
import {
  CancelledError,
  Query,
  type QueryFunctionContext,
  useQuery,
} from "@tanstack/react-query";
import { AxiosError } from "axios";
import AgentServerConversationService from "#/api/conversation-service/agent-server-conversation-service.api";
import { AppConversation } from "#/api/conversation-service/agent-server-conversation-service.types";
import { useActiveBackend } from "#/contexts/active-backend-context";
import { retryTransientRequest } from "#/utils/transient-error-retry";
import { CONVERSATION_LAUNCH_PREFIX } from "#/stores/conversation-launch-store";

import type { ResolvedActiveBackend } from "#/api/backend-registry/types";
import { getActiveBackend } from "#/api/backend-registry/active-store";
import { CONVERSATION_QUERY_KEYS } from "./query-keys";

const FIVE_MINUTES = 1000 * 60 * 5;
const FIFTEEN_MINUTES = 1000 * 60 * 15;

type RefetchInterval = (
  query: Query<
    AppConversation | null,
    AxiosError<unknown, any>,
    AppConversation | null,
    (string | null)[]
  >,
) => number;

function userConversationQueryOptions(
  cid: string | null,
  active: ResolvedActiveBackend,
) {
  return {
    queryKey: CONVERSATION_QUERY_KEYS.detail(cid, active.backend.id),
    queryFn: async ({
      client,
      queryKey,
    }: QueryFunctionContext<(string | null)[]>) => {
      const current = getActiveBackend();
      if (current.backend.id !== active.backend.id) {
        void client.cancelQueries({ queryKey, exact: true });
        throw new CancelledError({ revert: true });
      }
      if (!cid) return null;

      // Use the V1 batch API endpoint to get a single conversation
      const results =
        await AgentServerConversationService.batchGetAppConversations([cid]);
      return results[0] ?? null;
    },
    retry: retryTransientRequest,
    staleTime: FIVE_MINUTES,
    gcTime: FIFTEEN_MINUTES,
  };
}

export const useUserConversation = (
  cid: string | null,
  refetchInterval?: RefetchInterval,
) => {
  const active = useActiveBackend();

  // The cid belongs to whichever backend was active when the user opened this
  // conversation. If they switch to a *different* backend
  // without leaving the conversation view, the cid is foreign to the new
  // backend; fetching it makes that backend parse a response for an id it
  // doesn't own and surfaces a confusing "agent server returned data this UI
  // does not understand" toast. Pin the cid to its origin backend and disable
  // the query until the route navigates to a valid id.
  const origin = useRef({ cid, backendId: active.backend.id });
  if (origin.current.cid !== cid) {
    origin.current = { cid, backendId: active.backend.id };
  }
  const backendChanged = origin.current.backendId !== active.backend.id;

  return useQuery({
    // Include the active backend identity so each backend maintains its own
    // per-conversation cache entry. Without this, a backend switch can leave
    // a `null` cached value (from a refetch that ran while another backend
    // was active) under the
    // shared cid key, which then makes the conversation route toast
    // "conversation not available or no permission" until the user
    // hard-refreshes the page. Mirrors `usePaginatedConversations`.
    ...userConversationQueryOptions(cid, active),
    // A launch id only lives in this tab while the sandbox starts; the server does not know it.
    enabled:
      !!cid && !cid.startsWith(CONVERSATION_LAUNCH_PREFIX) && !backendChanged,
    // Freshness while it matters is already covered by `refetchInterval`
    // above. Refetching on every window focus too means every open
    // conversation tab/browser tab fires a request the instant it regains
    // focus — a burst that's a prime way to trip a rate limiter when
    // several tabs are open.
    refetchOnWindowFocus: false,
    refetchInterval,
  });
};
