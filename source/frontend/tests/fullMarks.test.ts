/** 満点の設問の短評を、1回でまとめて入れる。サーバーは偽物で、文は作り話 */
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../src/api/client', async (original) => {
  const real = await original<typeof import('../src/api/client')>();
  const api = new Proxy({} as Record<string, unknown>, { get: (t, k: string) => (t[k] ??= vi.fn()) });
  return { ...real, api };
});
vi.mock('../src/api/events', () => ({ probeServer: vi.fn(async () => true), whenServerUp: vi.fn(async () => undefined) }));

import { api } from '../src/api/client';
import { canFix } from '../src/lib/buildError';
import { focusName } from '../src/lib/focusCheck';
import { FULL_MARK, fullMarkQuestions } from '../src/lib/fullMarks';
import { useStudio } from '../src/store/studioStore';
import type { Check, CommentInput } from '../src/types/contract';

const KEY = 'p1/a1';
const server = api as unknown as Record<string, ReturnType<typeof vi.fn>>;
const studio = () => useStudio.getState();
const IDS = ['1', '2', '3', '4'];
const questions = IDS.map((id) => ({ id, title: `問${id}`, max_points: 5, method: '加点', items: [{ id: `${id}-1`, label: '正答', points: 5 }], sections: [] })) as never[];
const score = (subtotals: number[], ungraded: string[] = []) => ({
  ungraded_item_ids: ungraded, questions: IDS.map((id, i) => ({ question_id: id, max_points: 5, subtotal: subtotals[i] })),
}) as never;

describe('入れる設問の選び方', () => {
  it('満点で、短評が空の設問だけ', () => {
    expect(fullMarkQuestions(questions, score([5, 4, 5, 5]), (id) => (id === '3' ? '書いた短評' : ' '))).toEqual(['1', '4']);
    expect(fullMarkQuestions(questions, null, () => '')).toEqual([]);
  });
  it('未採点の項目・書きかけの指摘がある設問には入れない', () => {
    expect(fullMarkQuestions(questions, score([5, 5, 5, 5], ['1-1']), () => '', new Set(['2']))).toEqual(['3', '4']);
  });
});

describe('まとめて入れる', () => {
  beforeEach(() => {
    sessionStorage.clear();
    for (const f of Object.values(server)) f.mockReset();
    const comments = IDS.map((id) => ({ question_id: id, title: `題${id}`, body: id === '3' ? '書いた短評' : '' }));
    const answer = { id: 'a1', assignment_id: 'as1', revision: 1, fields: [], issues: [], comments };
    useStudio.setState({
      project: { id: 'p1', answers: [answer], assignments: [{ id: 'as1', questions }] }, answerId: 'a1', commentDrafts: {}, toasts: [],
      envelopes: { [KEY]: { answer, score: null, checks: [], can_undo: false, can_redo: false } },
    } as never);
    server.putComments.mockImplementation(async (_p: string, _a: string, revision: number, body: { comments: CommentInput[] }) => {
      const now = studio().envelopes[KEY];
      const next = now.answer.comments.map((c) => ({ ...c, ...body.comments.find((x) => x.question_id === c.question_id) }));
      return { ...now, answer: { ...now.answer, revision: revision + 1, comments: next } };
    });
  });
  const bodies = () => studio().envelopes[KEY].answer.comments.map((c) => c.body);
  const saved = (n: number) => vi.waitFor(() => { expect(server.putComments).toHaveBeenCalledTimes(n); expect(studio().commentDrafts).toEqual({}); });

  it('1回の保存で入れ、題は変えない。「元に戻す」は入れた設問だけを空に戻す', async () => {
    studio().fillComments(['1', '4'], FULL_MARK);
    await saved(1);
    expect(server.putComments.mock.calls[0][3]).toEqual({ comments: [
      { question_id: '1', title: '題1', body: FULL_MARK }, { question_id: '4', title: '題4', body: FULL_MARK }] });
    expect(bodies()).toEqual([FULL_MARK, '', '書いた短評', FULL_MARK]);
    const toast = studio().toasts.at(-1)!;
    expect([toast.message, toast.action?.label]).toEqual(['2問に入れました。', '元に戻す']);
    toast.action!.run();
    await saved(2);
    expect(bodies()).toEqual(['', '', '書いた短評', '']);
  });

  it('入れた後に書き直した短評は、「元に戻す」で消さない', async () => {
    studio().fillComments(['1', '4'], FULL_MARK);
    await saved(1);
    studio().setComment('4', { body: '書き直した短評' });
    studio().toasts.at(-1)!.action!.run();
    await studio().flushDrafts();
    expect(bodies()).toEqual(['', '', '書いた短評', '書き直した短評']);
  });

  it('枠がない止めは、「講評欄」とあっても枠を直す所へ移れる', () => {
    const check = { code: 'FIELD_REQUIRED', severity: 'stop', message: '講評欄の枠がありません。', fix: '', where: {} } as Check;
    expect(focusName(check)).toBeNull();
    expect(canFix(check)).toBe(true);
  });
});
