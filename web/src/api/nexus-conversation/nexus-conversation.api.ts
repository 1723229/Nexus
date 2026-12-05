import { AgentServerClient } from "@nexus/client/clients";
import { getAgentServerClientOptions } from "../agent-server-client-options";

export type AgentKind = "claude-code" | "codex";

export const AGENT_KINDS: AgentKind[] = ["claude-code", "codex"];

const PREFERRED_AGENT_KEY = "nexus-preferred-agent";

/** The agent the account used last, so a new conversation starts with it. */
export function getPreferredAgent(): AgentKind {
  try {
    const stored = window.localStorage.getItem(PREFERRED_AGENT_KEY);
    if (stored === "codex" || stored === "claude-code") return stored;
  } catch {
    // Storage may be unavailable; the default is fine.
  }
  return "claude-code";
}

export function setPreferredAgent(agent: AgentKind): void {
  try {
    window.localStorage.setItem(PREFERRED_AGENT_KEY, agent);
  } catch {
    // The choice only lasts for this page then.
  }
}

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
  static move(
    id: string,
    from: number | null,
    to: number | null,
  ): Promise<void> {
    return client(CREATE_TIMEOUT_MS).post(`/api/conversations/${id}/project`, {
      from_project_id: from,
      project_id: to,
    });
  }

  static create(input: {
    agent: AgentKind;
    /** Chosen by the caller so progress can be tracked before the call returns. */
    conversationId?: string;
    projectId?: number | null;
    sandboxProfileId?: number | null;
  }): Promise<CreatedConversation> {
    return client(CREATE_TIMEOUT_MS).post<CreatedConversation>(
      "/api/conversations",
      {
        tags: { acpserver: input.agent },
        ...(input.conversationId
          ? { conversation_id: input.conversationId }
          : {}),
        ...(input.projectId ? { project_id: input.projectId } : {}),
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
