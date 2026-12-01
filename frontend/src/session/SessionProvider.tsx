/**
 * The pane's chat provider on the session socket. The shape of ChatSessionProvider, which it replaces in ChatView: it loads
 * the conversation's messages, builds the chat contract, and hands the pane both. What the old one ran for the stream
 * (SSE, resume on load, the queued-turn drain) is the one session hook here.
 *
 * The contract's stop is replaced by a stop over the socket: the one the package builds calls the old abort route.
 */
import { useMemo } from 'react';
import type { MouseEvent, ReactNode } from 'react';
import { useAtomValue, useSetAtom } from 'jotai';
import type { TMessage } from 'librechat-data-provider';
import { ResumeSubmitContext } from '@librechat/chat/components';
import {
  ChatContext,
  submissionByIndex,
  useChatHelpers,
  useChatHost,
  useIsSubmitting,
} from '@librechat/chat/react';
import { createPermissionTransport } from './permission';
import { useSessionStream } from './useSessionStream';

export interface SessionMessages {
  messages: TMessage[] | null;
  isLoading: boolean;
}

export function SessionProvider({
  index = 0,
  conversationId,
  children,
}: {
  /** The pane: 0 is the root pane. */
  index?: number;
  /** The route's conversation id, which can run ahead of the pane's conversation. */
  conversationId?: string;
  /** Kept for the shape of ChatSessionProvider; the history here is read by the session itself. */
  historyReady?: boolean;
  children: (session: SessionMessages) => ReactNode;
}): ReactNode {
  const host = useChatHost();
  const isSubmitting = useIsSubmitting(index);
  const { messages, isLoading } = host.useMessages(conversationId, { isStreaming: isSubmitting });
  const chat = useChatHelpers(index, conversationId);
  const submission = useAtomValue(submissionByIndex(index));
  const setSubmission = useSetAtom(submissionByIndex(index));

  const session = useSessionStream({ conversationId, messages, submission, setSubmission, chat });

  // The approval UI answers through the socket: its decision becomes permission_response.
  const permissions = useMemo(
    () =>
      createPermissionTransport({
        getTurns: session.getTurns,
        request: session.request,
        newRequestId: () => crypto.randomUUID(),
      }),
    [session],
  );

  const contract = useMemo(
    () => ({
      ...chat,
      stopGenerating: session.stop,
      handleStopGenerating: (event: MouseEvent<HTMLButtonElement>) => {
        event.preventDefault();
        session.stop();
      },
    }),
    [chat, session],
  );

  return (
    <ChatContext.Provider value={contract}>
      <ResumeSubmitContext.Provider value={permissions}>{children({ messages, isLoading })}</ResumeSubmitContext.Provider>
    </ChatContext.Provider>
  );
}
