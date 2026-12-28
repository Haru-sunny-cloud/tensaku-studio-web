/** 答案の紙の上の案内と、書く欄に合わせて紙を動かす合図。サーバーは偽物で、文は作り話 */
import { act, createElement, type ComponentType } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../src/api/client', async (original) => {
  const real = await original<typeof import('../src/api/client')>();
  const api = new Proxy({} as Record<string, unknown>, { get: (t, k: string) => (t[k] ??= vi.fn(async () => ({ lines: [] }))) });
  return { ...real, api };
});
vi.mock('../src/api/events', () => ({ probeServer: vi.fn(async () => true), whenServerUp: vi.fn(async () => undefined) }));

import { AnswerCanvas } from '../src/components/AnswerCanvas';
import { OverallCard } from '../src/components/OverallCard';
import { PageView } from '../src/components/canvas/PageView';
import { keepInside } from '../src/lib/pdfViewport';
import { SHOW_FIELD } from '../src/lib/showField';
import { writingRoom } from '../src/lib/writingRoom';
import { useStudio } from '../src/store/studioStore';
import type { Field } from '../src/types/contract';

const field = (id: string, role: string, y: number, confirmed = false) => ({
  id, role, page: 1, question_id: role === 'answer' || role === 'score' ? '1' : null, box: [0.1, y, 0.8, y + 0.05], confirmed, deleted: false, content: '文', rows: [],
});
const FIELDS = [field('n', 'name', 0.05), field('a', 'answer', 0.2), field('s', 'score', 0.3)];
const issue = {
  id: 'i1', question_id: '1', item_id: null, section_id: null, extra_id: '1-追1', kind: '通常', deduction: 1, needs_position_check: false,
  target: { field_id: 'a', type: 'field', mark: 'bracket', spans: [], text: '', text_source: null }, text: { why: '' },
};

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
let root: Root;
let box: HTMLElement;
async function show<P extends object>(part: ComponentType<P>, props: P, over: object = {}, state: object = {}) {
  const answer = {
    id: 'a1', assignment_id: 'as1', revision: 1, page_count: 1, page_width_pt: 595, page_height_pt: 842, normalized_sha256: '0'.repeat(64), layout_status: 'confirmed', status: 'editing',
    fields: FIELDS, issues: [], judgements: [], correct: [], comments: [], nudges: [], exported: null, student: { name: '' }, student_message: '',
    overall: { reply: '', strengths: '', mistakes: '', improvement: '', next: '' }, ...over,
  };
  useStudio.setState({
    project: { id: 'p1', answers: [answer], assignments: [{ id: 'as1', max_points: 5, questions: [{ id: '1', title: '', max_points: 5, method: '減点', items: [], sections: [] }] }] },
    answerId: 'a1', mode: 'annotate', pending: null, unsavedDrafts: {}, activeQuestionId: '1',
    envelopes: { 'p1/a1': { answer, score: null, checks: [], can_undo: false, can_redo: false } }, ...state,
  } as never);
  await act(async () => root.render(createElement(part, props)));
}

beforeEach(() => { box = document.body.appendChild(document.createElement('div')); root = createRoot(box); });
afterEach(() => { act(() => root.unmount()); box.remove(); });

describe('なぞれば指摘が付くことの案内', () => {
  const hint = () => /なぞると、指摘を付けられます/.test(box.textContent ?? '');
  it('指摘が1件もない間だけ出す', async () => {
    await show(AnswerCanvas, {});
    expect(hint()).toBe(true);
    await show(AnswerCanvas, {}, { issues: [issue] });
    expect(hint()).toBe(false);
  });
  it('書き始めた時・枠を直している時・枠を探している時は出さない', async () => {
    await show(AnswerCanvas, {}, {}, { unsavedDrafts: { 'p1/a1': [{ ...issue, chosen: false, text: { on_answer: '語の形です。', rule: '', why: '' } }] } });
    expect(hint()).toBe(false);
    await show(AnswerCanvas, {}, {}, { mode: 'adjust' });
    expect(hint()).toBe(false);
    await show(AnswerCanvas, {}, { layout_status: 'detecting' });
    expect(hint()).toBe(false);
  });
});

describe('枠が合っているか聞いている間', () => {
  it('検出した枠を全部、未確認の色で出す。確かめたら、開いている設問の枠だけに戻る', async () => {
    await show(PageView, { width: 600, page: 1 }, { layout_status: 'review' });
    expect(box.querySelectorAll('.paper-field-ask')).toHaveLength(3);
    expect(box.querySelectorAll('.paper-field-hint')).toHaveLength(0);
    await show(PageView, { width: 600, page: 1 });
    expect(box.querySelectorAll('.paper-field-ask')).toHaveLength(0);
    expect(box.querySelectorAll('.paper-field-hint')).toHaveLength(1);
  });
});

