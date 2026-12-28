/**
 * 元に戻す・やり直すの順番。サーバーの履歴に入る物（○・指摘）と、ブラウザの中だけの書きかけを、した順にたどる。
 * サーバーは、履歴つきの小さな偽物。架空の答案だけを使う。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../src/api/client', async (original) => {
  const real = await original<typeof import('../src/api/client')>();
  const api = new Proxy({} as Record<string, unknown>, { get: (t, k: string) => (t[k] ??= vi.fn()) });
  return { ...real, api };
});
vi.mock('../src/api/events', () => ({ probeServer: vi.fn(async () => true), whenServerUp: vi.fn(async () => undefined) }));

import { api } from '../src/api/client';
import { useStudio } from '../src/store/studioStore';
import { changedPlace } from '../src/lib/changedPlace';
import type { Answer, Question } from '../src/types/contract';

const server = api as unknown as Record<string, ReturnType<typeof vi.fn>>;
const KEY = 'p1/a1';
const IDS = ['1', '2', '3'];
const questions = IDS.map((id) => ({ id, title: '', max_points: 5, method: '減点', question_type: '和訳', prompt: '', model_answer: '', deduction_cap: null, sections: [], items: [] }));
const fields = IDS.map((id, i) => ({
  id: `f${id}`, question_id: id, role: 'answer', page: 1, box: [0.1, 0.1 + i / 5, 0.9, 0.2 + i / 5], origin: 'auto', confirmed: true, deleted: false,
  content: '文', script: 'ja', rows: [], rows_origin: null, auto: null, edit: null, legacy: {},
}));
type Doc = Record<string, unknown> & { revision: number; correct: string[]; issues: { id: string; question_id: string }[] };

let answer: Doc;
let undos: Doc[];
let redos: Doc[];
const envelope = () => ({
  answer, score: null, checks: [], can_undo: undos.length > 0, can_redo: redos.length > 0,
  undo_revision: undos.at(-1)?.revision ?? null, redo_revision: redos.at(-1)?.revision ?? null,
});
const edit = (change: Partial<Doc>) => {
  undos.push(answer);
  redos = [];
  answer = { ...answer, ...change, revision: answer.revision + 1 };
  return envelope();
};
const step = (from: Doc[], to: Doc[]) => {
  const back = from.pop()!;
  to.push(answer);
  answer = { ...back, revision: answer.revision + 1 };
  // 積むのは戻した時の版、次に比べるのは戻した先を保存した版
  return envelope();
};

const studio = () => useStudio.getState();
const settle = () => new Promise((r) => setTimeout(r, 60));
const undo = async () => { studio().undo(); await settle(); };
const redo = async () => { studio().redo(); await settle(); };
const correct = () => studio().envelopes[KEY].answer.correct;
const drafts = () => (studio().unsavedDrafts[KEY] ?? []).map((d) => d.text.why);

/** 点を選ばずに、文だけ書いて離れる */
async function write(fieldId: string, why: string) {
  studio().startWholeField(fieldId);
  studio().setText({ why });
  studio().leaveFinding();
  await settle();
}

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  for (const fn of Object.values(server)) fn.mockReset();
  answer = {
    id: 'a1', assignment_id: 'as1', revision: 1, page_count: 1, layout_status: 'confirmed', status: 'editing', fields, issues: [], comments: [],
    judgements: [], correct: [], nudges: [], overall: null, student: { name: '' }, student_message: '', source_name: '答案01.pdf',
  } as unknown as Doc;
  undos = [];
  redos = [];
  server.putCorrect.mockImplementation(async (_p, _a, _r, body: { question_ids: string[]; on: boolean }) =>
    edit({ correct: body.on ? [...answer.correct, ...body.question_ids] : answer.correct.filter((id) => !body.question_ids.includes(id)) }));
  server.deleteIssue.mockImplementation(async (_p, _a, _r, id: string) => edit({ issues: answer.issues.filter((i) => i.id !== id) }));
  server.undo.mockImplementation(async () => step(undos, redos));
  server.redo.mockImplementation(async () => step(redos, undos));
  useStudio.setState({
    project: { id: 'p1', name: '作り話', answers: [answer], assignments: [{ id: 'as1', course: '作り話', round: 1, questions }] },
    answerId: 'a1', pending: null, selectedIssueId: null, unsavedDrafts: {}, issueDrafts: {}, correctDrafts: {}, outside: null, isSnapping: false, toasts: [],
    activeQuestionId: null, envelopes: { [KEY]: envelope() },
  } as never);
});

describe('元に戻す順番', () => {
  it('後から付けた ○ を先に戻し、前に書いた文は消さない。変わった設問へ動く', async () => {
    await write('f1', '点をまだ決めていない文です。');
    studio().markCorrect('3', true);
    await settle();
    expect([correct(), drafts().length]).toEqual([['3'], 1]);
    studio().setActiveQuestion('2');
    await undo();
    expect([correct(), drafts().length, studio().activeQuestionId]).toEqual([[], 1, '3']);
    await undo();
    expect([drafts().length, studio().activeQuestionId]).toEqual([0, '1']);
    await redo();
    expect([drafts(), correct()]).toEqual([['点をまだ決めていない文です。'], []]);
    await redo();
    expect([drafts().length, correct()]).toEqual([1, ['3']]);
  });
  it('○ の後に書いた文は、○ より先に戻る', async () => {
    studio().markCorrect('3', true);
    await settle();
    await write('f1', '後から書いた文です。');
    await undo();
    expect([drafts().length, correct()]).toEqual([0, ['3']]);
    await undo();
    expect(correct()).toEqual([]);
  });
  it('講評の欄を開いたままでも、戻った設問が右の欄に出る', async () => {
    studio().markCorrect('3', true);
    await settle();
    studio().openNotes(true);
    await undo();
    expect([studio().notesOpen, studio().cardQuestionId]).toEqual([false, '3']);
  });
  it('続けて押しても、1つずつ戻る', async () => {
    for (const id of IDS) studio().markCorrect(id, true);
    await settle();
    studio().undo();
    studio().undo();
    await settle();
    expect(correct()).toEqual(['1']);
  });
  it('なぞっただけの時の ⌘Z は、それをやめるだけ', async () => {
    studio().markCorrect('3', true);
    await settle();
    studio().startWholeField('f1');
    await undo();
    expect([studio().pending, correct()]).toEqual([null, ['3']]);
    expect(server.undo).not.toHaveBeenCalled();
  });
  it('「指摘を消しました」の「元に戻す」は、次の変更をしたら消える', async () => {
    answer = { ...answer, issues: [{ id: 'i1', question_id: '1' }] };
    useStudio.setState({ envelopes: { [KEY]: envelope() } } as never);
    studio().deleteIssue('i1');
    await settle();
    expect(studio().toasts.map((t) => t.action?.label)).toEqual(['元に戻す']);
    studio().markCorrect('3', true);
    await settle();
    expect(studio().toasts).toEqual([]);
  });
});

it('変わった設問を、設問の順に言う。講評だけなら設問はない', () => {
  const base = { issues: [], judgements: [], comments: [], correct: [], nudges: [], fields: [], overall: {}, student: {}, student_message: '' } as unknown as Answer;
  const qs = questions as unknown as Question[];
  expect(changedPlace(base, { ...base, correct: ['3', '2'] }, qs)).toEqual({ questions: ['2', '3'], notes: false });
  expect(changedPlace(base, { ...base, student_message: '一言' }, qs)).toEqual({ questions: [], notes: true });
});
