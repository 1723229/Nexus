import React from "react";
import { ConversationWebSocketProvider } from "#/contexts/conversation-websocket-context";
import { useActiveConversation } from "#/hooks/query/use-active-conversation";
import { isRuntimeUnavailableSandboxStatus } from "#/utils/conversation-archive-status";

interface WebSocketProviderWrapperProps {
  children: React.ReactNode;
  conversationId: string;
}

export function WebSocketProviderWrapper({
  children,
  conversationId,
}: WebSocketProviderWrapperProps) {
  const { data: conversation } = useActiveConversation();

  // A paused or unavailable runtime cannot accept a WebSocket connection. Its
  // persisted event history remains available through the backend API.
  const conversationUrl =
    conversation?.sandbox_status === "PAUSED" ||
    conversation?.sandbox_status === "STARTING" ||
    isRuntimeUnavailableSandboxStatus(conversation?.sandbox_status)
      ? null
      : conversation?.conversation_url;

  return (
    <ConversationWebSocketProvider
      conversationId={conversationId}
      conversationUrl={conversationUrl}
      runtimeUrl={conversation?.conversation_url}
      runtimeManaged={conversation?.runtime_managed}
      sessionApiKey={conversation?.session_api_key}
    >
      {children}
    </ConversationWebSocketProvider>
  );
}
