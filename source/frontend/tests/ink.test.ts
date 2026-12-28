/** 紙に重ねる赤入れの、どこが今のままで、どこが古いか。文は作り話 */
import { describe, expect, it } from 'vitest';
import { freshness, relabel, same, type Ink } from '../src/lib/ink';
import type { Answer, AnswerEnvelope, Build, Issue, IssueText } from '../src/types/contract';

const text = (why: string) => ({ correct: '直し', on_answer: null, rule: '', why }) as unknown as IssueText;
const issue = (id: string, x0 = 0, why = '理由です。') => ({
  id, question_id: '1', kind: '通常', deduction: 1, item_id: null, section_id: null, text: text(why),
  target: { field_id: 'f', type: 'spans', mark: 'underline', spans: [{ line: 0, x0, x1: x0 + 1 }], text: '語', text_source: null },
}) as unknown as Issue;
const answer = (...issues: Issue[]) => ({ issues }) as unknown as Answer;
const ink = (issues: Issue[], together: string[] = []): Ink => ({
  pages: [{ width: 1, height: 1, paths: [], texts: together.length ? [{ x: 0, y: 0, w: 1, size: 10, font: 'zen', text: '（ア）−1（イ）−1', color: '#f00', stroke: null, marks: together }] : [] }],
  snapshot: { issues: Object.fromEntries(issues.map((i) => [i.id, i])), comments: {}, overall: { reply: '', strengths: '', mistakes: '', improvement: '', next: '' } },
});
const none = () => undefined;

describe('紙の赤入れの新しさ', () => {
  it('キーの並びと、無い値と null の違いでは、変わったことにしない', () => {
    expect(same({ a: 1, b: [1, { c: null }] }, { b: [1, {}], a: 1 })).toBe(true);
    expect(same({ a: 1 }, { a: 2 })).toBe(false);
  });
  it('触っていない指摘は、場所も文もそのまま', () => {
    const f = freshness(ink([issue('a')]), answer(issue('a')), none);
    expect([...f.placed, ...f.written]).toEqual(['a', 'a']);
  });
  it('文を書き直すと、文だけが古くなる（書きかけも同じ）', () => {
    expect(freshness(ink([issue('a')]), answer(issue('a', 0, '別の理由です。')), none)).toEqual({ placed: new Set(['a']), written: new Set() });
    expect(freshness(ink([issue('a')]), answer(issue('a')), () => text('書きかけ')).written.size).toBe(0);
  });
  it('場所を動かした指摘と、足した指摘は、その場で描く', () => {
    const f = freshness(ink([issue('a')]), answer(issue('a', 3), issue('b')), none);
    expect(f.placed.size).toBe(0);
  });
  it('今の内容で組んだ紙なら、下線が重なって紙では1本にまとまっていても、文は薄くしない', () => {
    const merged = ink([issue('a', 0), issue('b', 1)]);
    const now = answer(issue('a', 0.5), issue('b', 1));
    expect([...freshness(merged, now, none).written]).toEqual(['b']);
    expect([...freshness(merged, now, none, true).written]).toEqual(['a', 'b']);
    expect([...freshness(merged, now, none, true).placed]).toEqual(['b']);        // 線は、自分の引いた所に出す
    expect(freshness(merged, now, () => text('書きかけ'), true).written.size).toBe(0);
  });
  it('刷らない控え（語句・手で動かした印）だけの違いは、古いとみなさない', () => {
    const b = issue('a');
    b.target = { ...b.target, text: '別の読み', text_source: 'manual', spans: b.target.spans.map((s) => ({ ...s, manual: true })) };
    expect([...freshness(ink([issue('a')]), answer(b), none).written]).toEqual(['a']);
  });
  it('同じ語に並ぶ指摘は、1つでも動いたら全部を描き直す', () => {
    const f = freshness(ink([issue('a'), issue('b'), issue('c')], ['a', 'b']), answer(issue('a'), issue('b', 3), issue('c')), none);
    expect([...f.placed]).toEqual(['c']);
  });
  it('前に指摘を足して記号がずれたら、字だけを今の記号に替える', () => {
    const env = { answer: answer(issue('a')), score: { marks: { a: 'イ' }, issue_points: { a: '−1' } } } as unknown as AnswerEnvelope;
    const build = { marks: { a: 'ア' } } as unknown as Build;
    expect(relabel('（ア）−1　理由です。', ['a'], build, env)).toBe('（イ）−1　理由です。');
    expect(relabel('（ア）−2', ['a'], build, env)).toBe('（イ）−1');
  });
});
