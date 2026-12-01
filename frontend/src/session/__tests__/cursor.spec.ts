import { createSeqCursor } from '../cursor';

describe('createSeqCursor', () => {
  it('has no value before the first connect and ignores what it sees then', () => {
    const cursor = createSeqCursor();
    cursor.observe(5);
    expect(cursor.value).toBeNull();
  });

  it('advances over a contiguous run', () => {
    const cursor = createSeqCursor();
    cursor.start(0);
    [1, 2, 3].forEach((seq) => cursor.observe(seq));
    expect(cursor.value).toBe(3);
  });

  it('holds at a gap until the missing seq arrives, then jumps over what was waiting', () => {
    const cursor = createSeqCursor();
    cursor.start(0);
    cursor.observe(1);
    cursor.observe(3);
    cursor.observe(4);
    expect(cursor.value).toBe(1);
    cursor.observe(2);
    expect(cursor.value).toBe(4);
  });

  it('ignores a seq it has already passed', () => {
    const cursor = createSeqCursor();
    cursor.start(10);
    cursor.observe(7);
    cursor.observe(10);
    expect(cursor.value).toBe(10);
  });

  it('steps over a hole that never fills once too many seqs wait behind it', () => {
    const cursor = createSeqCursor();
    cursor.start(0);
    for (let seq = 2; seq <= 1026; seq += 1) {
      cursor.observe(seq);
    }
    expect(cursor.value).toBe(1026);
  });

  it('forgets what was waiting when a new connection starts, and clears to null', () => {
    const cursor = createSeqCursor();
    cursor.start(0);
    cursor.observe(5);
    cursor.start(0);
    cursor.observe(1);
    expect(cursor.value).toBe(1);
    cursor.clear();
    expect(cursor.value).toBeNull();
  });
});
