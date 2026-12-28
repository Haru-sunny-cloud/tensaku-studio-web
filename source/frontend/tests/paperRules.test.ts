/** 紙に刷られる点の書き方と印の決まり。paperRules.json は、組版の道具で実際に組んだ結果（作り話）。backend/tests/test_paper_rules.py が同じ表を道具と照らす */
import { describe, expect, it } from 'vitest';
import { deductionFor, earnedWith, printedPoints } from '../src/lib/paperScore';
import { losesFlower, stampHint, stampWord } from '../src/lib/stamps';
import type { Answer, Field, Issue, Question, QuestionScore } from '../src/types/contract';
import RULES from './paperRules.json';

type Rule = (typeof RULES)[number];
const nameOf = (r: Rule) => `${r.method} 項目${JSON.stringify(r.items)} 失点${JSON.stringify(r.issues.map((i) => i[0]))}${r.blank ? ' 白紙' : ''}`;
const questionOf = (r: Rule) => ({
  id: '1', title: '', method: r.method, max_points: r.max, sections: [], items: r.items.map((points, i) => ({ id: `i${i}`, label: '', points, section_id: null })),
}) as unknown as Question;
const issuesOf = (r: Rule) => r.issues.map(([deduction, item], i) => ({
  id: `f${i}`, question_id: '1', item_id: item === null ? null : `i${item}`, kind: deduction ? '通常' : '減点なし', deduction,
})) as unknown as Issue[];
const answerOf = (r: Rule, issues: Issue[]) => ({
  issues, fields: [{ id: 'a', role: 'answer', deleted: false, question_id: '1', content: r.blank ? '空欄' : '文' }],
}) as unknown as Answer;
const scoreOf = (r: Rule) => ({
  question_id: '1', method: r.method, max_points: r.max, subtotal: r.subtotal, display: '', items: r.scored.map(([points, result]) => ({ item_id: '', points, result })),
}) as unknown as QuestionScore;

describe('点の書き方は、紙と同じ', () => {
  it.each(RULES.filter((r) => r.issues.length).map((r) => [nameOf(r), r] as const))('%s', (_, r) => {
    const issues = issuesOf(r);
    const last = issues[issues.length - 1];
    // 書きかけの指摘は、まだ答案に入っていない
    expect(printedPoints(questionOf(r), answerOf(r, issues.slice(0, -1)), last)).toBe(r.points[issues.length - 1]);
  });
});

describe('○×・加点の設問の点は、取れた点で選ぶ（0 は 0点）', () => {
  const make = (method: string, items: number[], losses: [number, number][] = []) => {
    const r = { ...RULES[0], method, items, issues: losses } as unknown as Rule;
    const [q, a] = [questionOf(r), answerOf(r, issuesOf(r))];
    return { q, a, lost: (n: number, item = 0) => deductionFor(q, q.items[item], a, 'new', n) };
  };
  it('0 は丸ごと落とし、満点は引かない', () => {
    for (const [method, items] of [['一致', [4]], ['加点', [4]], ['加点', [4, 6]]] as [string, number[]][]) {
      const { lost } = make(method, items);
      expect([lost(0), lost(4)]).toEqual([4, 0]);
    }
    expect(make('加点', [4]).lost(1)).toBe(3);
    expect(make('加点', [4, 6]).lost(1, 1)).toBe(5);
  });
  it('紙に刷る札は変わらない', () => {
    const { q, a, lost } = make('加点', [4]);
    const text = (n: number) => printedPoints(q, a, { id: 'new', item_id: 'i0', kind: '通常', deduction: lost(n)! });
    expect([text(0), text(1)]).toEqual(['＋0/4', '＋0/3']);
  });
  it('同じ項目の2つ目の指摘でも、選んだ数が項目の取れた点になる。取れない点は選べない', () => {
    const one = make('加点', [5], [[2, 0]]);
    expect([one.lost(0), one.lost(1), one.lost(3), one.lost(4)]).toEqual([3, 2, 0, null]);
    const two = make('加点', [5, 5], [[2, 0]]);
    expect([two.lost(0), two.lost(1), two.lost(3), two.lost(4)]).toEqual([5, 4, 2, null]);
    expect(make('加点', [5], [[5, 0]]).lost(0)).toBe(5);
    for (const { q, a, lost } of [one, two]) for (const n of [0, 1, 2, 3]) expect(earnedWith(q, q.items[0], a, 'new', lost(n)!)).toBe(n);
  });
});

describe('印の案内は、紙に刷られる印と同じ', () => {
  it.each(RULES.filter((r) => r.body && !r.ungraded && r.verdict !== '花' && r.subtotal < r.max).map((r) => [nameOf(r), r] as const))('%s', (_, r) => {
    expect(stampWord(scoreOf(r), r.blank)).toBe(r.stamp);
    expect(stampHint(scoreOf(r), r.blank, r.body)).toBe(r.stamp && `「${r.stamp}」の印が付きます`);
  });
  it('はなまるは1ページに1つ。配点の大きい方、同じなら前の設問が取る', () => {
    const qs = [['1', 5], ['2', 10], ['3', 10], ['4', 5]].map(([id, max]) => ({ id, max_points: max })) as unknown as Question[];
    const fields = qs.map((q) => ({ role: 'number', deleted: false, question_id: q.id, page: q.id === '4' ? 2 : 1 })) as unknown as Field[];
    const scores = qs.map((q) => ({ question_id: q.id, subtotal: q.max_points, max_points: q.max_points })) as unknown as QuestionScore[];
    const loses = (body: (id: string) => string) => qs.filter((q) => losesFlower(q, qs, fields, scores, body)).map((q) => q.id);
    expect(loses(() => '語順がよいです。')).toEqual(['1', '3']);
    expect(loses((id) => (id === '2' ? '正しく書けています。' : ''))).toEqual([]);
  });
});
