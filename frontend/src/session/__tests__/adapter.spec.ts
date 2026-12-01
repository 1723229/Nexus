import { ContentTypes } from 'librechat-data-provider';
import { buildTurns, contentByReply, isRunning, pendingActionOf } from '../adapter';
import type { SessionEventRecord } from '../frames';
import { createSessionStore } from '../store';

const event = (
  seq: number,
  event_type: string,
  payload: Record<string, unknown> = {},
  extra: Partial<SessionEventRecord> = {},
): SessionEventRecord => ({
  seq,
  event_id: 'e' + seq,
  event_type,
  turn_id: 1,
  attempt_number: 1,
  item_id: null,
  item_kind: null,
  schema_version: 1,
  payload,
  created_at: null,
  ...extra,
});

const started = (seq = 1, turn_id = 1, input = 'u1') =>
  event(seq, 'turn_started', { provider: 'dsh', attempt: 1, input_message_id: input }, { turn_id });

const text = (seq: number, item: string, words: string, turn_id = 1) =>
  event(seq, 'assistant_text', { text: words }, { item_id: item, item_kind: 'text', turn_id });

const tool = (seq: number, id: string, status: string, extra: Record<string, unknown> = {}) =>
  event(seq, 'tool_call', { tool_call_id: id, title: 'write', kind: 'other', status, ...extra }, {
    item_id: id,
    item_kind: 'tool_call',
  });

function entriesOf(records: SessionEventRecord[]) {
  const store = createSessionStore();
  store.getState().addEvents(records);
  return store;
}

