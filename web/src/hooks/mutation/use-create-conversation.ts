import type { ResourcePin } from "#/stores/resource-choices";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import NexusConversationService from "#/api/nexus-conversation/nexus-conversation.api";
import { useActiveBackend } from "#/contexts/active-backend-context";
import {
  sessionActivityKey,
  useSessionActivityStore,
} from "#/stores/session-activity-store";
import { randomUUID } from "#/utils/random-uuid";

export interface CreateConversationVariables {
  /** The first message; the agent starts on it once the sandbox is up. */
  query?: string;
  projectId?: number | null;
  fallbackTitle?: string;
  /** The sandbox image to start from; the platform default when omitted. */
  sandboxProfileId?: number | null;
  skillSelections?: ResourcePin[];
  mcpSelections?: ResourcePin[];
  acpEffort?: string;
}

export const CREATE_CONVERSATION_MUTATION_KEY = ["create-conversation"];

interface CreateConversationResponse {
  conversation_id: string;
  session_api_key: string | null;
  url: string | null;
  task_id?: string;
}

interface UseCreateConversationOptions {
  /** Set by callers that report a failed create themselves. */
  disableToast?: boolean;
}

export const useCreateConversation = ({
  disableToast = false,
}: UseCreateConversationOptions = {}) => {
  const queryClient = useQueryClient();
  const { backend } = useActiveBackend();

  return useMutation({
    mutationKey: CREATE_CONVERSATION_MUTATION_KEY,
    meta: { disableToast },
    mutationFn: async (
      variables: CreateConversationVariables = {},
    ): Promise<CreateConversationResponse> => {
      // The id is chosen here so the start-up activity can be tracked while
      // the sandbox boots, before the server answers.
      const conversationId = randomUUID();
      const activityKey = sessionActivityKey(backend.id, conversationId);
      const activity = useSessionActivityStore.getState();
      activity.begin(activityKey, "initialize");
      let created;
      try {
        created = await NexusConversationService.create({
          conversationId,
          projectId: variables.projectId,
          fallbackTitle: variables.fallbackTitle,
          sandboxProfileId: variables.sandboxProfileId,
          skillSelections: variables.skillSelections,
          mcpSelections: variables.mcpSelections,
          acpEffort: variables.acpEffort,
        });
      } catch (error) {
        useSessionActivityStore.getState().remove(activityKey);
        throw error;
      }
      // The sandbox is up; the chat page finishes the entry once its socket
      // is open.
      useSessionActivityStore.getState().observe(activityKey, "READY");
      if (variables.query?.trim()) {
        await NexusConversationService.send(created.id, variables.query.trim());
      }
      return { conversation_id: created.id, session_api_key: null, url: null };
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["user", "conversations"] });
    },
  });
};
