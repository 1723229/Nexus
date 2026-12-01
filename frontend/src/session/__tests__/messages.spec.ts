import { ContentTypes } from 'librechat-data-provider';
import type { TMessage } from 'librechat-data-provider';
import { hasPendingAssistantParent } from '@librechat/chat';
import type { ChatPart, TurnView } from '../adapter';
import { mergeReplies } from '../messages';

const user = (id: string, parent: string | null = null): TMessage =>
  ({
    messageId: id,
    conversationId: 'c1',
    parentMessageId: parent,
    isCreatedByUser: true,
    sender: 'User',
    text: 'hi',
    endpoint: 'dsh',
  }) as TMessage;

const assistant = (id: string, parent: string, text = ''): TMessage =>
  ({
    messageId: id,
    conversationId: 'c1',
    parentMessageId: parent,
    isCreatedByUser: false,
    sender: 'dsh',
    text,
    endpoint: 'dsh',
  }) as TMessage;

const textPart = (words: string, index = 0): ChatPart =>
  ({ type: ContentTypes.TEXT, text: words, streamedIndex: index }) as ChatPart;

const turn = (patch: Partial<TurnView> = {}): TurnView => ({
  turnId: 1,
  replyId: 'u1_',
  inputMessageId: 'u1',
  finished: false,
  finishedAt: null,
  status: null,
  errorMessage: null,
  parts: [textPart('hello')],
  approvals: {},
  ...patch,
});

describe('mergeReplies', () => {
  it('adds the reply right after the message it answers while it is still being written', () => {
    const next = mergeReplies([user('u1')], [turn()]);
    expect(next.map((message) => message.messageId)).toEqual(['u1', 'u1_']);
    expect(next[1]).toMatchObject({
      parentMessageId: 'u1',
      isCreatedByUser: false,
      text: 'hello',
      unfinished: true,
      conversationId: 'c1',
      endpoint: 'dsh',
    });
    expect(next[1].content).toEqual([textPart('hello')]);
  });

  it('writes the content into the reply already in the list, and marks it finished', () => {
    const messages = [user('u1'), assistant('u1_', 'u1', 'old')];
    const next = mergeReplies(messages, [turn({ finished: true, status: 'succeeded' })]);
    expect(next).toHaveLength(2);
    expect(next[1]).toMatchObject({ text: 'hello', unfinished: false });
    expect(next[1].content).toEqual([textPart('hello')]);
  });

  it('gives back the same array and the same message objects when nothing changed', () => {
    const first = mergeReplies([user('u1')], [turn({ finished: true })]);
    const second = mergeReplies(first, [turn({ finished: true })]);
    expect(second).toBe(first);
  });

  it('changes only the message that changed', () => {
    const first = mergeReplies([user('u1'), user('u2', 'u1_')], [turn({ finished: true })]);
    const before = first.find((message) => message.messageId === 'u2');
    const second = mergeReplies(first, [turn({ finished: true, parts: [textPart('hello there')] })]);
    expect(second).not.toBe(first);
    expect(second.find((message) => message.messageId === 'u2')).toBe(before);
  });

  it('puts the reply of the first turn before a later user message that already follows it', () => {
    const messages = [user('u1'), user('u2', 'u1_')];
    const next = mergeReplies(messages, [turn()]);
    expect(next.map((message) => message.messageId)).toEqual(['u1', 'u1_', 'u2']);
  });

  it('does not add a reply whose question is not in the list, or one with nothing to show yet', () => {
    expect(mergeReplies([user('other')], [turn()])).toHaveLength(1);
    const messages = [user('u1')];
    expect(mergeReplies(messages, [turn({ parts: [] })])).toBe(messages);
  });

  it('stamps a finished reply as stored, so the chat will append to it, and leaves a running one a placeholder', () => {
    const running = mergeReplies([user('u1')], [turn()]);
    expect(running[1].createdAt).toBeUndefined();
    expect(hasPendingAssistantParent(running[1])).toBe(true);

    const done = mergeReplies(running, [turn({ finished: true, finishedAt: '2026-12-01T10:00:00+00:00' })]);
    expect(done[1]).toMatchObject({ createdAt: '2026-12-01T10:00:00+00:00', updatedAt: '2026-12-01T10:00:00+00:00' });
    expect(hasPendingAssistantParent(done[1])).toBe(false);
  });

  it('stamps a reply that is added already finished, as after a reload of the journal', () => {
    const next = mergeReplies([user('u1')], [turn({ finished: true, finishedAt: '2026-12-01T10:00:00+00:00' })]);
    expect(hasPendingAssistantParent(next[1])).toBe(false);
  });

  it('keeps the time stamps of a reply the database already stored', () => {
    const stored = { ...assistant('u1_', 'u1', 'old'), createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z' };
    const next = mergeReplies([user('u1'), stored as TMessage], [turn({ finished: true, finishedAt: '2026-12-01T10:00:00+00:00' })]);
    expect(next[1]).toMatchObject({ createdAt: '2026-01-01T00:00:00Z' });
  });

  it('keeps the failure of a turn on its reply', () => {
    const messages = [user('u1'), assistant('u1_', 'u1')];
    const next = mergeReplies(messages, [turn({ finished: true, status: 'failed', errorMessage: 'boom' })]);
    expect(next[1].error).toBe('boom');
  });

  it('handles several turns in one pass', () => {
    const messages = [user('u1'), user('u2', 'u1_')];
    const next = mergeReplies(messages, [
      turn({ finished: true }),
      turn({ turnId: 2, replyId: 'u2_', inputMessageId: 'u2', parts: [textPart('second')] }),
    ]);
    expect(next.map((message) => message.messageId)).toEqual(['u1', 'u1_', 'u2', 'u2_']);
  });
});
