/** 答案全体への指摘（下線なし）の入り口と、「範囲を変える」の途中で替えること。サーバーは偽物 */
import { beforeEach, expect, it, vi } from 'vitest';

const { api } = vi.hoisted(() => ({ api: { patchIssue: vi.fn(async () => ({})) } }));
vi.mock('../src/api/client', async (original) => ({ ...(await original<typeof import('../src/api/client')>()), api }));
vi.mock('../src/api/events', () => ({ probeServer: vi.fn(async () => true), whenServerUp: vi.fn(async () => undefined) }));

import { useStudio } from '../src/store/studioStore';
import { openWhole, turnWhole } from '../src/store/wholeField';
import type { Answer, Field } from '../src/types/contract';

const field = (id: string, question_id: string, top: number) => ({ id, role: 'answer', question_id, box: [0.1, top, 0.7, top + 0.05], page: 1, deleted: false, content: '手書き' }) as unknown as Field;
const words = { field_id: 'f1', type: 'spans', mark: 'underline', spans: [{ line: 0, x0: 0.1, x1: 0.2 }], text: 'a', text_source: null };
const make = (issues: object[]) => ({ id: 'a1', assignment_id: 'as1', revision: 1, fields: [field('f2', '1', 0.3), field('f1', '1', 0.1), field('g', '2', 0.6)], issues, comments: [], judgements: [] }) as unknown as Answer;
function open(answer: Answer) {
  const questions = ['1', '2'].map((id) => ({ id, title: `問${id}`, max_points: 5, method: '減点', items: [], sections: [] }));
  useStudio.setState({
    project: { id: 'p1', answers: [answer], assignments: [{ id: 'as1', questions, max_points: 10 }] }, answerId: 'a1', pending: null, selectedIssueId: null, retargetId: null,
    unsavedDrafts: {}, issueDrafts: {}, envelopes: { 'p1/a1': { answer, score: null, checks: [], can_undo: false, can_redo: false } },
  } as never);
  return answer;
}
beforeEach(() => { api.patchIssue.mockClear(); });

it('右の欄のボタンは、いちばん上の解答欄へ、下線のない指摘を作る', () => {
  openWhole(open(make([])), 'p1/a1', '1');
  expect(useStudio.getState().pending?.target).toMatchObject({ field_id: 'f1', type: 'field', spans: [] });
});
it('もうあれば、増やさずにそれを開く', () => {
  openWhole(open(make([{ id: 'i1', question_id: '1', target: { ...words, field_id: 'f2', type: 'field', spans: [] }, text: {} }])), 'p1/a1', '1');
  expect(useStudio.getState()).toMatchObject({ selectedIssueId: 'i1', pending: null });
});
it('範囲を変える途中で替えると、文はそのままで、下線だけがなくなる', async () => {
  const answer = open(make([{ id: 'i1', question_id: '1', target: words, text: {} }]));
  useStudio.setState({ selectedIssueId: 'i1', retargetId: 'i1' });
  turnWhole(answer.fields[1]);
  expect(useStudio.getState().retargetId).toBeNull();
  await vi.waitFor(() => expect(api.patchIssue).toHaveBeenCalled());
  expect((api.patchIssue.mock.calls[0] as unknown[])[4]).toEqual({ target: { field_id: 'f1', type: 'field', mark: 'bracket', spans: [], text: '', text_source: null } });
});
it('保存する前の指摘を別の設問の欄へ移したら、前の点は使わない', () => {
  const answer = open(make([]));
  useStudio.getState().startWholeField('f1');
  useStudio.setState((s) => ({ pending: { ...s.pending!, target: words as never, deduction: 3 } }));
  turnWhole(answer.fields[2]);
  expect(useStudio.getState().pending).toMatchObject({ question_id: '2', deduction: null, target: { field_id: 'g', type: 'field' } });
});
