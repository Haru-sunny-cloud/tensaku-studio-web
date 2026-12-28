/** 画面全体のキー。書き終えた指摘の点を、数字1打で変えないこと。サーバーは偽物で、文は作り話 */
import { act, createElement } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

vi.mock('../src/api/client', async (original) => {
  const real = await original<typeof import('../src/api/client')>();
  const api = new Proxy({} as Record<string, unknown>, { get: (t, k: string) => (t[k] ??= vi.fn(async () => ({}))) });
  return { ...real, api };
});
vi.mock('../src/api/events', () => ({ probeServer: vi.fn(async () => true), whenServerUp: vi.fn(async () => undefined) }));

import { useShortcuts } from '../src/lib/shortcuts';
import { useStudio } from '../src/store/studioStore';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
let root: Root;
let box: HTMLElement;
const Keys = () => { useShortcuts(); return createElement('div', null, createElement('div', { 'data-finding-form': '' }), createElement('textarea', { id: 'comment-1', 'data-focus': 'comment-body-1' })); };
const type = (key: string, code: string) => act(() => { document.body.dispatchEvent(new KeyboardEvent('keydown', { key, code, bubbles: true, cancelable: true })); });

function show(why: string, over: object = {}) {
  const issue = { id: 'i1', question_id: '1', item_id: null, section_id: null, kind: '通常', deduction: 2, target: { field_id: 'a' }, text: { on_answer: why, rule: '', why: '' } };
  const answer = { id: 'a1', assignment_id: 'as1', revision: 1, fields: [], issues: [issue], judgements: [], correct: [], comments: [], student: { name: '' } };
  useStudio.setState({
    project: { id: 'p1', answers: [answer], assignments: [{ id: 'as1', questions: [{ id: '1', max_points: 5, method: '減点', items: [], sections: [] }] }] },
    answerId: 'a1', mode: 'annotate', pending: null, selectedIssueId: 'i1', keyGuard: null, issueDrafts: {}, unsavedDrafts: {}, cardQuestionId: null, notesOpen: false,
    envelopes: { 'p1/a1': { answer, score: null, checks: [], can_undo: false, can_redo: false } }, ...over,
  } as never);
}
beforeEach(() => {
  box = document.body.appendChild(document.createElement('div'));
  root = createRoot(box);
  act(() => root.render(createElement(Keys)));
  Element.prototype.getClientRects = function () { return [{}] as never; };
});
afterEach(() => { act(() => root.unmount()); box.remove(); });

it('点も文も入れた指摘の点は、数字1打では変えず、点を押すように伝える', () => {
  show('語の形です。');
  type('3', 'Digit3');
  expect(useStudio.getState().keyGuard).toMatchObject({ id: 'i1', bumped: 1 });
  expect(useStudio.getState().envelopes['p1/a1'].answer.issues[0].deduction).toBe(2);
});
it('文がまだの指摘は、続けて押した数字で点を直せる', () => {
  show('');
  type('3', 'Digit3');
  expect(useStudio.getState().keyGuard).toBeNull();
});
it('指摘を閉じた後の Enter で、その設問の短評へ進む', async () => {
  show('語の形です。');
  act(() => useStudio.getState().leaveFinding());
  type('Enter', 'Enter');
  await vi.waitFor(() => expect(document.activeElement?.id).toBe('comment-1'));
});

it('N や O のすぐ後の操作は、押した順に働く。古い設問や次の答案に効かない', async () => {
  const { connectShortcuts } = await import('../src/lib/typeAhead');
  const order: string[] = [];
  const stop = useStudio.subscribe((s, p) => { if (s.answerId !== p.answerId) order.push('答案'); });
  for (const [key, code, over] of [['ArrowDown', 'ArrowDown', { altKey: true }], ['z', 'KeyZ', { metaKey: true }], ['Enter', 'Enter', {}]] as const) {
    show('語の形です。', { selectedIssueId: null, cardQuestionId: '1', stepAnswer: () => order.push('次の答案'), undo: () => order.push('元に戻す'), openQuestion: (id: string) => order.push(`短評 ${id}`) });
    connectShortcuts((k) => { order.push(k.key); if (k.key === 'n') useStudio.setState({ cardQuestionId: '2' }); });
    type('n', 'KeyN');
    act(() => { document.body.dispatchEvent(new KeyboardEvent('keydown', { key, code, bubbles: true, cancelable: true, ...over })); });
  }
  stop();
  expect(order).toEqual(['n', '次の答案', 'n', '元に戻す', 'n', '短評 2']);
});
