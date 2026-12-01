import { createSessionStore } from '../store';
import type { DeltaFrame, ItemStartedFrame, SessionEventRecord } from '../frames';

const started = (item_id: string, attempt = 1): ItemStartedFrame => ({ type: 'item_started', item_id, kind: 'text', attempt });

const delta = (item_id: string, order: number, content: string, attempt = 1): DeltaFrame => ({
  type: 'delta',
  item_id,
  kind: 'text',
  attempt,
  order,
  content,
});

const record = (
  seq: number,
  event_type: string,
  item_id: string | null = null,
  payload: Record<string, unknown> = {},
): SessionEventRecord => ({
  seq,
  event_id: 'e' + seq,
  event_type,
  turn_id: 1,
  attempt_number: 1,
  item_id,
  item_kind: item_id && event_type.startsWith('assistant') ? 'text' : null,
  schema_version: 1,
  payload,
  created_at: null,
});

describe('session store', () => {
  it('collects the deltas of an item in its slot', () => {
    const store = createSessionStore();
    store.getState().openSlot(started('i1'));
    store.getState().appendDeltas([delta('i1', 0, 'he'), delta('i1', 1, 'llo')]);
    expect(store.getState().entries).toMatchObject([{ type: 'slot', key: 'item:i1', text: 'hello' }]);
  });

  it('opens a slot for a delta whose item_started went by before the socket connected', () => {
    const store = createSessionStore();
    store.getState().appendDeltas([delta('i1', 4, 'tail')]);
    expect(store.getState().entries).toMatchObject([{ type: 'slot', text: 'tail' }]);
  });

  it('replaces the slot in place with the stored event, under the same key', () => {
    const store = createSessionStore();
    store.getState().addEvents([record(1, 'turn_started')]);
    store.getState().openSlot(started('i1'));
    store.getState().addEvents([record(2, 'assistant_text', 'i1', { text: 'hello' })]);
    const entries = store.getState().entries;
    expect(entries.map((entry) => entry.type)).toEqual(['event', 'event']);
    expect(entries[1].key).toBe('item:i1');
  });

  it('ignores a delta that arrives after the stored event of its item', () => {
    const store = createSessionStore();
    store.getState().addEvents([record(2, 'assistant_text', 'i1')]);
    store.getState().appendDeltas([delta('i1', 9, 'late')]);
    store.getState().openSlot(started('i1'));
    expect(store.getState().entries).toHaveLength(1);
  });

  it('lets a higher attempt supersede a lower one and ignores a lower one afterwards', () => {
    const store = createSessionStore();
    store.getState().openSlot(started('i1'));
    store.getState().appendDeltas([delta('i1', 0, 'a')]);
    store.getState().openSlot(started('i1', 2));
    store.getState().appendDeltas([delta('i1', 0, 'b', 2), delta('i1', 1, 'x', 1)]);
    expect(store.getState().entries).toMatchObject([{ attempt: 2, text: 'b' }]);
  });

  it('aborts a slot, but not for a superseded attempt', () => {
    const store = createSessionStore();
    store.getState().openSlot(started('i1', 2));
    store.getState().abortSlot('i1', 1);
    expect(store.getState().entries).toHaveLength(1);
    store.getState().abortSlot('i1', 2);
    expect(store.getState().entries).toHaveLength(0);
  });

  it('clears the slots and keeps the stored events', () => {
    const store = createSessionStore();
    store.getState().addEvents([record(1, 'turn_started')]);
    store.getState().openSlot(started('i1'));
    store.getState().clearSlots();
    expect(store.getState().entries).toHaveLength(1);
  });

  it('ignores an event it has seen and orders older ones by seq', () => {
    const store = createSessionStore();
    store.getState().addEvents([record(5, 'turn_started')]);
    store.getState().addEvents([record(5, 'turn_started'), record(3, 'note')]);
    const seqs = store.getState().entries.map((entry) => (entry.type === 'event' ? entry.event.seq : -1));
    expect(seqs).toEqual([3, 5]);
    expect(store.getState().lastSeq).toBe(5);
  });

  it('turns the two stored events of a tool call into one entry', () => {
    const store = createSessionStore();
    store.getState().addEvents([record(2, 'tool_call', 't1', { status: 'started' })]);
    store.getState().addEvents([record(4, 'tool_call', 't1', { status: 'completed' })]);
    expect(store.getState().entries).toMatchObject([{ key: 'item:t1', event: { seq: 4 } }]);
  });

  it('forgets everything on reset', () => {
    const store = createSessionStore();
    store.getState().addEvents([record(1, 'turn_started')]);
    store.getState().reset();
    expect(store.getState().entries).toHaveLength(0);
    expect(store.getState().lastSeq).toBe(0);
  });
});
