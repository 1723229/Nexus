import { QueryClient } from "@tanstack/react-query";
import { ConversationClient } from "@nexus/client/clients";
import { getAgentServerClientOptions } from "#/api/agent-server-client-options";
import {
  buildCustomSecrets,
  type CustomSecretInput,
} from "#/api/agent-server-adapter";
import AgentServerConversationService from "#/api/conversation-service/agent-server-conversation-service.api";
import { AppConversation } from "#/api/conversation-service/agent-server-conversation-service.types";

type ExecutionStatusValue = AppConversation["execution_status"];

const fetchConversationData = async (
  conversationId: string,
): Promise<{
  conversationUrl: string | null;
  sessionApiKey: string | null;
  sandboxId: string | null;
  runtimeManaged: boolean;
}> => {
  const conversations =
    await AgentServerConversationService.batchGetAppConversations([
      conversationId,
    ]);

  const appConversation = conversations[0];
  if (!appConversation) {
    throw new Error(`V1 conversation not found: ${conversationId}`);
  }

  return {
    conversationUrl: appConversation.conversation_url,
    sessionApiKey: appConversation.session_api_key,
    sandboxId: appConversation.sandbox_id,
    runtimeManaged: !!appConversation.runtime_managed,
  };
};

/**
 * Stop the agent's current run without touching its runtime. Uses /interrupt
 * rather than /pause so in-flight LLM requests are cancelled immediately. On
 * cloud the sandbox keeps running, so Resume can continue the same session.
 */
export const interruptConversation = async (conversationId: string) => {
  const { conversationUrl, sessionApiKey } =
    await fetchConversationData(conversationId);
  return new ConversationClient(
    getAgentServerClientOptions({ conversationUrl, sessionApiKey }),
  ).interruptConversation(conversationId);
};

/**
 * Stop a conversation's runtime.
 * - Cloud mode: Pauses the sandbox.
 * - Local mode: Interrupts the agent (the local agent server keeps running).
 */
export const pauseConversation = async (conversationId: string) => {
  const { conversationUrl, sessionApiKey, runtimeManaged } =
    await fetchConversationData(conversationId);
  if (runtimeManaged) {
    return AgentServerConversationService.stopRuntime(conversationId);
  }
  return new ConversationClient(
    getAgentServerClientOptions({ conversationUrl, sessionApiKey }),
  ).interruptConversation(conversationId);
};

/**
 * Hand saved secrets to a running conversation. Conversations receive their
 * secrets once at start, so a secret saved mid-conversation is otherwise
 * invisible to the agent. Secrets ride as LookupSecrets, never as values.
 * Cloud resolves secrets server-side, so this is local-only.
 */
export const updateConversationSecrets = async (
  conversationId: string,
  customSecrets: CustomSecretInput[],
): Promise<void> => {
  const secrets = buildCustomSecrets(customSecrets);
  if (!secrets) return;

  const { conversationUrl, sessionApiKey } =
    await fetchConversationData(conversationId);
  await new ConversationClient(
    getAgentServerClientOptions({ conversationUrl, sessionApiKey }),
  ).updateSecrets(conversationId, { secrets });
};

/**
 * Resume a conversation.
 * - Cloud mode with a paused/starting sandbox: the runtime has no URL until the
 *   sandbox is RUNNING, so there is nothing to call; wake the sandbox instead
 *   (mirrors `pauseConversation`). The status poll picks up the transition.
 * - Otherwise: resume the agent through the conversation's runtime.
 */
export const resumeConversation = async (conversationId: string) => {
  const { conversationUrl, sessionApiKey } =
    await fetchConversationData(conversationId);

  return new ConversationClient(
    getAgentServerClientOptions({ conversationUrl, sessionApiKey }),
  ).runConversation(conversationId);
};

/**
 * Patch arbitrary fields on a cached AppConversation in both the single-item
 * and paginated list query caches.  Prefer this over the narrower
 * `updateConversationExecutionStatusInCache` when you need to update more than
 * one field atomically (e.g. `execution_status` + `sandbox_status` together).
 */
export const patchConversationInCache = (
  queryClient: QueryClient,
  conversationId: string,
  patch: Partial<AppConversation>,
): void => {
  // useUserConversation stores data under a 5-part key that includes the active
  // backend id and org id. Use setQueriesData with prefix matching so the
  // update reaches whichever (backend, org) variant is currently mounted.
  queryClient.setQueriesData<AppConversation | null>(
    { queryKey: ["user", "conversation", conversationId] },
    (oldData) => (oldData ? { ...oldData, ...patch } : oldData),
  );

  queryClient.setQueriesData<{
    pages: Array<{ items: AppConversation[] }>;
  }>({ queryKey: ["user", "conversations"] }, (oldData) => {
    if (!oldData) return oldData;
    return {
      ...oldData,
      pages: oldData.pages.map((page) => ({
        ...page,
        items: page.items.map((conv) =>
          conv.id === conversationId ? { ...conv, ...patch } : conv,
        ),
      })),
    };
  });
};

export const updateConversationExecutionStatusInCache = (
  queryClient: QueryClient,
  conversationId: string,
  execution_status: ExecutionStatusValue,
): void =>
  patchConversationInCache(queryClient, conversationId, { execution_status });

export const updateConversationLlmModelInCache = (
  queryClient: QueryClient,
  conversationId: string,
  llm_model: string,
): void => patchConversationInCache(queryClient, conversationId, { llm_model });

export const invalidateConversationQueries = (
  queryClient: QueryClient,
  conversationId: string,
): void => {
  queryClient.invalidateQueries({
    queryKey: ["user", "conversation", conversationId],
  });
  queryClient.invalidateQueries({ queryKey: ["user", "conversations"] });
  queryClient.invalidateQueries({
    queryKey: ["v1-batch-get-app-conversations"],
  });
  queryClient.invalidateQueries({ queryKey: ["unified", "vscode_url"] });
};
