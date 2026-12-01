/**
 * The event store of the session: stored events deduplicated by seq, and the streaming slots in front of them.
 * Ported onto zustand from OpenHands (MIT), src/stores/use-event-store.ts, for this project's frames.
 *
 * One store holds one conversation, so a caller resets it when the conversation changes. Slots live in the same list as
 * stored events and are replaced in place by the event that ends their item; finished says which items are over, so a late
 * delta cannot open a slot that nothing would ever close.
 */
import { create } from 'zustand';
import type { DeltaFrame, ItemStartedFrame, SessionEventRecord } from './frames';
import { abortSlot, appendDeltas, applyDurable, clearSlots, openSlot, ordered } from './slots';
import type { UIEntry } from './slots';

export interface SessionState {
  entries: UIEntry[];
  seen: Set<number>;
  finished: Set<string>;
  lastSeq: number;
  /** Add stored events, from history or from the socket, in any order; one already seen is ignored. */
  addEvents: (records: SessionEventRecord[]) => void;
  openSlot: (frame: ItemStartedFrame) => void;
  appendDeltas: (frames: DeltaFrame[]) => void;
  abortSlot: (itemId: string, attempt?: number) => void;
  clearSlots: () => void;
  reset: () => void;
}

const empty = () => ({ entries: [] as UIEntry[], seen: new Set<number>(), finished: new Set<string>(), lastSeq: 0 });

export const createSessionStore = () =>
  create<SessionState>()((set) => ({
    ...empty(),
    addEvents: (records) =>
      set((state) => {
        let entries = state.entries;
        const seen = new Set(state.seen);
        const finished = new Set(state.finished);
        let lastSeq = state.lastSeq;
        let disordered = false;
        let added = false;
        for (const record of records) {
          if (seen.has(record.seq)) {
            continue;
          }
          seen.add(record.seq);
          added = true;
          if (record.seq < lastSeq) {
            disordered = true;
          }
          lastSeq = Math.max(lastSeq, record.seq);
          if (record.item_id && (record.item_kind === 'text' || record.item_kind === 'reasoning')) {
            finished.add(record.item_id);
          }
          entries = applyDurable(entries, record);
        }
        if (!added) {
          return state;
        }
        return { entries: disordered ? ordered(entries) : entries, seen, finished, lastSeq };
      }),
    openSlot: (frame) =>
      set((state) => {
        if (state.finished.has(frame.item_id)) {
          return state;
        }
        const entries = openSlot(state.entries, frame);
        return entries === state.entries ? state : { entries };
      }),
    appendDeltas: (frames) =>
      set((state) => {
        const entries = appendDeltas(state.entries, frames, (itemId) => state.finished.has(itemId));
        return entries === state.entries ? state : { entries };
      }),
    abortSlot: (itemId, attempt) =>
      set((state) => {
        const entries = abortSlot(state.entries, itemId, attempt);
        return entries === state.entries ? state : { entries };
      }),
    clearSlots: () =>
      set((state) => {
        const entries = clearSlots(state.entries);
        return entries === state.entries ? state : { entries };
      }),
    reset: () => set(() => empty()),
  }));

export const useSessionStore = createSessionStore();
