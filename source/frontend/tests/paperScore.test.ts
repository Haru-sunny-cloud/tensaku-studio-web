/** 紙の得点欄の所で点を付ける時の、置き場所・表示・送る値 */
import { describe, expect, it } from 'vitest';
import {
  CONTROL_SIZE, itemState, judgedLoss, markedTotal, nextOpen, placeControls, questionPoints, toJudgement, ungradedNote,
} from '../src/lib/paperScore';
import type { Answer, Field, Method, Question, Score } from '../src/types/contract';

const question = (id: string, method: Method, points: number[]) => ({
  id, method, title: '', max_points: points.reduce((a, b) => a + b, 0), sections: [],
  items: points.map((p, n) => ({ id: `${id}-${n}`, label: '正答', points: p, section_id: null, legacy: {} })),
}) as unknown as Question;
const field = (question_id: string, role: string, box: number[], page = 1) =>
  ({ id: `${question_id}${role}${box}`, question_id, role, page, box, deleted: false, content: '記号' }) as unknown as Field;
const answer = (over: object = {}) => ({ fields: [], issues: [], judgements: [], ...over }) as unknown as Answer;

const W = 600;
const H = 850;
const mark = question('1', '一致', [4]);

describe('置き場所', () => {
  it('得点欄に重ねる。欄より広いボタンは左の端をそろえ、手前の答案の字を隠さない。減点の設問は「正しい」の ○ だけ', () => {
    const [p, ...rest] = placeControls([mark, question('2', '減点', [])], [
      field('1', 'answer', [0.1, 0.1, 0.8, 0.2]), field('1', 'score', [0.85, 0.15, 0.92, 0.19]), field('2', 'score', [0.85, 0.3, 0.92, 0.34]),
    ], W, H);
    expect(rest.map((x) => x.kind)).toEqual(['right']);
    expect(p.kind).toBe('marks');
    expect(p.left).toBeCloseTo(0.85 * W);
    const [wide] = placeControls([mark], [field('1', 'score', [0.6, 0.15, 0.9, 0.19])], W, H);
    expect(wide.left + CONTROL_SIZE.marks.width / 2).toBeCloseTo(0.75 * W);
    expect(p.top + CONTROL_SIZE.marks.height / 2).toBeCloseTo(0.17 * H);
  });
  it('得点欄がなければ、1つ目の解答欄の右。隣の欄に掛かるなら、欄の中の右の端', () => {
    const own = field('1', 'answer', [0.1, 0.1, 0.4, 0.15]);
    const [free] = placeControls([mark], [field('1', 'answer', [0.1, 0.3, 0.4, 0.35]), own], W, H);
    expect(free.left).toBeCloseTo(0.4 * W + 4);
    expect(free.top).toBeLessThan(0.2 * H);
    const [inside] = placeControls([mark], [own, field('2', 'answer', [0.42, 0.1, 0.8, 0.15])], W, H);
    expect(inside.left + CONTROL_SIZE.marks.width).toBeLessThanOrEqual(0.4 * W);
  });
  it('紙からはみ出さない。狭い紙では一緒に小さくする', () => {
    const [p] = placeControls([mark], [field('1', 'score', [0.95, 0.985, 1, 1])], 220, 311);
    expect(p.scale).toBe(0.5);
    expect(p.left + CONTROL_SIZE.marks.width / 2).toBeLessThanOrEqual(220);
    expect(p.top + CONTROL_SIZE.marks.height / 2).toBeLessThanOrEqual(311);
  });
  it('加点は5点まで並べる。詰まった用紙と6点からは短い形、項目が2つ以上なら一覧', () => {
    const kinds = (qs: Question[], gap: number) =>
      placeControls(qs, qs.map((q, n) => field(q.id, 'score', [0.85, 0.1 + n * gap, 0.92, 0.12 + n * gap])), W, H).map((p) => p.kind);
    const few = question('a', '加点', [5]);
    const many = question('b', '加点', [6]);
    expect(kinds([few, many, question('c', '一致', [2, 3])], 0.2)).toEqual(['points', 'short', 'list']);
    expect(kinds([few, many], 0.03)).toEqual(['short', 'short']);
  });
});

describe('点と「まだ」', () => {
  const q2 = question('2', '加点', [6]);
  const score = (ungraded: string[]) => ({
    ungraded_item_ids: ungraded, questions: [{ question_id: '1', subtotal: 0 }, { question_id: '2', subtotal: 3 }],
  }) as unknown as Score;
  it('まだの設問は0点と書かない', () => {
    expect(questionPoints(score(['1-0']), mark)).toBe('まだ');
    expect(questionPoints(score([]), mark)).toBe('0 / 4');
    expect(questionPoints(null, mark)).toBe('– / 4');
    expect(ungradedNote(score(['1-0', '2-0']), [mark, q2])).toBe('まだ 2問');
    expect(ungradedNote(score([]), [mark, q2])).toBe('');
    const both = { total: 15, questions: [{ question_id: '1', subtotal: 10 }, { question_id: '2', subtotal: 5 }] } as unknown as Score;
    expect([markedTotal(both, new Set()), markedTotal(both, new Set(['1']))]).toEqual([15, 5]);
  });
  it('指摘 → 白紙 → 判定の順で決める。返事待ちの判定を先に見せる', () => {
    const item = q2.items[0];
    const half = { item_id: item.id, result: '裁量', points: 2 };
    expect(itemState(q2, item, answer())).toEqual({ earned: null, by: null });
    expect(itemState(q2, item, answer({ judgements: [half] }))).toEqual({ earned: 2, by: 'judgement' });
    expect(itemState(q2, item, answer({ judgements: [half] }), { result: null, points: null }).earned).toBeNull();
    expect(itemState(q2, item, answer({ judgements: [half], issues: [{ id: 'x', item_id: item.id, deduction: 6 }] })))
      .toEqual({ earned: 0, by: 'finding', issueId: 'x' });
    const blank = { ...field('2', 'answer', [0, 0, 1, 1]), content: '空欄' };
    expect(itemState(q2, item, answer({ fields: [blank] }))).toEqual({ earned: 0, by: 'blank' });
    expect(itemState(q2, item, answer({ fields: [blank] }), { result: '得た', points: null }).earned).toBe(6);
  });
  it('点を判定に直す。失った点は × と途中の点だけ', () => {
    const item = q2.items[0];
    expect([null, 0, 2, 6].map((n) => toJudgement(item, n))).toEqual([
      { result: null, points: null }, { result: '得ていない', points: null }, { result: '裁量', points: 2 }, { result: '得た', points: null },
    ]);
    expect([null, 0, 2, 6].map((n) => judgedLoss(item, toJudgement(item, n)))).toEqual([null, 6, 4, null]);
  });
  it('キーの後は、後ろのまだの設問へ。なければ頭から。全部付いていれば動かない', () => {
    const qs = [mark, question('d', '減点', []), q2, question('3', '一致', [1])];
    expect(nextOpen(qs, '1', () => true)?.id).toBe('d');
    expect(nextOpen(qs, '1', (q) => q.id !== 'd')?.id).toBe('2');
    expect(nextOpen(qs, '3', (q) => q.id !== '2')?.id).toBe('1');
    expect(nextOpen(qs, '3', () => false)).toBeNull();
    expect(nextOpen([mark], '1', () => true)).toBeNull();
  });
});
