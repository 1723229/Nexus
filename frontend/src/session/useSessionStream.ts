/**
 * The session of one pane: connects the socket of the routed conversation, writes the replies of its turns into the message
 * list the UI reads, sends the prompts the composer submits, and stops a running turn.
 *
 * It takes the place of the SSE hooks (stream, resume on load, queue drain), and does one thing where they did four: the
 * stored history and the live frames fill one store (see controller.ts), and the store is shown through the adapter. A reply
 * is merged into the list whenever the store changes and whenever the list is replaced under it, since a reload of the
 * messages brings the text-only rows of the database back and the content comes again from the store.
 *
 * The submit state follows the turn: it is on from the moment of the send until the turn the send queued has finished, and
 * between turns it follows what the store says.
 */
import { useCallback, useEffect, useMemo, useRef } from 'react';
import { useStore } from 'jotai';
import { useNavigate } from 'react-router-dom';
import { Constants, getTokenHeader } from 'librechat-data-provider';
import type { TMessage, TSubmission } from 'librechat-data-provider';
import { pendingApprovalActionFamily } from '@librechat/chat/react';
import type { ChatContract } from '@librechat/chat/react';
import { buildTurns, isRunning, pendingActionOf } from './adapter';
import type { TurnView } from './adapter';
import { SessionController } from './controller';
import type { AckFrame, SessionCommand } from './frames';
import { fetchHistoryTail } from './history';
import { mergeReplies } from './messages';
import { failureText, isSendable, sendTurn, startsConversation } from './send';
import { createSessionStore } from './store';
import { sessionSocketUrl } from './urls';

/** The access token the request layer holds, without its scheme; read again at every connect. */
export const currentToken = (): string | undefined => getTokenHeader()?.replace(/^Bearer\s+/i, '') || undefined;

const newRequestId = (): string =>
  typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID() : String(Date.now()) + Math.random();

export interface UseSessionStreamOptions {
  conversationId?: string;
  /** The messages the data layer loaded; a change of them is a reason to merge the replies again. */
  messages: TMessage[] | null;
  submission: TSubmission | null;
  setSubmission: (value: TSubmission | null) => void;
  chat: Pick<ChatContract, 'getMessages' | 'setMessages' | 'setIsSubmitting'>;
}

export interface SessionStream {
  stop: () => void;
  /** Send a command and wait for the answer to it. */
  request: (command: SessionCommand) => Promise<AckFrame>;
  /** The turns of the conversation as the store shows them now. */
  getTurns: () => TurnView[];
}

export function useSessionStream({
  conversationId,
  messages,
  submission,
  setSubmission,
  chat,
}: UseSessionStreamOptions): SessionStream {
  const navigate = useNavigate();
  const jotaiStore = useStore();
  const routed = conversationId && conversationId !== Constants.NEW_CONVO ? conversationId : undefined;
  const store = useMemo(() => createSessionStore(), [routed]);
  const controllerRef = useRef<SessionController | null>(null);
  /** The turn this pane sent and is waiting for: 'posting' until the server answers, then its id. */
  const awaiting = useRef<number | 'posting' | null>(null);
  const shown = useRef<boolean | null>(null);
  /** The request id of the permission request the approval UI was last told about. */
  const pendingShown = useRef<string | null>(null);
  const chatRef = useRef(chat);
  chatRef.current = chat;

  const sync = useCallback(() => {
    const turns = buildTurns(store.getState().entries);
    const current = chatRef.current.getMessages();
    if (current) {
      const merged = mergeReplies(current, turns);
      if (merged !== current) {
        chatRef.current.setMessages(merged);
      }
    }
    if (routed) {
      const pending = pendingActionOf(turns, routed);
      const key = pending?.actionId ?? null;
      if (pendingShown.current !== key) {
        pendingShown.current = key;
        jotaiStore.set(pendingApprovalActionFamily(routed), pending);
      }
    }
    let running = isRunning(turns);
    if (awaiting.current === 'posting') {
      running = true;
    } else if (awaiting.current != null) {
      const sent = turns.find((turn) => turn.turnId === awaiting.current);
      if (sent?.finished) {
        awaiting.current = null;
      } else {
        running = true;
      }
    }
    if (shown.current !== running) {
      shown.current = running;
      chatRef.current.setIsSubmitting(running);
    }
  }, [store, routed, jotaiStore]);

  useEffect(() => {
    if (!routed) {
      return undefined;
    }
    const controller = new SessionController({
      socketUrl: sessionSocketUrl(routed),
      store,
      getToken: currentToken,
      loadHistory: () => fetchHistoryTail(routed),
    });
    controllerRef.current = controller;
    const unsubscribe = store.subscribe(sync);
    void controller.start();
    return () => {
      unsubscribe();
      controller.stop();
      controllerRef.current = null;
      store.getState().reset();
      shown.current = null;
      if (pendingShown.current !== null) {
        pendingShown.current = null;
        jotaiStore.set(pendingApprovalActionFamily(routed), null);
      }
    };
  }, [routed, store, sync, jotaiStore]);

  // A new list of messages, as after a reload, takes the replies from the store again.
  useEffect(() => {
    sync();
  }, [messages, sync]);

  useEffect(() => {
    if (!isSendable(submission)) {
      return;
    }
    // Consumed at once, so one submission is sent once however often this renders.
    setSubmission(null);
    awaiting.current = 'posting';
    sendTurn(submission)
      .then((sent) => {
        awaiting.current = sent.turn.id;
        if (startsConversation(submission)) {
          navigate(`/c/${sent.turn.conversationId}`, { replace: true });
        }
      })
      .catch((error: unknown) => {
        awaiting.current = null;
        shown.current = false;
        chatRef.current.setIsSubmitting(false);
        const placeholder = submission.initialResponse?.messageId;
        const current = chatRef.current.getMessages();
        if (placeholder && current) {
          chatRef.current.setMessages(
            current.map((message) =>
              message.messageId === placeholder
                ? ({ ...message, text: failureText(error), error: true, unfinished: false } as TMessage)
                : message,
            ),
          );
        }
      });
  }, [submission, setSubmission, navigate]);

  const stop = useCallback(() => {
    try {
      controllerRef.current?.send({ type: 'stop', client_request_id: newRequestId() });
    } catch {
      // No open socket: the turn, if any, is already over or will be read from the history on the next connect.
    }
  }, []);

  const request = useCallback((command: SessionCommand): Promise<AckFrame> => {
    const controller = controllerRef.current;
    return controller ? controller.request(command) : Promise.reject(new Error('The session is not connected'));
  }, []);

  const getTurns = useCallback(() => buildTurns(store.getState().entries), [store]);

  return useMemo(() => ({ stop, request, getTurns }), [stop, request, getTurns]);
}
