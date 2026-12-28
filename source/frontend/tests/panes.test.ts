/** 答案と解答解説を並べる幅の計算 */
import { describe, expect, it } from 'vitest';
import { PAPER_MIN, splitPanes } from '../src/lib/panes';

describe('並べ方', () => {
  it('初めは同じ幅。引いても、紙が狭くなりすぎない', () => {
    expect(splitPanes(1025, 0.5, true)).toMatchObject({ both: 1024, half: 512, key: 512 });
    expect(splitPanes(1025, 0.1, true).key).toBe(452);
    expect(splitPanes(1025, 0.9, true).key).toBe(1024 - PAPER_MIN);
    expect(splitPanes(601, 0.9, true)).toMatchObject({ min: 300, max: 300, key: 300 });
  });
});
