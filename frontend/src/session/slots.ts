/**
 * Streaming slots: the provisional text of an item that is still being written, and how a stored event takes its place.
 * The slot part of OpenHands (MIT), src/utils/handle-event-for-ui.ts, written for this project's frames.
 *
 * A slot and the durable event that ends its item share one key, item:<item_id>, so the list item keeps its React key
 * when the stored event replaces the slot in place. A tool call has two stored events with one item id (started, then its end);
 * the later one replaces the earlier in place in the same way.
 */
import type { DeltaFrame, ItemKind, ItemStartedFrame, SessionEventRecord } from './frames';

export interface SlotEntry {
  type: 'slot';
  key: string;
  itemId: string;
  kind: ItemKind;
  attempt: number;
  text: string;
}

export interface EventEntry {
  type: 'event';
  key: string;
  event: SessionEventRecord;
}

export type UIEntry = SlotEntry | EventEntry;

const isSlot = (entry: UIEntry): entry is SlotEntry => entry.type === 'slot';

const slotIndex = (entries: UIEntry[], itemId: string): number =>
  entries.findIndex((entry) => isSlot(entry) && entry.itemId === itemId);

export const keyOf = (event: SessionEventRecord): string =>
  event.item_id ? 'item:' + event.item_id : 'seq:' + event.seq;

/** Open the slot an item_started frame announces; a higher attempt starts it over, an equal or lower one is a no-op. */
export function openSlot(entries: UIEntry[], frame: ItemStartedFrame): UIEntry[] {
  const index = slotIndex(entries, frame.item_id);
  if (index === -1) {
    const slot: SlotEntry = {
      type: 'slot',
      key: 'item:' + frame.item_id,
      itemId: frame.item_id,
      kind: frame.kind,
      attempt: frame.attempt,
      text: '',
    };
    return [...entries, slot];
  }
  const slot = entries[index] as SlotEntry;
  if (slot.attempt >= frame.attempt) {
    return entries;
  }
  const next = [...entries];
  next[index] = { ...slot, attempt: frame.attempt, text: '' };
  return next;
}

/**
 * Add a batch of deltas to their slots. A delta with no open slot opens one, since its item_started went by before this
 * socket connected, unless the item is already finished, which is how a straggler of a finished item is kept out.
 */
export function appendDeltas(
  entries: UIEntry[],
  frames: DeltaFrame[],
  isFinished: (itemId: string) => boolean = () => false,
): UIEntry[] {
  let next = entries;
  for (const frame of frames) {
    let index = slotIndex(next, frame.item_id);
    if (index === -1) {
      if (isFinished(frame.item_id)) {
        continue;
      }
      next = openSlot(next, { type: 'item_started', item_id: frame.item_id, kind: frame.kind, attempt: frame.attempt });
      index = slotIndex(next, frame.item_id);
    }
    const slot = next[index] as SlotEntry;
    if (frame.attempt < slot.attempt) {
      continue;
    }
    const base = frame.attempt > slot.attempt ? '' : slot.text;
    const copy = [...next];
    copy[index] = { ...slot, attempt: frame.attempt, text: base + frame.content };
    next = copy;
  }
  return next;
}

/** Drop a slot whose item ended without a durable event; an abort of a superseded attempt leaves the live retry alone. */
export function abortSlot(entries: UIEntry[], itemId: string, attempt?: number): UIEntry[] {
  const index = slotIndex(entries, itemId);
  if (index === -1) {
    return entries;
  }
  if (attempt !== undefined && attempt < (entries[index] as SlotEntry).attempt) {
    return entries;
  }
  return entries.filter((_, position) => position !== index);
}

/** Drop every open slot, on connect and on disconnect: progress frames are not replayed, so a slot cannot survive a gap. */
export function clearSlots(entries: UIEntry[]): UIEntry[] {
  const next = entries.filter((entry) => !isSlot(entry));
  return next.length === entries.length ? entries : next;
}

/** Put a stored event into the list: in place of its slot, in place of an earlier event of the same item, or at the end. */
export function applyDurable(entries: UIEntry[], event: SessionEventRecord): UIEntry[] {
  const key = keyOf(event);
  const entry: EventEntry = { type: 'event', key, event };
  const index = event.item_id ? entries.findIndex((existing) => existing.key === key) : -1;
  if (index === -1) {
    return [...entries, entry];
  }
  const next = [...entries];
  next[index] = entry;
  return next;
}

/** Stored events by seq, then the open slots: for when events arrive out of order, as an older page of history does. */
export function ordered(entries: UIEntry[]): UIEntry[] {
  const stored = entries.filter((entry): entry is EventEntry => !isSlot(entry));
  stored.sort((a, b) => a.event.seq - b.event.seq);
  return [...stored, ...entries.filter(isSlot)];
}