describe('buildTurns', () => {
  it('builds the reply of a whole turn from its events, in the order they happened', () => {
    const store = entriesOf([
      started(),
      event(2, 'assistant_reasoning', { text: 'let me think' }, { item_id: 'r1', item_kind: 'reasoning' }),
      tool(3, 't1', 'pending', { raw_input: { file_path: 'a.txt' } }),
      // The backend merges a tool call's frames, so its finishing event carries the input of the first one too.
      tool(4, 't1', 'completed', {
        raw_input: { file_path: 'a.txt' },
        content: [{ type: 'content', content: { type: 'text', text: 'Created file' } }],
      }),
      text(5, 'i1', 'done'),
      event(6, 'turn_finished', { status: 'succeeded', message_id: 'u1_' }),
    ]);

    const [turn] = buildTurns(store.getState().entries);

    expect(turn).toMatchObject({ turnId: 1, replyId: 'u1_', inputMessageId: 'u1', finished: true, status: 'succeeded' });
    expect(turn.parts.map((part) => part.type)).toEqual([ContentTypes.THINK, ContentTypes.TOOL_CALL, ContentTypes.TEXT]);
    expect(turn.parts.map((part) => part.streamedIndex)).toEqual([0, 1, 2]);
    expect(turn.parts[0]).toMatchObject({ think: 'let me think' });
    expect(turn.parts[1]).toMatchObject({
      tool_call: { id: 't1', name: 'write', args: { file_path: 'a.txt' }, output: 'Created file', progress: 1 },
    });
    expect(turn.parts[2]).toMatchObject({ text: 'done' });
  });

  it('takes the reply id from the turn_finished event once there is one, and from the input before that', () => {
    const running = buildTurns(entriesOf([started(1, 1, 'u7')]).getState().entries)[0];
    expect(running).toMatchObject({ replyId: 'u7_', finished: false });

    const taken = buildTurns(
      entriesOf([started(1, 1, 'u7'), event(2, 'turn_finished', { status: 'succeeded', message_id: 'abc' })]).getState()
        .entries,
    )[0];
    expect(taken.replyId).toBe('abc');
  });

  it('shows an open slot in front of the stored events, and keeps its place when the stored event replaces it', () => {
    const store = entriesOf([started(), tool(2, 't1', 'pending')]);
    store.getState().openSlot({ type: 'item_started', item_id: 'i1', kind: 'text', attempt: 1 });
    store.getState().appendDeltas([{ type: 'delta', item_id: 'i1', kind: 'text', attempt: 1, order: 0, content: 'hel' }]);

    const live = buildTurns(store.getState().entries)[0];
    expect(live.parts).toHaveLength(2);
    expect(live.parts[1]).toMatchObject({ type: ContentTypes.TEXT, text: 'hel', streamedIndex: 1 });

    store.getState().addEvents([text(3, 'i1', 'hello')]);
    const stored = buildTurns(store.getState().entries)[0];
    expect(stored.parts).toHaveLength(2);
    expect(stored.parts[1]).toMatchObject({ type: ContentTypes.TEXT, text: 'hello', streamedIndex: 1 });
  });

  it('shows a reasoning slot as a think part', () => {
    const store = entriesOf([started()]);
    store.getState().appendDeltas([{ type: 'delta', item_id: 'r1', kind: 'reasoning', attempt: 1, order: 0, content: 'hm' }]);
    expect(buildTurns(store.getState().entries)[0].parts[0]).toMatchObject({ type: ContentTypes.THINK, think: 'hm' });
  });

  it('turns the two events of a tool call into one part that goes from running to finished', () => {
    const running = buildTurns(entriesOf([started(), tool(2, 't1', 'in_progress')]).getState().entries)[0];
    expect(running.parts).toHaveLength(1);
    expect(running.parts[0]).toMatchObject({ tool_call: { progress: 0.1 } });

    const done = buildTurns(
      entriesOf([started(), tool(2, 't1', 'in_progress'), tool(3, 't1', 'failed', { raw_output: 'boom' })]).getState()
        .entries,
    )[0];
    expect(done.parts).toHaveLength(1);
    expect(done.parts[0]).toMatchObject({ tool_call: { progress: 1, output: 'boom' } });
  });

  it('shows a permission request on its tool call in the shape the approval controls read, until it is decided', () => {
    const asked = event(3, 'permission_requested', {
      request_id: 't1:1',
      tool_call_id: 't1',
      options: [
        { option_id: 'allow-once', name: 'Allow once', kind: 'allow_once' },
        { option_id: 'allow-always', name: 'Always', kind: 'allow_always' },
        { option_id: 'reject-once', name: 'Reject', kind: 'reject_once' },
      ],
    });
    const waiting = buildTurns(entriesOf([started(), tool(2, 't1', 'pending'), asked]).getState().entries)[0];
    const shown = (turn: (typeof waiting)) =>
      (turn.parts[0] as unknown as { tool_call: { approval: Record<string, unknown> } }).tool_call.approval;
    expect(shown(waiting)).toEqual({ actionId: 't1:1', allowed_decisions: ['approve', 'reject'], allow_always: true });
    expect(waiting.approvals.t1.options.map((option) => option.optionId)).toEqual([
      'allow-once',
      'allow-always',
      'reject-once',
    ]);

    const resolved = (optionId: string | null, outcome: string, reason: string) =>
      buildTurns(
        entriesOf([
          started(),
          tool(2, 't1', 'pending'),
          asked,
          event(4, 'permission_resolved', { request_id: 't1:1', option_id: optionId, outcome, reason }),
        ]).getState().entries,
      )[0];
    expect(shown(resolved('allow-once', 'selected', 'person'))).toMatchObject({ decision: 'approve' });
    expect(shown(resolved('reject-once', 'selected', 'person'))).toMatchObject({ decision: 'reject' });
    expect(shown(resolved(null, 'cancelled', 'timeout'))).toMatchObject({ decision: 'reject', reason: 'timeout' });
    expect(resolved('allow-once', 'selected', 'person').approvals.t1.resolution).toEqual({
      optionId: 'allow-once',
      outcome: 'selected',
      reason: 'person',
    });
  });

  it('offers only the decisions the agent has an option for', () => {
    const asked = event(3, 'permission_requested', {
      request_id: 't1:1',
      tool_call_id: 't1',
      options: [{ option_id: 'allow-once', name: 'Allow', kind: 'allow_once' }],
    });
    const turn = buildTurns(entriesOf([started(), tool(2, 't1', 'pending'), asked]).getState().entries)[0];
    expect((turn.parts[0] as unknown as { tool_call: { approval: { allowed_decisions: string[] } } }).tool_call.approval)
      .toMatchObject({ allowed_decisions: ['approve'] });
  });

  it('gives the approval UI the request a running turn waits on, and nothing once it is answered or the turn is over', () => {
    const asked = event(3, 'permission_requested', {
      request_id: 't1:1',
      tool_call_id: 't1',
      options: [
        { option_id: 'allow-once', name: 'Allow', kind: 'allow_once' },
        { option_id: 'reject-once', name: 'Reject', kind: 'reject_once' },
      ],
    });
    const base = [started(), tool(2, 't1', 'pending', { raw_input: { file_path: 'a.txt' } }), asked];

    const waiting = pendingActionOf(buildTurns(entriesOf(base).getState().entries), 'c9');
    expect(waiting).toMatchObject({ actionId: 't1:1', conversationId: 'c9', responseMessageId: 'u1_' });
    expect(waiting?.payload).toMatchObject({
      type: 'tool_approval',
      action_requests: [{ name: 'write', arguments: { file_path: 'a.txt' }, tool_call_id: 't1' }],
      review_configs: [{ tool_call_id: 't1', allowed_decisions: ['approve', 'reject'] }],
    });

    const answered = [
      ...base,
      event(4, 'permission_resolved', { request_id: 't1:1', option_id: 'allow-once', outcome: 'selected', reason: 'person' }),
    ];
    expect(pendingActionOf(buildTurns(entriesOf(answered).getState().entries), 'c9')).toBeNull();
    const over = [...base, event(5, 'turn_finished', { status: 'cancelled' })];
    expect(pendingActionOf(buildTurns(entriesOf(over).getState().entries), 'c9')).toBeNull();
    expect(pendingActionOf([], 'c9')).toBeNull();
  });

  it('keeps a permission request that arrives before its tool call, and gives it to the tool call when that comes', () => {
    const asked = event(2, 'permission_requested', { request_id: 't1:1', tool_call_id: 't1', options: [] });
    const turn = buildTurns(entriesOf([started(), asked, tool(3, 't1', 'pending')]).getState().entries)[0];
    expect((turn.parts[0] as unknown as { tool_call: { approval: { actionId: string } } }).tool_call.approval.actionId).toBe(
      't1:1',
    );
  });

  it('makes a part of a session error', () => {
    const turn = buildTurns(
      entriesOf([started(), event(2, 'session_error', { code: 'session_restore_failed', message: 'could not restore' })]).getState()
        .entries,
    )[0];
    expect(turn.parts[0]).toMatchObject({ type: ContentTypes.ERROR, error: 'could not restore' });
  });

  it('keeps the replies of several turns apart', () => {
    const store = entriesOf([
      started(1, 1, 'u1'),
      text(2, 'a', 'first', 1),
      event(3, 'turn_finished', { status: 'succeeded', message_id: 'u1_' }, { turn_id: 1 }),
      started(4, 2, 'u2'),
      text(5, 'b', 'second', 2),
    ]);
    const turns = buildTurns(store.getState().entries);

    expect(turns.map((turn) => turn.replyId)).toEqual(['u1_', 'u2_']);
    expect([...contentByReply(turns).keys()]).toEqual(['u1_', 'u2_']);
    expect(contentByReply(turns).get('u2_')?.[0]).toMatchObject({ text: 'second' });
    expect(isRunning(turns)).toBe(true);
  });

  it('is not running when the newest turn finished, or when there is nothing', () => {
    expect(isRunning([])).toBe(false);
    const done = buildTurns(entriesOf([started(), event(2, 'turn_finished', { status: 'failed' })]).getState().entries);
    expect(isRunning(done)).toBe(false);
  });

  it('gives a turn with no parts no entry in the reply map', () => {
    const turns = buildTurns(entriesOf([started()]).getState().entries);
    expect(contentByReply(turns).size).toBe(0);
  });
});
