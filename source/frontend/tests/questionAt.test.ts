/** 紙の空きを押した時に選ぶ設問 */
import { expect, it } from 'vitest';
import { questionAt } from '../src/lib/writingRoom';
import type { Field } from '../src/types/contract';

const field = (id: string, role: string, question_id: string | null, box: number[], page = 1) => ({ id, role, question_id, box, page, deleted: false }) as unknown as Field;
const fields = [
  field('a1', 'answer', '1', [0.1, 0.1, 0.7, 0.2]), field('s1', 'score', '1', [0.75, 0.15, 0.85, 0.2]),
  field('a2', 'answer', '2', [0.1, 0.26, 0.7, 0.36]), field('n', 'name', null, [0.1, 0.9, 0.5, 0.95]),
  field('a3', 'answer', '3', [0.1, 0.1, 0.7, 0.2], 2),
];

it('枠の上と、次の設問までの空きは、その設問', () => {
  expect(questionAt(fields, 1, [0.4, 0.15])).toBe('1');
  expect(questionAt(fields, 1, [0.8, 0.17])).toBe('1');
  expect(questionAt(fields, 1, [0.4, 0.23])).toBe('1');
  expect(questionAt(fields, 1, [0.72, 0.12])).toBe('1');
  expect(questionAt(fields, 1, [0.4, 0.3])).toBe('2');
  expect(questionAt(fields, 2, [0.4, 0.15])).toBe('3');
});
it('設問から離れた所と、記名欄は選ばない', () => {
  expect(questionAt(fields, 1, [0.4, 0.04])).toBeNull();
  expect(questionAt(fields, 1, [0.4, 0.7])).toBeNull();
  expect(questionAt(fields, 1, [0.3, 0.92])).toBeNull();
});
