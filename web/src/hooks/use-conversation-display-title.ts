import {
  useCallback,
  useMemo,
  useSyncExternalStore,
  useEffect,
  useReducer,
} from "react";
import {
  hashKey,
  useQueryClient,
  type QueryKey,
  type InfiniteData,
} from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import type {
  AppConversation,
  AppConversationPage,
} from "#/api/conversation-service/agent-server-conversation-service.types";
import { isPlaceholderConversationTitle } from "#/utils/conversation-title";
import { useActiveBackend } from "#/contexts/active-backend-context";
import { I18nKey } from "#/i18n/declaration";
import { useOptionalConversationId } from "./use-conversation-id";
import {
  CONVERSATION_QUERY_KEYS,
  DEFAULT_CONVERSATION_PAGE_SIZE,
} from "./query/query-keys";

function useCachedQuery<T>(queryKey: QueryKey) {
  const client = useQueryClient();
  const queryHash = hashKey(queryKey);
  const subscribe = useCallback(
    (onChange: () => void) =>
      client.getQueryCache().subscribe((event) => {
        if (event.query.queryHash === queryHash) onChange();
      }),
    [client, queryHash],
  );
  const getSnapshot = () => client.getQueryState<T>(queryKey);
  return useSyncExternalStore(subscribe, getSnapshot, getSnapshot);
}

export function useConversationDisplayTitleState() {
  const queryClient = useQueryClient();
  const { t } = useTranslation("nexus");
  const { backend } = useActiveBackend();
  const { conversationId } = useOptionalConversationId();
  // Observe existing requests so the header and sidebar change titles together.
  const list = useCachedQuery<InfiniteData<AppConversationPage>>(
    CONVERSATION_QUERY_KEYS.paginated(
      DEFAULT_CONVERSATION_PAGE_SIZE,
      backend.id,
    ),
  );
  const listedById = useMemo(
    () =>
      new Map(
        list?.data?.pages
          .flatMap((page) => page.items)
          .map((entry) => [entry.id, entry]),
      ),
    [list?.data],
  );
  const detail = useCachedQuery<AppConversation | null>(
    CONVERSATION_QUERY_KEYS.detail(conversationId ?? null, backend.id),
  );

  const [clock, tick] = useReducer((value: number) => value + 1, 0);
  const deadlines = [
    detail?.data?.title_generation,
    ...[...listedById.values()].map((entry) => entry.title_generation),
  ].flatMap((generation) =>
    generation?.status === "pending"
      ? [Date.parse(generation.deadline_at)]
      : [],
  );
  const nextDeadline = Math.min(
    ...deadlines.filter((deadline) => deadline > Date.now()),
  );
  useEffect(() => {
    if (!Number.isFinite(nextDeadline)) return;
    const timer = setTimeout(tick, Math.max(0, nextDeadline - Date.now()) + 1);
    return () => clearTimeout(timer);
  }, [nextDeadline, clock]);

  return useCallback(
    (id: string | null, fallback?: string | null) => {
      const realId = id;
      const listed = realId ? listedById.get(realId) : undefined;
      const cachedDetail = queryClient.getQueryState<AppConversation | null>(
        CONVERSATION_QUERY_KEYS.detail(realId, backend.id),
      );
      const active = cachedDetail?.data;
      const candidates = [
        { conversation: active, fetchedAt: cachedDetail?.dataUpdatedAt ?? 0 },
        { conversation: listed, fetchedAt: list?.dataUpdatedAt ?? 0 },
      ].filter(
        ({ conversation }) =>
          !isPlaceholderConversationTitle(conversation?.title, realId ?? ""),
      );
      candidates.sort(
        (a, b) =>
          Date.parse(b.conversation!.updated_at) -
            Date.parse(a.conversation!.updated_at) || b.fetchedAt - a.fetchedAt,
      );
      const serverTitle =
        candidates[0]?.conversation?.title ||
        (!isPlaceholderConversationTitle(fallback, realId ?? "")
          ? fallback
          : undefined);
      const generation = candidates[0]?.conversation?.title_generation;
      const pending = !!(
        generation?.status === "pending" &&
        Date.now() < Date.parse(generation.deadline_at)
      );
      const title = pending
        ? t(I18nKey.SIDEBAR$NEW_CHAT)
        : generation?.title?.trim() ||
          serverTitle?.trim() ||
          fallback?.trim() ||
          t(I18nKey.SIDEBAR$NEW_CHAT);
      return { title, pending };
    },
    [
      queryClient,
      clock,
      backend.id,
      listedById,
      list?.dataUpdatedAt,
      detail?.data,
      detail?.dataUpdatedAt,
      t,
    ],
  );
}
