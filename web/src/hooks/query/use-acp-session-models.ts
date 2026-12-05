import { useEffect } from "react";
import type { AppConversation } from "#/api/conversation-service/agent-server-conversation-service.types";
import { useActiveBackend } from "#/contexts/active-backend-context";
import {
  getAcpProvider,
  type ACPEffortChoice,
  type ACPModelOption,
} from "#/constants/acp-providers";
import {
  acpModelScope,
  rememberAcpModels,
} from "#/utils/remembered-acp-models";

const NO_MODELS: ACPModelOption[] = [];
const NO_EFFORTS: ACPEffortChoice[] = [];

/**
 * The models an ACP conversation's session reported. Lists from built-in
 * agents are remembered under the secrets the conversation may use.
 */
export function useAcpSessionModels(
  conversation: AppConversation | null | undefined,
): ACPModelOption[] {
  const { backend } = useActiveBackend();
  const models = conversation?.acp_available_models ?? NO_MODELS;
  const server = conversation?.acp_server;
  const scope = acpModelScope(
    conversation?.launched_agent_profile?.secret_refs,
  );
  useEffect(() => {
    if (server && getAcpProvider(server)) {
      rememberAcpModels(backend.id, server, scope, models);
    }
  }, [backend.id, server, scope, models]);

  return models;
}

/** The reasoning effort an ACP conversation's session reports, and its levels. */
export function useAcpSessionEffort(
  conversation: AppConversation | null | undefined,
): { efforts: ACPEffortChoice[]; currentEffort: string | null } {
  return {
    efforts: conversation?.acp_available_efforts ?? NO_EFFORTS,
    currentEffort: conversation?.acp_current_effort ?? null,
  };
}
