/** 指摘のカードの、点のボタンの並びと、文の欄の Enter。サーバーは偽物で、文は作り話 */
import { act, createElement, useState } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../src/api/client', async (original) => {
  const real = await original<typeof import('../src/api/client')>();
  const api = new Proxy({} as Record<string, unknown>, { get: (t, k: string) => (t[k] ??= vi.fn(async () => ({}))) });
  return { ...real, api };
});
vi.mock('../src/api/events', () => ({ probeServer: vi.fn(async () => true), whenServerUp: vi.fn(async () => undefined) }));

import { FindingText } from '../src/components/inspector/FindingText';
import { ScoreButtons, chooseRow, openFinding, pickByKey, usePointKeys } from '../src/components/inspector/ScoreButtons';
import { useStudio } from '../src/store/studioStore';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
let root: Root;
let box: HTMLElement;
beforeEach(() => { box = document.body.appendChild(document.createElement('div')); root = createRoot(box); });
afterEach(() => { act(() => root.unmount()); box.remove(); });

describe('点のボタンの並び', () => {
  const faces = (method: string, max: number) => {
    const question = { id: '1', title: '', max_points: max, method, deduction_cap: null, sections: [], items: method === '減点' ? [] : [{ id: 'i', label: '項目', points: max, section_id: null }] };
    const answer = { id: 'a1', assignment_id: 'as1', revision: 1, fields: [], issues: [], judgements: [], correct: [], comments: [] };
    act(() => useStudio.setState({
      project: { id: 'p1', answers: [answer], assignments: [{ id: 'as1', questions: [question] }] }, answerId: 'a1',
      envelopes: { 'p1/a1': { answer, score: null, checks: [], can_undo: false, can_redo: false } },
    } as never));
    act(() => root.render(createElement(ScoreButtons, { issueId: 'x', question, kind: '通常', deduction: null, itemId: null, sectionId: null, fieldId: 'f' } as never)));
    return [...box.querySelectorAll('.t3-point, input')].map((e) => (e as HTMLInputElement).placeholder || e.textContent).join(' ');
  };
  it('「減点なし」はいつも先頭。小さい点の並びは、配点で変わらない', () => {
    expect(faces('減点', 3)).toBe('減点なし −1 −2 −3');
    expect(faces('減点', 12)).toBe('減点なし −1 −2 −3 −4 −5 −6 −7 −8 −9 −10 ほか');
  });
  it('取れた点も、0 から小さい順。○× は 0 と満点', () => {
    expect(faces('加点', 3)).toBe('0 1 2 3');
    expect(faces('加点', 12)).toBe('0 1 2 3 4 5 6 7 8 9 10 12 ほか');
    expect(faces('一致', 4)).toBe('0 4');
  });
});

describe('文の欄の Enter', () => {
  const text = (why: string) => ({ error_kind: '', corrected: '', on_answer: why, on_answer_auto: false, rule: '', why: '' });
  const show = (why: string) => {
    act(() => root.render(createElement(FindingText, { key: why, kind: '通常', text: text(why), onWrite: () => undefined })));
    return box.querySelector('textarea')!;
  };
  /** 改行が入る Enter か */
  const enter = (el: HTMLElement, over: object = {}) => {
    let kept = false;
    act(() => { kept = el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true, ...over })); });
    return kept;
  };
  it('まだ何も打っていない欄では、行を足さない。変換を決める Enter は止めない', () => {
    const el = show('');
    expect([enter(el), enter(el), enter(el, { isComposing: true }), enter(el, { keyCode: 229 })]).toEqual([false, false, true, true]);
  });
  it('字があれば、どう入れた字でも、最初の Enter から行を足す', () => {
    expect(enter(show('語の形です。'))).toBe(true);
    // 変換・貼り付け・音声入力など、キーの合図なしで字が入った直後
    const Kept = () => {
      const [now, set] = useState(text(''));
      return createElement(FindingText, { kind: '通常', text: now, onWrite: (p) => set({ ...now, ...p } as never) });
    };
    act(() => root.render(createElement(Kept)));
    const el = box.querySelector('textarea')!;
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(el, '時制の誤りです。');
      el.dispatchEvent(new Event('input', { bubbles: true }));
    });
    expect(enter(el)).toBe(true);
  });
});

