import { useMemo } from "react";
import useMetricsStore from "#/stores/metrics-store";
import { useActiveConversation } from "#/hooks/query/use-active-conversation";
import { useConversationMetrics } from "#/hooks/query/use-conversation-metrics";

export interface ContextWindowUsage {
  perTurnToken: number;
  contextWindow: number;
  inputTokens: number | null;
  outputTokens: number | null;
}

function toContextWindowUsage(
  usage:
    | {
        per_turn_token?: number | null;
        context_window?: number | null;
        prompt_tokens?: number | null;
        completion_tokens?: number | null;
      }
    | null
    | undefined,
): ContextWindowUsage | null {
  const contextWindow = usage?.context_window ?? 0;
  if (contextWindow <= 0) {
    return null;
  }

  return {
    perTurnToken: usage?.per_turn_token ?? 0,
    contextWindow,
    inputTokens: usage?.prompt_tokens ?? null,
    outputTokens: usage?.completion_tokens ?? null,
  };
}

export function useContextWindowUsage(): ContextWindowUsage | null {
  const storeUsage = useMetricsStore((state) => state.usage);
  const sourceId = useMetricsStore((state) => state.sourceConversationId);
  const { data: conversation } = useActiveConversation();

  const { data: conversationMetrics } = useConversationMetrics(
    conversation?.id,
    conversation?.conversation_url,
    conversation?.session_api_key,
    Boolean(conversation?.id),
  );

  return useMemo(() => {
    const fromStore =
      sourceId !== null && sourceId === conversation?.id
        ? toContextWindowUsage(storeUsage)
        : null;
    if (fromStore) {
      return fromStore;
    }

    return toContextWindowUsage(
      conversationMetrics?.accumulated_token_usage ?? null,
    );
  }, [sourceId, conversation?.id, storeUsage, conversationMetrics]);
}