describe('紙を動かす', () => {
  it('氏名・講評の欄に入ると、写す所を見せる合図を出す', async () => {
    const asked: string[] = [];
    const listen = (e: Event) => { asked.push((e as CustomEvent<string>).detail); };
    window.addEventListener(SHOW_FIELD, listen);
    await show(OverallCard, {});
    act(() => box.querySelector<HTMLInputElement>('#student-name')!.focus());
    act(() => box.querySelector<HTMLTextAreaElement>('#overall-text')!.focus());
    window.removeEventListener(SHOW_FIELD, listen);
    expect(asked).toEqual(['name', 'overall']);
  });
  it('倍率を変えた後の位置は、見えている間は動かさず、はみ出す時だけ寄せる', () => {
    expect(keepInside(200, 100, 700, 40)).toBe(200);
    expect(keepInside(650, 100, 700, 40)).toBe(560);
    expect(keepInside(-30, 100, 700, 40)).toBe(40);
    expect(keepInside(200, 900, 700, 40)).toBe(40);
  });
});

describe('設問を開いた時に見せる所', () => {
  const at = (role: string, q: string | null, y0: number, y1: number, page = 1) => ({ role, question_id: q, page, deleted: false, box: [0.1, y0, 0.8, y1] }) as unknown as Field;
  it('欄の下の、次の欄の手前まで。次の欄が遠ければ、数行分だけ', () => {
    const fields = [at('number', '1', 0.1, 0.12), at('answer', '1', 0.1, 0.2), at('answer', '1', 0.22, 0.3), at('number', '2', 0.34, 0.36), at('answer', '2', 0.35, 0.4)];
    expect(writingRoom(fields, '1')).toEqual({ page: 1, x: 0.1, y: 0.1, y1: 0.34 });
    expect(writingRoom(fields, '2')!.y1).toBeCloseTo(0.52);
    expect(writingRoom([at('answer', '3', 0.9, 0.97)], '3')!.y1).toBe(1);
    expect(writingRoom(fields, '9')).toBeNull();
  });
});

describe('まだ採点していない減点の設問の紙', () => {
  const text = (t: object) => ({ x: 1, y: 1, w: 9, size: 14, font: 'zen', color: '#f00', stroke: null, ...t });
  const ink = { pages: [{ width: 595, height: 842, paths: [{ d: 'M 0 0', stroke: '#f00', width: 1, fill: null, verdict: '1' }, { d: 'M 1 1', stroke: '#f00', width: 1, fill: null, praise: true }],
    texts: [text({ text: '5', subtotal: '1' }), text({ text: 'Excellent!', verdict: '1' }), text({ text: '5', total: true }), text({ text: 'Perfect!', praise: true })] }],
    snapshot: { issues: {}, comments: {}, overall: { reply: '', strengths: '', mistakes: '', improvement: '', next: '' }, nudges: [] } };
  const score = { total: 5, max_points: 5, ungraded_item_ids: [], questions: ['1', '1-(2)'].map((question_id) => ({ question_id, subtotal: 5, max_points: 5, items: [] })) };
  const seen = async (ids: string[]) => {
    await show(PageView, { width: 595 }, {}, { inks: { 'p1/a1': { id: 'b', ink } }, builds: { 'p1/a1': { current: null, up_to_date: true, last_success: { id: 'b', issue_marks: {}, checks: [] } } }, correctDrafts: Object.fromEntries(ids.map((id) => [`p1/a1/${id}`, true])) });
    act(() => useStudio.setState((s) => ({ envelopes: { 'p1/a1': { ...s.envelopes['p1/a1'], score } } }) as never));
    return [[...box.querySelectorAll('.paper-ink text')].map((t) => t.textContent), box.querySelectorAll('.paper-ink path').length];
  };
  it('点・○・ほめ言葉・合計を、「正しい」とするまで出さない', async () => {
    expect(await seen([])).toEqual([[], 0]);
    expect(await seen(['1'])).toEqual([['5', 'Excellent!', '5', 'Perfect!'], 2]);
  });
});

describe('下線の両端の丸', () => {
  const lined = { ...FIELDS[1], rows: [{ top: [0.2, 0], bottom: [0.25, 0], text: null }] };
  const under = (x1: number) => ({ ...issue, target: { ...issue.target, type: 'spans', mark: 'underline', spans: [{ line: 0, x0: 0.2, x1, underline_offset: null, chars: null, manual: true }] } });
  const reach = async (x1: number) => {
    await show(PageView, { width: 595 }, { fields: [lined], issues: [under(x1)] }, { selectedIssueId: 'i1' });
    return [...box.querySelectorAll('.paper-handle rect')].map((r) => [Number(r.getAttribute('x')), Number(r.getAttribute('x')) + Number(r.getAttribute('width'))]);
  };
  it('線の外側は、見える丸まで。すぐ隣の語からなぞり始めても、つかまない', async () => {
    const [start, end] = await reach(0.4);
    expect(0.2 * 595 - start[0]).toBeLessThan(4);
    expect(end[1] - 0.4 * 595).toBeLessThan(4);
    expect(end[1] - end[0]).toBeGreaterThan(15);
  });
  it('字の上には広げない。同じ書き始めから2件目をなぞっても、1件目の端をつかまない', async () => {
    await reach(0.4);
    for (const g of box.querySelectorAll('.paper-handle')) {
      const dot = g.querySelector('circle')!;
      expect(Number(dot.getAttribute('cy')) - Number(g.querySelector('rect')!.getAttribute('y'))).toBeLessThan(4);
    }
  });
  it('1字の線でも、両方の丸をつかめる', async () => {
    const [start, end] = await reach(0.215);
    expect(end[0]).toBeGreaterThanOrEqual((start[0] + start[1]) / 2);
  });
});
