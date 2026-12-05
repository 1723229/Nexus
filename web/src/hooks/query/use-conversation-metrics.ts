import { useQuery } from "@tanstack/react-query";
import AgentServerConversationService from "#/api/conversation-service/agent-server-conversation-service.api";
import { getCombinedMetrics } from "#/utils/conversation-metrics";
import type {
  MetricsSnapshot,
  RuntimeConversationInfo,
} from "#/api/conversation-service/agent-server-conversation-service.types";

export const useConversationMetrics = (
  conversationId: string | null | undefined,
  conversationUrl: string | null | undefined,
  sessionApiKey: string | null | undefined,
  enabled: boolean = true,
): {
  data: MetricsSnapshot | undefined;
  maxBudget: number | null;
  runtime: RuntimeConversationInfo | undefined;
  isLoading: boolean;
  error: unknown;
} => {
  const query = useQuery({
    queryKey: [
      "conversation-metrics",
      conversationId,
      conversationUrl,
      sessionApiKey,
    ],
    queryFn: async () => {
      if (!conversationId) throw new Error("Conversation ID is required");
      const conversationInfo =
        await AgentServerConversationService.getRuntimeConversation(
          conversationId,
          conversationUrl,
          sessionApiKey,
        );
      return {
        metrics: getCombinedMetrics(conversationInfo),
        maxBudget: conversationInfo.max_budget_per_run ?? null,
        runtime: conversationInfo,
      };
    },
    enabled: enabled && !!conversationId,
    staleTime: 1000 * 30,
    gcTime: 1000 * 60 * 5,
    refetchInterval: 1000 * 30,
    retry: false,
  });

  return {
    data: query.data?.metrics,
    maxBudget: query.data?.maxBudget ?? null,
    runtime: query.data?.runtime,
    isLoading: query.isLoading,
    error: query.error,
  };
};
