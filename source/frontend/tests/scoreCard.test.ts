/** 右の「点と設問」。まだ採点していない設問の見分けと、押した設問が必ず開くこと。サーバーは偽物で、文は作り話 */
import { act, createElement } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../src/api/client', async (original) => {
  const real = await original<typeof import('../src/api/client')>();
  const api = new Proxy({} as Record<string, unknown>, { get: (t, k: string) => (t[k] ??= vi.fn(async () => ({}))) });
  return { ...real, api };
});
vi.mock('../src/api/events', () => ({ probeServer: vi.fn(async () => true), whenServerUp: vi.fn(async () => undefined) }));

import { FloatingScoreCard } from '../src/components/FloatingScoreCard';
import { LeftSidebar } from '../src/components/LeftSidebar';
import { Menu } from '../src/ui';
import { QuestionNotes } from '../src/components/QuestionNotes';
import { judgeByKey } from '../src/components/canvas/ScoreControls';
import { unmarkedQuestions } from '../src/lib/unmarked';
import { dropOldCorrect, loadOldCorrect } from '../src/store/correct';
import { useStudio } from '../src/store/studioStore';
import type { Answer, Question } from '../src/types/contract';

const KEY = 'p1/a1';
const IDS = ['1', '2', '3'];
const questions = IDS.map((id) => ({ id, title: `問${id}`, max_points: 5, method: '減点', items: [], sections: [] })) as unknown as Question[];
const answerWith = (over: object = {}) => ({
  id: 'a1', assignment_id: 'as1', revision: 1, fields: [], issues: [], judgements: [], correct: [], exported: null, student: { name: '' },
  overall: { reply: '', strengths: '', mistakes: '', improvement: '', next: '' },
  comments: IDS.map((id) => ({ question_id: id, title: '', body: '' })), ...over,
}) as unknown as Answer;

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
let root: Root;
let box: HTMLElement;

function show(answer: Answer, props: object = {}) {
  const score = { total: 15, max_points: 15, ungraded_item_ids: [], questions: IDS.map((id) => ({ question_id: id, max_points: 5, subtotal: 5, items: [] })) };
  useStudio.setState({
    project: { id: 'p1', answers: [answer], assignments: [{ id: 'as1', questions, max_points: 15 }] }, answerId: 'a1', cardQuestionId: null, correctDrafts: {},
    commentDrafts: {}, unsavedDrafts: {}, envelopes: { [KEY]: { answer, score, checks: [], can_undo: false, can_redo: false } },
  } as never);
  act(() => root.render(createElement(FloatingScoreCard, props)));
}
const rows = () => [...box.querySelectorAll<HTMLButtonElement>('button.t3-card-row')].filter((b) => /^問/.test(b.textContent ?? ''));
const press = (el: HTMLElement) => act(() => el.click());
const fill = () => [...box.querySelectorAll('button')].find((b) => /短評を入れる/.test(b.textContent ?? ''))!;

beforeEach(() => {
  localStorage.clear();
  box = document.body.appendChild(document.createElement('div'));
  root = createRoot(box);
});
afterEach(() => { act(() => root.unmount()); box.remove(); });

