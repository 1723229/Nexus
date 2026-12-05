import AgentServerConversationService from "#/api/conversation-service/agent-server-conversation-service.api";

/**
 * Hand a client tool's outcome back to the agent.
 *
 * Client tools are acknowledged by the agent-server before the browser does any
 * work, so a prefixed `user` message is the only result channel. Sending it
 * runs the agent, which relays the outcome in its next turn; the chat hides the
 * raw message (see `should-render-event.ts`).
 */
export async function postClientToolResult(
  conversationId: string,
  prefix: string,
  result: unknown,
): Promise<void> {
  await AgentServerConversationService.sendMessage(conversationId, {
    role: "user",
    content: [{ type: "text", text: `${prefix}${JSON.stringify(result)}` }],
  });
}
