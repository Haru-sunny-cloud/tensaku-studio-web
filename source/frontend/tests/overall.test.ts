/** 講評の1つの欄（5つの部分との行き来）と、短評の題の検査。サーバーは偽物で、文は作り話 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../src/api/client', async (original) => {
  const real = await original<typeof import('../src/api/client')>();
  const api = new Proxy({} as Record<string, unknown>, { get: (t, k: string) => (t[k] ??= vi.fn()) });
  return { ...real, api };
});
vi.mock('../src/api/events', () => ({ probeServer: vi.fn(async () => true), whenServerUp: vi.fn(async () => undefined) }));

import { act, createElement } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { api } from '../src/api/client';
import { OverallCard } from '../src/components/OverallCard';
import { QuestionNotes } from '../src/components/QuestionNotes';
import { focusName } from '../src/lib/focusCheck';
import { editOverall, joinOverall, OVERALL_ORDER } from '../src/lib/overallText';
import { useStudio } from '../src/store/studioStore';
import type { Check, OverallComment } from '../src/types/contract';

const FIVE: OverallComment = {
  reply: '一言をありがとうございます。', strengths: '語順が正しく書けています。', mistakes: '冠詞の落としが2つありました。',
  improvement: '名詞の前を確かめましょう。', next: '次は長い文にも挑戦してください。',
};
const EMPTY: OverallComment = { reply: '', strengths: '', mistakes: '', improvement: '', next: '' };
const shown = joinOverall(FIVE);
/** 返却PDFのつなぎ方（engine_adapter.build_corrections と 答案のページを組む.講評の行） */
const printed = (o: OverallComment) => OVERALL_ORDER.map((k) => o[k]).filter((t) => t.trim()).join('');

describe('講評のつなぎ方', () => {
  it('5つを順に、間を空けずにつなぐ', () => {
    expect(shown).toBe(FIVE.reply + FIVE.strengths + FIVE.mistakes + FIVE.improvement + FIVE.next);
    expect(joinOverall({ ...FIVE, mistakes: ' \n' })).toBe(printed({ ...FIVE, mistakes: '' }));
  });
  it('同じ文なら何も変えない', () => expect(editOverall(FIVE, shown)).toBe(FIVE));
  it('直した所の部分だけが変わり、元に戻せば元の5つに戻る', () => {
    const edited = editOverall(FIVE, shown.replace('2つ', '3つ'));
    expect(edited).toEqual({ ...FIVE, mistakes: '冠詞の落としが3つありました。' });
    expect(editOverall(edited, shown)).toEqual(FIVE);
  });
  it('境目に足した文は、前の文が終わっていれば次の部分に入る', () => {
    const at = FIVE.reply.length;
    expect(editOverall(FIVE, `${shown.slice(0, at)}さて、${shown.slice(at)}`)).toEqual({ ...FIVE, strengths: `さて、${FIVE.strengths}` });
    expect(editOverall(FIVE, `${shown.slice(0, at)}\n${shown.slice(at)}`)).toEqual({ ...FIVE, reply: `${FIVE.reply}\n` });
    expect(editOverall(FIVE, `${shown}では。`)).toEqual({ ...FIVE, next: `${FIVE.next}では。` });
  });
  it('はじめから1つの欄で書いた文と、全部を書き直した文は、1つの部分に入る', () => {
    expect(editOverall(EMPTY, 'よく')).toEqual({ ...EMPTY, next: 'よく' });
    expect(editOverall(FIVE, 'XYZ')).toEqual({ ...EMPTY, next: 'XYZ' });
    expect(editOverall(FIVE, '')).toEqual(EMPTY);
  });
  it('一言への応答だけがあるとき、書き足した文を応答にしない', () => {
    expect(editOverall({ ...EMPTY, reply: FIVE.reply }, `${FIVE.reply}理`)).toEqual({ ...EMPTY, reply: FIVE.reply, next: '理' });
  });
  it('絵文字を部分の境目で割らない', () => {
    const before = { ...EMPTY, reply: 'あ😀', strengths: '😁い' };
    expect(editOverall(before, 'あ😁い')).toEqual({ ...EMPTY, reply: 'あ', strengths: '😁い' });
  });
  it('どう直しても、保存した5つをつなぐと画面の文と同じ（刷る文も同じ）', () => {
    let seed = 7;
    const rand = (n: number) => { seed = (seed * 1103515245 + 12345) % 2147483648; return Math.floor((seed / 2147483648) * n); };
    const bits = ['。', 'あ', 'い', '\n', ' ', '　', '😀', 'ab', 'です。', ''];
    const word = (n: number) => Array.from({ length: rand(n) }, () => bits[rand(bits.length)]).join('');
    for (let run = 0; run < 3000; run++) {
      let now: OverallComment = { reply: word(4), strengths: word(4), mistakes: word(4), improvement: word(4), next: word(4) };
      for (let step = 0; step < 6; step++) {
        const chars = Array.from(joinOverall(now));
        const a = rand(chars.length + 1);
        const b = a + rand(chars.length - a + 1);
        const text = [...chars.slice(0, a), word(4), ...chars.slice(b)].join('');
        now = editOverall(now, text);
        expect(joinOverall(now)).toBe(text);
        if (text.trim()) expect(printed(now)).toBe(text);
      }
    }
  });
});

/* ---- 画面 ---- */

const KEY = 'p1/a1';
const server = api as unknown as Record<string, ReturnType<typeof vi.fn>>;
const studio = () => useStudio.getState();
const wait = (ms: number) => act(async () => { await new Promise((r) => setTimeout(r, ms)); });