describe('まだ採点していない減点の設問', () => {
  it('正しい・指摘・短評のどれかがある設問、白紙、判定のある設問は数えない。○× の設問は、判定で数えるので入れない', () => {
    const qs = [...questions, ...['4', '5', '6'].map((id) => ({ ...questions[0], id })), { ...questions[0], id: '7', method: '一致' }] as Question[];
    const answer = answerWith({ issues: [{ question_id: '1' }], comments: [{ question_id: '2', body: '短評' }],
      fields: [{ id: 'f5', role: 'answer', question_id: '5', content: '空欄' }] });
    expect([...unmarkedQuestions(qs, { ...answer, correct: ['4'] })]).toEqual(['3', '6']);
    // 書き出した後でも、○ を外せば「まだ」に戻る
    expect([...unmarkedQuestions(qs, { ...answer, exported: {} } as Answer)]).toEqual(['3', '4', '6']);
    // 運用で採点した物を取り込んだ答案は、判定がある
    const judged = [{ ...questions[0], id: '3', items: [{ id: '3-a' }] }] as unknown as Question[];
    expect(unmarkedQuestions(judged, { ...answer, judgements: [{ item_id: '3-a' }] } as unknown as Answer).size).toBe(0);
  });
  it('前の版がブラウザに覚えていた ○ を読む。移した分は消す', () => {
    localStorage.setItem('tensaku_studio_correct', JSON.stringify({ [KEY]: ['1'], 'p1/a2': ['2'], 'p1/a3': [] }));
    expect(loadOldCorrect()).toEqual({ [KEY]: ['1'], 'p1/a2': ['2'] });
    dropOldCorrect(KEY);
    expect(loadOldCorrect()).toEqual({ 'p1/a2': ['2'] });
    dropOldCorrect('p1/a2');
    expect(localStorage.getItem('tensaku_studio_correct')).toBeNull();
    localStorage.setItem('tensaku_studio_correct', '[壊れた');
    expect(loadOldCorrect()).toEqual({});
  });
  it('開いただけでは「まだ」のまま。「正しい」を押すと点に変わり、合計と「満点の」数に入る。もう一度押すと戻る', () => {
    show(answerWith());
    press(rows()[1]);
    expect(rows().map((r) => r.textContent)).toEqual(['問1まだ', '問2まだ', '問3まだ']);
    expect([fill().textContent, fill().disabled]).toEqual(['満点の0問に短評を入れる', true]);
    expect(box.querySelector('.t3-card-total')!.textContent).toBe('0 / 15・まだ 3問');
    const right = () => box.querySelector<HTMLButtonElement>('button[aria-label^="問2 正しい"]')!;
    press(right());
    expect(rows().map((r) => r.textContent)).toEqual(['問1まだ', '問25 / 5', '問3まだ']);
    expect([fill().textContent, fill().disabled]).toEqual(['満点の1問に短評を入れる', false]);
    expect(box.querySelector('.t3-card-total')!.textContent).toBe('5 / 15・まだ 2問');
    press(right());
    expect(rows()[1].textContent).toBe('問2まだ');
  });
  it('O のキーで1問ずつ付けて、次の「まだ」へ進む。指摘のある設問には付けない', () => {
    show(answerWith({ issues: [{ id: 'x', question_id: '2', target: {} }] }));
    act(() => { useStudio.setState({ activeQuestionId: '1' }); });
    act(() => { expect(judgeByKey(0)).toBe(false); judgeByKey('full'); });
    expect(useStudio.getState().activeQuestionId).toBe('3');
    act(() => { useStudio.setState({ activeQuestionId: '2' }); });
    expect(judgeByKey('full')).toBe(false);
    expect(useStudio.getState().correctDrafts).toEqual({ [`${KEY}/1`]: true });
  });
});

describe('指摘を閉じた時', () => {
  it('右の欄は、いま書いた指摘の設問になる。何も開いていなくても、その設問が開く', () => {
    const answer = answerWith({ issues: [{ id: 'x', question_id: '2', target: { field_id: 'f' }, text: {} }] });
    for (const before of ['1', null]) {
      show(answer);
      act(() => useStudio.setState({ cardQuestionId: before }));
      act(() => useStudio.getState().selectIssue('x', false));
      expect(useStudio.getState().cardQuestionId).toBe(before);
      act(() => useStudio.getState().leaveFinding());
      expect(useStudio.getState().cardQuestionId).toBe('2');
    }
  });
  it('書いている途中に一覧で別の設問を押したら、押した設問が開く', () => {
    show(answerWith());
    act(() => useStudio.setState({ pending: { id: 'p', question_id: '2', text: {}, deduction: null } as never }));
    act(() => useStudio.getState().openQuestion('3'));
    expect(useStudio.getState().cardQuestionId).toBe('3');
  });
});

describe('設問を押す', () => {
  it('もう一度押しても閉じない', () => {
    show(answerWith());
    press(rows()[0]);
    press(rows()[0]);
    expect(useStudio.getState().cardQuestionId).toBe('1');
  });
  it('解答解説の上に重なる時だけは、もう一度押すと一覧へ戻る', () => {
    show(answerWith(), { docked: true, listOpen: true, onToggleList: () => undefined });
    press(rows()[0]);
    expect(rows()).toHaveLength(1);
    press(rows()[0]);
    expect(rows()).toHaveLength(3);
  });
});

