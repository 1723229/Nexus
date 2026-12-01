import { useMemo } from 'react';
import type { ReactNode } from 'react';
import type { ChatContract } from './contract';
import { ChatContext } from './context';
import useChatHelpers from './helpers';

/**
 * Builds a pane's chat contract and serves it to `useChat`, `useChatActions` and
 * `useChatContext` below. A host renders this instead of calling `useChatHelpers` itself, so
 * components reach the chat only through the facade and its context.
 *
 * This pane has no session, so no turn ever runs in it: there is nothing for its stop to stop.
 * A chat that sends turns is served by its session, which owns the stop.
 */
export function ChatProvider({
  index = 0,
  conversationId,
  children,
}: {
  /** The pane: `0` is the root pane, `1` the added (multi-convo) pane. */
  index?: number;
  /** The route's conversation id, which can run ahead of the pane's conversation. */
  conversationId?: string;
  children: ReactNode;
}): ReactNode {
  const chat = useChatHelpers(index, conversationId);
  const contract = useMemo<ChatContract>(
    () => ({
      ...chat,
      stopGenerating: () => Promise.resolve(),
      handleStopGenerating: (event) => event.preventDefault(),
    }),
    [chat],
  );
  return <ChatContext.Provider value={contract}>{children}</ChatContext.Provider>;
}
