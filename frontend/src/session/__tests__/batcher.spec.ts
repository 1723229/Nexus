import { createDeltaBatcher } from '../batcher';
import type { DeltaFlushScheduler } from '../batcher';
import type { DeltaFrame } from '../frames';

const delta = (order: number, content: string): DeltaFrame => ({
  type: 'delta',
  item_id: 'i1',
  kind: 'text',
  attempt: 1,
  order,
  content,
});

function manualScheduler() {
  const callbacks = new Map<number, () => void>();
  let next = 1;
  const scheduler: DeltaFlushScheduler = {
    schedule: (callback) => {
      const handle = next++;
      callbacks.set(handle, callback);
      return handle;
    },
    cancel: (handle) => {
      callbacks.delete(handle);
    },
  };
  return { scheduler, callbacks, runAll: () => [...callbacks.values()].forEach((callback) => callback()) };
}

describe('createDeltaBatcher', () => {
  it('commits many deltas in one batch at the next frame', () => {
    const commit = jest.fn();
    const { scheduler, callbacks, runAll } = manualScheduler();
    const batcher = createDeltaBatcher(commit, scheduler);

    batcher.enqueue(delta(0, 'a'));
    batcher.enqueue(delta(1, 'b'));
    expect(callbacks.size).toBe(1);
    expect(commit).not.toHaveBeenCalled();
    runAll();

    expect(commit).toHaveBeenCalledTimes(1);
    expect(commit.mock.calls[0][0].map((frame: DeltaFrame) => frame.content)).toEqual(['a', 'b']);
  });

  it('flushes at once and cancels the pending frame, so a later frame cannot overtake the text', () => {
    const commit = jest.fn();
    const { scheduler, callbacks } = manualScheduler();
    const batcher = createDeltaBatcher(commit, scheduler);

    batcher.enqueue(delta(0, 'a'));
    batcher.flush();

    expect(commit).toHaveBeenCalledTimes(1);
    expect(callbacks.size).toBe(0);
  });

  it('flushing with nothing buffered commits nothing', () => {
    const commit = jest.fn();
    createDeltaBatcher(commit, manualScheduler().scheduler).flush();
    expect(commit).not.toHaveBeenCalled();
  });

  it('drops what is buffered on reset', () => {
    const commit = jest.fn();
    const { scheduler, callbacks } = manualScheduler();
    const batcher = createDeltaBatcher(commit, scheduler);

    batcher.enqueue(delta(0, 'a'));
    batcher.reset();
    batcher.flush();

    expect(commit).not.toHaveBeenCalled();
    expect(callbacks.size).toBe(0);
  });

  it('schedules a new frame for what is enqueued after a flush', () => {
    const commit = jest.fn();
    const { scheduler, callbacks, runAll } = manualScheduler();
    const batcher = createDeltaBatcher(commit, scheduler);

    batcher.enqueue(delta(0, 'a'));
    batcher.flush();
    batcher.enqueue(delta(1, 'b'));
    expect(callbacks.size).toBe(1);
    runAll();

    expect(commit).toHaveBeenCalledTimes(2);
  });
});
