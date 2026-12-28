/** 採点を始めた後に設問の番号を変えた時、画面の中だけにある物（引いただけの線・書きかけ・開いている設問・覚えた区分）が付いていく。架空の答案だけを使う */
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../src/api/client', async (original) => {
  const real = await original<typeof import('../src/api/client')>();
  const api = new Proxy({} as Record<string, unknown>, { get: (t, k: string) => (t[k] ??= vi.fn()) });
  return { ...real, api };
});
vi.mock('../src/api/events', () => ({ probeServer: vi.fn(async () => true), whenServerUp: vi.fn(async () => undefined) }));

import { api, ApiRequestError } from '../src/api/client';
import { draftFrom, toAssignmentInput } from '../src/lib/assignmentDraft';
import { initialSection, rememberSection } from '../src/lib/sectionMemory';
import { renumberInk, newNumbers } from '../src/lib/newNumbers';
import { useStudio } from '../src/store/studioStore';
import type { Answer, Assignment, AssignmentInput, Field } from '../src/types/contract';
import type { Ink } from '../src/lib/ink';

const server = api as unknown as Record<string, ReturnType<typeof vi.fn>>;
const KEY = 'p1/a1';
const SECTIONS = [{ id: '区分1', name: '構造', max_points: 2, legacy: {} }, { id: '区分2', name: '訳', max_points: 3, legacy: {} }];
const question = (id: string, more = {}) => ({ id, title: `問${id}`, max_points: 5, method: '減点', question_type: '和訳', prompt: '', model_answer: '', deduction_cap: null, sections: [], items: [], legacy: {}, ...more });
const assignment = {
  id: 'as1', course: '作り話', round: 1, max_points: 15, answer_key_pdf: null,
  questions: [question('1', { sections: SECTIONS }), question('2'), question('3', { method: '加点', items: [{ id: '3-1', label: '正答', points: 5, section_id: null, legacy: {} }] })],
} as unknown as Assignment;
const fields = ['1', '2', '3'].map((id, i) => ({
  id: `f${id}`, question_id: id, role: 'answer', page: 1, box: [0.1, 0.1 + i / 5, 0.9, 0.2 + i / 5], origin: 'auto', confirmed: true, deleted: false,
  content: '文', script: 'ja', rows: [], rows_origin: null, auto: null, edit: null, legacy: {},
})) as unknown as Field[];
const answer = {
  id: 'a1', assignment_id: 'as1', revision: 1, page_count: 1, layout_status: 'confirmed', status: 'editing', fields, issues: [], comments: [],
  judgements: [], correct: [], nudges: [], overall: null, student: { name: '' }, student_message: '', source_name: '答案01.pdf',
} as unknown as Answer;

/** 番号を変えて送る物。names にない設問はそのまま、null は消す */
function rename(names: Record<string, string | null>, change: (b: AssignmentInput) => void = () => undefined): AssignmentInput {
  const draft = draftFrom(assignment);
  const body = toAssignmentInput({
    ...draft, questions: draft.questions.filter((q) => names[q.id] !== null).map((q) => ({ ...q, id: names[q.id] ?? q.id })),
  });
  change(body);
  return body;
}
/** サーバーのつもり。枠の設問を、送られた番号へ移す */
const accept = () => server.updateAssignment.mockImplementation(async (_p, _a, _r, body: AssignmentInput) => {
  const to = newNumbers(assignment, body);
  const moved = { ...answer, revision: 2, fields: fields.map((f) => ({ ...f, question_id: to.question(f.question_id!) })) };
  server.getAnswer.mockResolvedValue({ answer: moved, score: null, checks: [], can_undo: false, can_redo: false });
  return { id: 'p1', revision: 2, assignments: [{ ...assignment, ...body, id: 'as1' }], answers: [moved] };
});
const studio = () => useStudio.getState();

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  for (const fn of Object.values(server)) fn.mockReset();
  accept();
  useStudio.setState({
    project: { id: 'p1', revision: 1, assignments: [assignment], answers: [answer] } as never, answerId: 'a1',
    envelopes: { [KEY]: { answer, score: null, checks: [], can_undo: false, can_redo: false } } as never,
    pending: null, selectedIssueId: null, unsavedDrafts: {}, commentDrafts: {}, judgementDrafts: {}, correctDrafts: {}, inks: {},
    activeQuestionId: '1', cardQuestionId: null, toasts: [], outside: null, isSnapping: false, mode: 'annotate',
  });
});

