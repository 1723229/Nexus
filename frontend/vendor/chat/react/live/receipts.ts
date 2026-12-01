import { atom } from 'jotai';
import type { PrimitiveAtom } from 'jotai';

/** Browser receipt times are transient and never persisted with server timing metadata. */
export const phaseReceipts: PrimitiveAtom<ReadonlyMap<string, ReadonlyMap<number, number>>> = atom<
  ReadonlyMap<string, ReadonlyMap<number, number>>
>(new Map());
