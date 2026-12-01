/**
 * Resume cursor for the session socket. Ported from OpenHands (MIT), src/utils/session-seq-cursor.ts.
 *
 * The cursor is the highest seq with nothing missing below it, so a reconnect that asks for everything after it skips
 * nothing that was still in flight when the socket dropped.
 */
export interface SeqCursor {
  /** Highest seq with no gap below it, or null before the first connect. */
  readonly value: number | null;
  /** Begin a connection that replays everything after base. */
  start: (base: number) => void;
  observe: (seq: number) => void;
  clear: () => void;
}

/** How far past a gap to wait before stepping over it, so a seq that never arrives cannot freeze the cursor. */
const MAX_AHEAD = 1024;

export function createSeqCursor(): SeqCursor {
  let value: number | null = null;
  let ahead = new Set<number>();

  const drain = () => {
    while (value !== null && ahead.has(value + 1)) {
      value += 1;
      ahead.delete(value);
    }
  };

  return {
    get value() {
      return value;
    },
    start: (base) => {
      value = base;
      // What was seen past a gap is replayed on this connection and deduplicated.
      ahead = new Set();
    },
    observe: (seq) => {
      if (value === null || seq <= value) {
        return;
      }
      ahead.add(seq);
      drain();
      if (ahead.size > MAX_AHEAD) {
        value = Math.min(...ahead) - 1;
        drain();
      }
    },
    clear: () => {
      value = null;
      ahead = new Set();
    },
  };
}
