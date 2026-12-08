import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import AgentServerConversationService from "#/api/conversation-service/agent-server-conversation-service.api";
import NexusConversationService from "#/api/nexus-conversation/nexus-conversation.api";
import type { AppConversation } from "#/api/conversation-service/agent-server-conversation-service.types";
import { toAcpEffortChoices } from "#/constants/acp-providers";
import { useConversationMetrics } from "#/hooks/query/use-conversation-metrics";
import { invalidateConversationQueries } from "#/hooks/mutation/conversation-mutation-utils";
import { I18nKey } from "#/i18n/declaration";

export function useConversationEffort(
  conversation: AppConversation | null | undefined,
  enabled: boolean,
) {
  const { t } = useTranslation("nexus");
  const queryClient = useQueryClient();
  const id = conversation?.id;
  const url = conversation?.conversation_url;
  const key = conversation?.session_api_key;
  const stopped =
    conversation?.runtime_managed === true &&
    (conversation.sandbox_status === "PAUSED" ||
      conversation.sandbox_status === "STARTING");
  const [staged, setStaged] = useState<{ id: string; value: string }>();
  const { runtime, refetch } = useConversationMetrics(
    id,
    url,
    key,
    enabled && !stopped,
  );
  const saved = useQuery({
    queryKey: ["conversation-effort", id, url],
    enabled: enabled && stopped && !!id,
    queryFn: () => NexusConversationService.readEffort(id!),
    staleTime: 0,
    retry: false,
    meta: { disableToast: true },
  });
  const reported = stopped ? (saved.data ?? runtime) : (runtime ?? saved.data);
  const change = useMutation({
    mutationKey: ["conversation-effort", id],
    meta: { disableToast: true },
    mutationFn: async ({
      value,
      start,
    }: {
      value: string;
      start?: boolean;
    }) => {
      if (!id) return;
      if (start) {
        await AgentServerConversationService.ensureRuntime(id);
        invalidateConversationQueries(queryClient, id);
      }
      let failure: unknown;
      try {
        await AgentServerConversationService.switchAcpEffort(
          id,
          value,
          url,
          key,
        );
      } catch (error) {
        failure = error;
      }
      // Reconcile the live value even when a confirmed switch lost its HTTP reply.
      const latest = await refetch();
      if (latest.isError || latest.data?.runtime.current_effort !== value) {
        throw (
          failure ??
          new Error("The runtime did not confirm the selected effort.")
        );
      }
      void queryClient.invalidateQueries({
        queryKey: ["conversation-effort", id, url],
      });
    },
  });
  const pendingChoice = staged?.id === id ? staged?.value : undefined;
  const choices = toAcpEffortChoices(reported?.available_efforts);
  return {
    choices,
    current: pendingChoice ?? reported?.current_effort ?? null,
    select: (value: string) => {
      if (!id) return;
      if (stopped || pendingChoice) {
        change.reset();
        setStaged(
          value === reported?.current_effort ? undefined : { id, value },
        );
      } else {
        change.mutate({ value });
      }
    },
    prepareSend: pendingChoice
      ? async () => {
          if (pendingChoice !== reported?.current_effort)
            await change.mutateAsync({ value: pendingChoice, start: stopped });
          setStaged((choice) => (choice === staged ? undefined : choice));
        }
      : undefined,
    isSaving: change.isPending,
    error: change.isError ? t(I18nKey.CHAT_EFFORT$UPDATE_FAILED) : undefined,
  };
}
