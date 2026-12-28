import { describe, expect, it } from 'vitest';
import { transcriptHint } from '../src/lib/transcript';

describe('別紙に写していない行の案内', () => {
  it('何も認めていない間は、手書きのまま載る', () => expect(transcriptHint([[null, null]])).toBe('打たなければ、手書きのまま載ります。'));
  it('1行だけ写した欄は、残りの行の数を出す', () => expect(transcriptHint([['My grandmother', null]])).toMatch(/^あと1行。/));
  it('ほかの欄が手つかずなら、その欄だけ手書きだと分かる', () => expect(transcriptHint([['a'], [null]])).toBe('残りの1行は、手書きのまま載ります。'));
  it('全部写したら、何も出さない', () => expect(transcriptHint([['a', 'b'], ['c']])).toBe(''));
});
