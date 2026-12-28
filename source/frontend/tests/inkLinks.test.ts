/** 紙の「→8ページに続く」と「問1の続き」から、行き来する先。架空の文だけを使う */
import { describe, expect, it } from 'vitest';
import { linkOf, restSpot, type Ink, type InkText } from '../src/lib/ink';
import type { Build } from '../src/types/contract';

const line = (text: string, y: number, extra: Partial<InkText> = {}): InkText =>
  ({ x: 60, y, w: 100, size: 9, font: 'zen', text, color: '#db1a1a', stroke: null, question: '1', issue: null, block: 'text:1', ...extra });
const rest = { block: 'rest:1' };
const first = { width: 600, height: 800, paths: [], texts: [line('（ア）−3　時制の誤りです。', 100, { issue: 'i1' }), line('→2ページに続く', 112)] };
const second = { width: 600, height: 800, paths: [], texts: [
  line('問1の続き', 400, rest), line('（ア）過去の話です。', 412, { ...rest, issue: 'i1' }), line('問1の続き', 424, rest)] };
const ink = { pages: [first, second], snapshot: {} } as unknown as Ink;
const build = (next: object[] = []) => ({ next_page: next }) as unknown as Build;

describe('続きの行き来', () => {
  it('行き先の行は続きへ、続きの頭は元の設問へ。指摘の文と、短評に同じ字を書いた行は、直す所のまま', () => {
    expect(first.texts.map((t) => linkOf(first, t))).toEqual([null, 'rest']);
    expect(second.texts.map((t) => linkOf(second, t))).toEqual(['home', null, null]);
    expect(linkOf(first, line('→このページの下に続く', 112))).toBe('rest');
    expect(linkOf(first, line('→2ページに続く話です', 112))).toBeNull();
  });
  it('番号に「問」が入る設問の頭も分かる', () => {
    const t = line('5-問2の続き', 400, { question: '5-問2', block: 'rest:5-問2' });
    expect(linkOf({ ...second, texts: [t] }, t)).toBe('home');
  });
  it('続きは答案の空き、なければ別紙の題の所', () => {
    expect(restSpot(ink, build(), '1')).toEqual({ page: 2, x: 0.1, y: 0.5 });
    expect(restSpot(ink, build([{ question_id: '3', page: 3, title: [0.1, 0.08, 0.5, 0.1] }]), '3')).toEqual({ page: 3, x: 0.1, y: 0.08 });
    expect(restSpot(ink, build(), '3')).toBeNull();
  });
});
