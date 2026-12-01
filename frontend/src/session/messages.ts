/**
 * Writing the replies of the turns into the message list the chat UI reads.
 *
 * The UI holds a flat list of messages, parents before children. A reply is found by its id, the id of the message it answers
 * plus an underscore (or the id its turn ended with). One already in the list takes the new content in place; one that is not
 * yet there is added right after the message it answers, so the answer appears while it is still being written. A message
 * nothing changed in stays the same object, so rows that did not change do not render again.
 */
import { ContentTypes } from 'librechat-data-provider';
import type { TMessage } from 'librechat-data-provider';
import type { ChatPart, TurnView } from './adapter';

const textOf = (parts: ChatPart[]): string =>
  parts
    .filter((part) => part.type === ContentTypes.TEXT)
    .map((part) => String((part as { text?: unknown }).text ?? ''))
    .join('');

const same = (a: unknown, b: unknown): boolean => JSON.stringify(a) === JSON.stringify(b);

/** The time stamps of a reply that is over: the UI treats a reply with none as the placeholder of one still being written. */
const stamps = (turn: TurnView): Pick<TMessage, 'createdAt' | 'updatedAt'> | undefined => {
  if (!turn.finished) {
    return undefined;
  }
  const at = turn.finishedAt ?? new Date().toISOString();
  return { createdAt: at, updatedAt: at };
};

function withContent(message: TMessage, turn: TurnView): TMessage {
  const content = turn.parts as TMessage['content'];
  const text = textOf(turn.parts);
  const unfinished = !turn.finished;
  // The server stores the reason as text although the type says boolean; the UI only tests it for truth.
  const failure = turn.status === 'failed' || turn.status === 'cancelled' ? (turn.errorMessage ?? message.error) : message.error;
  const error = failure as TMessage['error'];
  const stamped = stamps(turn);
  const needsStamps = stamped !== undefined && (message.createdAt == null || message.updatedAt == null);
  if (same(message.content, content) && message.text === text && Boolean(message.unfinished) === unfinished && !needsStamps) {
    return message;
  }
  return { ...message, content, text, unfinished, error, ...(needsStamps ? stamped : {}) };
}

function reply(turn: TurnView, parent: TMessage, template: TMessage | undefined): TMessage {
  return {
    messageId: turn.replyId as string,
    conversationId: parent.conversationId,
    parentMessageId: parent.messageId,
    sender: template?.sender ?? 'assistant',
    endpoint: parent.endpoint ?? template?.endpoint,
    model: parent.model ?? template?.model,
    isCreatedByUser: false,
    text: textOf(turn.parts),
    content: turn.parts as TMessage['content'],
    unfinished: !turn.finished,
    error: false,
    ...stamps(turn),
  } as TMessage;
}

/** The messages with the replies of the turns written in; the same array when nothing changed. */
export function mergeReplies(messages: TMessage[], turns: TurnView[]): TMessage[] {
  let next = messages;
  for (const turn of turns) {
    if (!turn.replyId || turn.parts.length === 0) {
      continue;
    }
    const at = next.findIndex((message) => message.messageId === turn.replyId);
    if (at !== -1) {
      const updated = withContent(next[at], turn);
      if (updated !== next[at]) {
        next = next === messages ? [...messages] : next;
        next[at] = updated;
      }
      continue;
    }
    const parentAt = turn.inputMessageId ? next.findIndex((message) => message.messageId === turn.inputMessageId) : -1;
    if (parentAt === -1) {
      continue;
    }
    const template = [...next].reverse().find((message) => !message.isCreatedByUser);
    const added = reply(turn, next[parentAt], template);
    next = next === messages ? [...messages] : next;
    // After its parent and after what already answers it, so a user message never lands under a reply of a later turn.
    let insertAt = parentAt + 1;
    while (insertAt < next.length && next[insertAt].parentMessageId === next[parentAt].messageId) {
      insertAt += 1;
    }
    next.splice(insertAt, 0, added);
  }
  return next;
}
