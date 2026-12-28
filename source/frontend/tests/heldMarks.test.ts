/** 指摘を開いている間の、記号の据え置き */
import { expect, it } from 'vitest';
import { nextHeld, withHeld } from '../src/lib/heldMarks';
import type { Score } from '../src/types/contract';

const now = { a: '（ア）', b: '（イ）' };
const swapped = { a: '（イ）', b: '（ア）' };
const score = (marks: Record<string, string>) => ({ marks }) as unknown as Score;

it('範囲を変えて並びが入れ替わっても、閉じるまで記号は同じ', () => {
  const held = nextHeld(null, 'k', 'a', now);
  expect(nextHeld(held, 'k', 'a', swapped)).toBe(held);
  expect(withHeld(score(swapped), held).marks).toEqual(now);
  expect(nextHeld(held, 'k', null, swapped)).toBeNull();
  expect(withHeld(score(swapped), null).marks).toEqual(swapped);
});
it('別の指摘を開いた時・指摘が増えた減った時は、付け直す', () => {
  const held = nextHeld(null, 'k', 'a', now);
  expect(nextHeld(held, 'k', 'b', swapped)?.marks).toEqual(swapped);
  expect(nextHeld(held, 'k', 'a', { ...swapped, c: '（ウ）' })?.marks).toHaveProperty('c');
  expect(nextHeld(held, 'k', 'a', { a: '（ア）' })?.marks).toEqual({ a: '（ア）' });
});