describe('設問の番号を変える', () => {
  it('番号を変えた設問だけ、前の番号も送る。項目の番号が設問の番号とぶつかったら、項目のほうを替えて前の番号を送る', () => {
    const body = rename({ 1: '2', 2: '1' });
    expect(body.questions.map((q) => [q.id, q.was])).toEqual([['2', '1'], ['1', '2'], ['3', undefined]]);
    expect(rename({ 1: '3-1' }).questions[2].items).toEqual([{ id: '3-2', was: '3-1', label: '正答', points: 5, section_id: null }]);
  });

  it('点を選ぶ前の線は残り、入れ替えた番号へ付いていく。開いている設問も同じ', async () => {
    studio().startWholeField('f1');
    expect(studio().pending).toMatchObject({ question_id: '1', deduction: null });
    expect(await studio().updateAssignment('as1', rename({ 1: '2', 2: '1' }))).toBeNull();
    expect(studio().pending).toMatchObject({ question_id: '2', target: { field_id: 'f1' } });
    expect(studio().activeQuestionId).toBe('2');
  });

  it('文だけの書きかけと、覚えた区分も付いていく', async () => {
    studio().startWholeField('f1');
    studio().setText({ why: '書きかけ' });
    studio().leaveFinding();
    rememberSection('p1', 'as1', '1', fields[0], '区分2');
    await studio().updateAssignment('as1', rename({ 1: '4' }));
    expect(studio().unsavedDrafts[KEY].map((d) => [d.question_id, d.text.why])).toEqual([['4', '書きかけ']]);
    const now = studio().project!.assignments[0].questions[0];
    expect(initialSection('p1', answer, now, fields[0])).toBe('区分2');
    expect(initialSection('p1', answer, { ...now, id: '1' }, fields[0])).toBeNull();
  });

  it('引いただけの線の項目がなくなったら、項目を選び直してもらう', async () => {
    studio().startWholeField('f3');
    expect(studio().pending?.item_id).toBe('3-1');
    await studio().updateAssignment('as1', rename({}, (b) => {
      b.questions[2].items = [{ id: '3-2', label: '時制', points: 2, section_id: null }, { id: '3-3', label: '語', points: 3, section_id: null }];
    }));
    expect(studio().pending).toMatchObject({ question_id: '3', item_id: null, deduction: null });
  });

  it('書きかけの付いた設問は消せない。サーバーが断った理由も、そのまま返す', async () => {
    studio().startWholeField('f2');
    studio().setText({ why: '書きかけ' });
    expect(await studio().updateAssignment('as1', rename({ 2: null }))).toContain('問2は消せません');
    expect(server.updateAssignment).not.toHaveBeenCalled();
    server.getProject.mockResolvedValue(studio().project);
    server.updateAssignment.mockRejectedValue(new ApiRequestError(409, { code: 'ITEM_IN_USE', message: '問1は消せません。', fix: '直し方。', where: null, current_revision: null }));
    expect(await studio().updateAssignment('as1', rename({ 1: null }))).toBe('問1は消せません。 直し方。');
    expect(studio().pending?.text.why).toBe('書きかけ');
  });

  it('紙に出ている赤入れの名札も入れ替わる', () => {
    const ink = {
      pages: [{ width: 1, height: 1, texts: [{ subtotal: '1' }, { question: '2', block: 'text:2' }, { total: true }], paths: [{ verdict: '1' }] }],
      snapshot: { issues: { i: { question_id: '1', item_id: null } }, comments: { 1: 'あ', 2: 'い' }, nudges: [{ kind: 'mark', id: '1' }, { kind: 'text', id: '1' }] },
    } as unknown as Ink;
    const now = renumberInk(ink, newNumbers(assignment, rename({ 1: '2', 2: '1' })));
    expect(now.pages[0].texts).toMatchObject([{ subtotal: '2' }, { question: '1', block: 'text:1' }, { total: true }]);
    expect(now.pages[0].paths[0].verdict).toBe('2');
    expect(now.snapshot).toMatchObject({ issues: { i: { question_id: '2' } }, comments: { 1: 'い', 2: 'あ' }, nudges: [{ id: '1' }, { id: '2' }] });
  });
});
