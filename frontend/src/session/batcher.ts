/**
 * Commits buffered delta frames at most once per animation frame. Ported from OpenHands (MIT),
 * src/utils/streaming-delta-batcher.ts.
 *
 * A fast model must not force a store commit and a re-render per token. Callers must flush() before any other frame, so an
 * item_started, an abort or a durable event cannot overtake text that was streamed ahead of it.
 */
import type { DeltaFrame } from './frames';

/** Schedules one deferred callback; the animation frame by default. */
export interface DeltaFlushScheduler {
  schedule: (callback: () => void) => number;
  cancel: (handle: number) => void;
}

const defaultScheduler: DeltaFlushScheduler =
  typeof requestAnimationFrame === 'function'
    ? {
        schedule: (callback) => requestAnimationFrame(callback),
        cancel: (handle) => cancelAnimationFrame(handle),
      }
    : {
        schedule: (callback) => setTimeout(callback, 16) as unknown as number,
        cancel: (handle) => clearTimeout(handle),
      };

export interface DeltaBatcher {
  /** Buffer a delta; a flush is scheduled for the next frame unless one is already. */
  enqueue: (frame: DeltaFrame) => void;
  /** Commit what is buffered now. */
  flush: () => void;
  /** Drop what is buffered without committing it, on unmount or when the conversation changes. */
  reset: () => void;
}

export function createDeltaBatcher(
  commit: (frames: DeltaFrame[]) => void,
  scheduler: DeltaFlushScheduler = defaultScheduler,
): DeltaBatcher {
  let pending: DeltaFrame[] = [];
  let handle: number | null = null;

  const cancelHandle = () => {
    if (handle !== null) {
      scheduler.cancel(handle);
      handle = null;
    }
  };

  const flush = () => {
    cancelHandle();
    if (pending.length === 0) {
      return;
    }
    const batch = pending;
    pending = [];
    commit(batch);
  };

  return {
    enqueue: (incoming) => {
      pending.push(incoming);
      if (handle === null) {
        handle = scheduler.schedule(flush);
      }
    },
    flush,
    reset: () => {
      cancelHandle();
      pending = [];
    },
  };
}