function seed(title: string) {
  const answer = {
    id: 'a1', assignment_id: 'as1', revision: 1, page_count: 1, layout_status: 'confirmed', status: 'editing', fields: [], issues: [],
    comments: [{ question_id: '1', title, body: '前の短評です。', legacy: {} }], judgements: [], correct: [], overall: FIVE,
    student: { name: '見本 太郎', course: '' }, student_message: '', source_name: '答案01.pdf',
  };
  const question = { id: '1', title: '問1', max_points: 5, method: '減点', question_type: '和訳', prompt: '', model_answer: '', deduction_cap: null, sections: [], items: [] };
  useStudio.setState({
    project: { id: 'p1', name: '作り話', answers: [answer], assignments: [{ id: 'as1', course: '作り話', round: 1, questions: [question] }] },
    answerId: 'a1', overallDrafts: {}, commentDrafts: {}, answerDrafts: {}, builds: {},
    envelopes: { [KEY]: { answer, score: null, checks: [], can_undo: false, can_redo: false } },
  } as never);
}

const box = (name: string) => document.querySelector<HTMLTextAreaElement>(`[data-focus="${name}"]`)!;
function type(el: HTMLTextAreaElement, value: string) {
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(el, value);
    el.dispatchEvent(new Event('input', { bubbles: true }));
  });
}
let root: Root | null = null;
async function open(title = '手で直した題', what: 'overall' | 'comment' = 'overall') {
  seed(title);
  const host = document.body.appendChild(document.createElement('div'));
  root = createRoot(host);
  await act(async () => { root!.render(what === 'overall' ? createElement(OverallCard)
    : createElement(QuestionNotes, { question: studio().project!.assignments[0].questions[0] })); });
}

describe('講評と短評のカード', () => {
  beforeEach(() => {
    (globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;
    document.body.innerHTML = '';
    for (const f of Object.values(server)) f.mockReset();
    server.measureOverall.mockResolvedValue({ lines: 1, capacity: 10, chars: 1, overflow: false });
    const env = (change: object) => ({ ...studio().envelopes[KEY], answer: { ...studio().envelopes[KEY].answer, ...change } });
    server.putOverall.mockImplementation(async (_p: string, _a: string, _r: number, overall: OverallComment) => env({ overall }));
    server.putComments.mockImplementation(async (_p: string, _a: string, _r: number, body: { comments: object[] }) => env({ comments: body.comments }));
  });

  afterEach(() => { act(() => root?.unmount()); root = null; });

  it('前の5つを1つの欄に出し、触らなければ何も送らない', async () => {
    await open();
    expect(document.querySelectorAll('[data-focus^="overall-"]').length).toBe(1);
    expect(box('overall-text').value).toBe(shown);
    await wait(650);
    expect(server.putOverall).not.toHaveBeenCalled();
    expect(server.putComments).not.toHaveBeenCalled();
  });
  it('直すと、その部分だけを変えて5つの形で送る', async () => {
    await open();
    type(box('overall-text'), shown.replace('2つ', '3つ'));
    expect(studio().overallDrafts[KEY]).toEqual({ ...FIVE, mistakes: '冠詞の落としが3つありました。' });
    await wait(650);
    expect(server.putOverall.mock.calls[0][3]).toEqual({ ...FIVE, mistakes: '冠詞の落としが3つありました。' });
    expect(box('overall-text').value).toBe(shown.replace('2つ', '3つ'));
  });
  it('紙で言いかえて刷る言葉を書いた時だけ、欄の下で知らせる', async () => {
    await open();
    const note = () => document.querySelector('.t3-card-note')?.textContent ?? '';
    act(() => useStudio.setState({ settings: { return_form: 'まとめた形' } } as never));
    expect(note()).toBe('');
    type(box('overall-text'), '続きのページの例から復習しましょう。');
    expect(note()).toContain('各問の下の説明');
    act(() => useStudio.setState({ settings: { return_form: '今の形' } } as never));
    expect(note()).toBe('');
  });
  it.each([['手で直した題', '手で直した題'], ['', '問1']])('短評は本文だけを直し、題「%s」は「%s」で送る', async (title, sent) => {
    await open(title, 'comment');
    expect(document.querySelector('[data-focus^="comment-title"]')).toBeNull();
    type(box('comment-body-1'), '新しい短評です。');
    await wait(650);
    expect(server.putComments.mock.calls[0][3]).toEqual({ comments: [{ question_id: '1', title: sent, body: '新しい短評です。' }] });
  });
  it('講評のどの確認からも、1つの欄へ移る', () => {
    seed('題');
    const at = (code: string, message: string, extra: object = {}) =>
      focusName({ code, message, severity: 'warn', fix: '', detail: null, where: { answer_id: 'a1', page: null, question_id: null, issue_id: null, field_id: null, ...extra } } as Check);
    for (const k of ['reply', 'good', 'weak', 'improve', 'next']) expect(at('MISSING_GLYPH', '', { focus_key: `overall.${k}` })).toBe('overall-text');
    expect(at('OVERALL_SOMETHING_NEW', '知らない確認です。')).toBe('overall-text');
    expect(at('OVERALL_OVERFLOW', '講評が 20 行あります。')).toBe('overall-text');
    expect(at('MISSING_GLYPH', '問1: 短評に刷れない字があります: ～', { question_id: '1' })).toBe('comment-body-1');
  });
});