describe('印の案内を出さない時', () => {
  const q = { ...questions[0], method: '加点', items: [{ id: 'i1', label: '', points: 5, section_id: null }] } as unknown as Question;
  const notes = (ungraded: string[], stamped: boolean) => {
    const answer = answerWith({ comments: [{ question_id: '1', title: '', body: 'よく書けています。' }] });
    show(answer);
    const score = { total: 0, max_points: 5, ungraded_item_ids: ungraded, questions: [{ question_id: '1', max_points: 5, subtotal: 0, items: [] }] };
    const ink = { pages: [{ width: 1, height: 1, paths: [], texts: stamped ? [{ text: 'Nice try!', verdict: '1' }] : [] }], snapshot: { issues: {}, comments: { 1: 'よく書けています。' } } };
    act(() => {
      useStudio.setState({
        envelopes: { [KEY]: { answer, score, checks: [], can_undo: false, can_redo: false } }, inks: { [KEY]: { id: 'b1', ink } },
        builds: { [KEY]: { current: null, last_success: { id: 'b1', answer_revision: 1, next_page: [], needs_transcription: [] }, up_to_date: true } },
      } as never);
      root.render(createElement(QuestionNotes, { question: q }));
    });
    return /Nice try!/.test(box.textContent ?? '');
  };
  it('採点が残る間と、組み終えた紙に印が無い時', () => {
    expect(notes([], true)).toBe(true);
    expect(notes([], false)).toBe(false);
    expect(notes(['i1'], true)).toBe(false);
  });
});

describe('いまの設問が替わった時', () => {
  it('右で設問が開いていれば一緒に替わり、開いていなければ開かない', () => {
    show(answerWith());
    act(() => useStudio.getState().setActiveQuestion('2', false));
    expect(useStudio.getState().cardQuestionId).toBeNull();
    press(rows()[0]);
    act(() => useStudio.getState().setActiveQuestion('3', false));
    expect(useStudio.getState().cardQuestionId).toBe('3');
    expect(box.querySelector('#comment-3')).not.toBeNull();
  });
});

describe('一覧とメニューの並び', () => {
  it('「合計」は、送る一覧の外（上）に固定する', () => {
    show(answerWith());
    const list = box.querySelector('.t3-card-list')!;
    expect(list.contains(rows()[0])).toBe(true);
    expect(list.contains(box.querySelector('.t3-card-total'))).toBe(false);
    expect(box.querySelector('.t3-card-head + .t3-card-list')).toBe(list);
  });

  it('左の一覧は、手を付ける前は「未採点」、途中は右と同じ「まだ N問」', () => {
    const sidebar = (over: object) => {
      show(answerWith({ status: 'editing', layout_status: 'confirmed', source_name: '答案', page_count: 1, ...over }));
      const p = { ...useStudio.getState().project!, name: '見本', answer_count: 1, exported_count: 0, completed: false, created_at: '2026-12-01', updated_at: '2026-12-01' };
      useStudio.setState({ projects: [p], expandedProjectIds: { p1: true } } as never);
      act(() => root.render(createElement(LeftSidebar)));
      return box.querySelector('li li button')!.textContent;
    };
    const comment = [{ question_id: '1', title: '', body: '短評' }];
    expect(sidebar({})).toBe('答案未採点');
    expect(sidebar({ comments: comment })).toBe('答案まだ 2問');
    expect(sidebar({ comments: IDS.map((id) => ({ ...comment[0], question_id: id })) })).toBe('答案15 / 15');
  });

  it('選ぶ欄のメニューは欄の左端に、「…」のメニューはボタンの右端にそろえ、画面からはみ出さない', () => {
    const anchor = document.body.appendChild(document.createElement('button'));
    const width = vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(216);
    const left = (at: number, role: 'menu' | 'listbox') => {
      anchor.getBoundingClientRect = () => ({ left: at, right: at + 112, top: 0, bottom: 32 }) as DOMRect;
      act(() => root.render(createElement(Menu, { key: `${role}${at}`, anchor, role, items: [{ label: '減点' }], onClose: () => undefined })));
      return document.querySelector<HTMLElement>('.t3-menu')!.style.left;
    };
    expect(left(300, 'listbox')).toBe('300px');
    expect(left(300, 'menu')).toBe('196px');
    expect(left(window.innerWidth - 120, 'listbox')).toBe(`${window.innerWidth - 224}px`);
    width.mockRestore();
    anchor.remove();
  });
});
