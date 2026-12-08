import type { ResourcePin } from "#/stores/resource-choices";
import { useConversationProjectFilter } from "#/stores/conversation-project-filter-store";
import type { ACPEffortOption } from "@nexus/client";
import { AgentServerClient } from "@nexus/client/clients";
import { getAgentServerClientOptions } from "../agent-server-client-options";

export interface CreatedConversation {
  id: string;
  title: string | null;
  project_id: number | null;
}

const CREATE_TIMEOUT_MS = 180_000;

const client = (timeout?: number) =>
  new AgentServerClient(
    getAgentServerClientOptions(timeout ? { timeout } : {}),
  );

/** Starting a conversation starts its sandbox, which the call waits for. */
class NexusConversationService {
  static readEffort(id: string): Promise<{
    current_effort: string | null;
    available_efforts: ACPEffortOption[];
  } | null> {
    return client().get(`/api/conversations/${id}/effort`);
  }

  static findDraft(projectId: number | null): Promise<{ id: string | null }> {
    const filter = projectId === null ? "" : `?project_id=${projectId}`;
    return client().get(`/api/conversations/draft${filter}`);
  }

  static saveFallbackTitle(
    id: string,
    title: string,
  ): Promise<CreatedConversation> {
    return client().patch(`/api/conversations/${id}`, {
      fallback_title: title,
    });
  }

  static resources(id: string): Promise<{
    skills: { name: string; skill_id: number; version_id: number; scope: "user" | "global" }[];
    mcp: { name: string; version_id: number | null }[];
    mcp_skipped: { name: string; reason: string }[];
  }> {
    return client().get(`/api/conversations/${id}/resources`);
  }

  static move(
    id: string,
    projectId: number | null,
  ): Promise<CreatedConversation> {
    return client().patch(`/api/conversations/${id}`, {
      project_id: projectId,
    });
  }

  static create(input: {
    /** Chosen by the caller so progress can be tracked before the call returns. */
    conversationId?: string;
    projectId?: number | null;
    fallbackTitle?: string;
    sandboxProfileId?: number | null;
    skillSelections?: ResourcePin[];
    mcpSelections?: ResourcePin[];
    acpEffort?: string;
  }): Promise<CreatedConversation> {
    const projectId =
      input.projectId === undefined
        ? useConversationProjectFilter.getState().projectId
        : input.projectId;
    return client(CREATE_TIMEOUT_MS).post<CreatedConversation>(
      "/api/conversations",
      {
        ...(input.conversationId
          ? { conversation_id: input.conversationId }
          : {}),
        ...(projectId !== null ? { project_id: projectId } : {}),
        ...(input.fallbackTitle ? { fallback_title: input.fallbackTitle } : {}),
        ...(input.acpEffort ? { acp_effort: input.acpEffort } : {}),
        ...(input.skillSelections?.length
          ? { skill_selections: input.skillSelections }
          : {}),
        ...(input.mcpSelections?.length
          ? { mcp_selections: input.mcpSelections }
          : {}),
        ...(input.sandboxProfileId
          ? { sandbox_profile_id: input.sandboxProfileId }
          : {}),
      },
    );
  }

  /** Sends a message and lets the agent run on it. */
  static async send(
    conversationId: string,
    text: string,
    images: string[] = [],
    clientMessageId?: string,
  ): Promise<void> {
    await client().post(`/api/conversations/${conversationId}/events`, {
      role: "user",
      ...(clientMessageId && { client_message_id: clientMessageId }),
      content: [
        ...(text ? [{ type: "text", text }] : []),
        ...(images.length ? [{ type: "image", image_urls: images }] : []),
      ],
      run: true,
    });
  }
}

export default NexusConversationService;