describe('項目が2つ以上の加点で、数字キーの点が付く所', () => {
  const points = { a: 1, b: 3, c: 2 };
  const open = (ids: (keyof typeof points)[], judged: Record<string, number>, issues: object[] = [], pending: object = {}) => {
    const items = ids.map((id) => ({ id, label: `項目${id}`, points: points[id], section_id: null }));
    const question = { id: '1', title: '', max_points: 6, method: '加点', deduction_cap: null, sections: [], items };
    const judgements = Object.entries(judged).map(([item_id, n]) => {
      const max = points[item_id as keyof typeof points];
      return { item_id, result: n === max ? '得た' : n ? '裁量' : '得ていない', points: n && n < max ? n : null };
    });
    const answer = { id: 'a1', assignment_id: 'as1', revision: 1, fields: [], issues, judgements, correct: [], comments: [] };
    usePointKeys.setState({ chosen: null, notice: null });
    useStudio.setState({
      project: { id: 'p1', answers: [answer], assignments: [{ id: 'as1', questions: [question] }] }, answerId: 'a1', selectedIssueId: null, keyGuard: null, judgementDrafts: {}, unsavedDrafts: {},
      pending: { id: 'n', page: 1, question_id: '1', item_id: null, section_id: null, kind: '通常', deduction: null, altIndex: -1, existingIds: [], saving: false, snap: {},
        target: { field_id: 'f', type: 'field', mark: 'bracket', spans: [], text: '', text_source: null }, text: { error_kind: '', corrected: '', on_answer: '', on_answer_auto: true, rule: '', why: '' }, ...pending },
      envelopes: { 'p1/a1': { answer, score: null, checks: [], can_undo: false, can_redo: false } },
    } as never);
  };
  const now = () => [openFinding()!.row!.id, useStudio.getState().pending!.item_id, useStudio.getState().pending!.deduction];
  const asked = () => usePointKeys.getState().notice?.text ?? '';
  const issue = (id: string, item_id: string, deduction: number) => ({ id, question_id: '1', item_id, deduction, kind: '通常', target: { field_id: 'f' } });

  it('先に点だけ付けた項目を飛ばして、まだの項目に付く', () => {
    open(['a', 'b'], { a: 1 });
    pickByKey(0);
    expect(now()).toEqual(['b', 'b', 3]);
    open(['a', 'b', 'c'], { a: 1 }, [issue('x', 'b', 1)]);
    pickByKey(0);
    expect(now()).toEqual(['c', 'c', 2]);
  });
  it('保存を待っている判定と指摘も、付いた物として数える', () => {
    open(['a', 'b', 'c'], {});
    useStudio.setState({ judgementDrafts: { 'p1/a1/a': { result: '得た', points: null } }, unsavedDrafts: { 'p1/a1': [{ id: 'y', item_id: 'b', deduction: 2 }] } } as never);
    pickByKey(0);
    expect(now()).toEqual(['c', 'c', 2]);
  });
  it('全部に付いていれば書き換えず、行を選ぶように伝える。選べば付く', () => {
    open(['a', 'b'], { a: 1, b: 3 });
    pickByKey(0);
    expect([useStudio.getState().pending!.deduction, asked()]).toEqual([null, '「項目a」はもう点が付いています。付ける行の点を押します']);
    chooseRow('b');
    pickByKey(0);
    expect(now()).toEqual(['b', 'b', 3]);
  });
  it('この指摘で付けた点は、続けて変えられる。項目が1つの設問も、いままでどおり', () => {
    open(['a', 'b'], { a: 1 });
    pickByKey(0);
    useStudio.setState((s) => ({ pending: { ...s.pending!, chosen: true } }));
    pickByKey(2);
    expect(now()).toEqual(['b', 'b', 1]);
    open(['b'], { b: 3 });
    pickByKey(1);
    expect(now()).toEqual(['b', 'b', 2]);
  });
});
