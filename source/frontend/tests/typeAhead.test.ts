/** 欄に入る前に打った字の行き先。サーバーは偽物で、架空の答案だけを使う */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../src/api/client', async (original) => {
  const real = await original<typeof import('../src/api/client')>();
  const api = new Proxy({} as Record<string, unknown>, { get: (t, k: string) => (t[k] ??= vi.fn(async () => undefined)) });
  return { ...real, api };
});
vi.mock('../src/api/events', () => ({ probeServer: vi.fn(async () => true), whenServerUp: vi.fn(async () => undefined) }));

import { useStudio } from '../src/store/studioStore';
import { closeAhead, connectShortcuts, endStray, isAhead, keepAhead, strayKey, withAhead, type Key } from '../src/lib/typeAhead';

const k = (c: string): Key => ({ code: /\d/.test(c) ? `Digit${c}` : `Key${c.toUpperCase()}`, key: c, shift: false });
const none = () => {};
const run = vi.fn();
const studio = () => useStudio.getState();
const ran = () => run.mock.calls.map(([x]) => (x as Key).key).join('');

const field = { id: 'f1', question_id: '1', role: 'answer', page: 1, box: [0.1, 0.1, 0.9, 0.2], deleted: false, content: '文', rows: [] };
const pending = (id: string) => ({
  id, page: 1, question_id: '1', item_id: null, section_id: null, kind: '通常', deduction: null, altIndex: -1, existingIds: [], saving: false,
  target: { field_id: 'f1', type: 'spans', mark: 'underline', spans: [], text: '', text_source: null }, snap: {},
  text: { error_kind: '', corrected: '', on_answer: '', on_answer_auto: true, rule: '', why: '' },
});

beforeEach(() => {
  document.body.innerHTML = '';
  run.mockReset();
  connectShortcuts(run);
  const answer = { id: 'a1', assignment_id: 'as1', revision: 1, page_count: 1, fields: [field], issues: [], comments: [], judgements: [], correct: [] };
  const question = { id: '1', title: '', max_points: 10, method: '減点', deduction_cap: null, sections: [], items: [] };
  useStudio.setState({
    project: { id: 'p1', answers: [answer], assignments: [{ id: 'as1', questions: [question] }] }, answerId: 'a1', mode: 'annotate',
    pending: null, selectedIssueId: null, cardQuestionId: null, notesOpen: false, keyGuard: null, unsavedDrafts: {}, outside: null,
    envelopes: { 'p1/a1': { answer, score: null, checks: [], can_undo: false, can_redo: false } },
  } as never);
});

describe('なぞってから欄が出るまで', () => {
  const later = () => {
    let done!: () => void;
    return { wait: new Promise<void>((r) => { done = r; }), done: () => done() };
  };

  it('すぐ押した点と続けて打った文を、できた指摘へ入れる', async () => {
    const snap = later();
    const work = withAhead(async () => { await snap.wait; useStudio.setState({ pending: pending('n1') } as never); });
    for (const c of '2for') expect(keepAhead(k(c), false, none)).toBe(true);
    // 字は仮の欄が受ける。ここでは欄がないので、受けた後の形を置く
    const { writeAhead } = await import('../src/lib/typeAhead');
    writeAhead('for');
    snap.done();
    await work;
    expect(studio().pending).toMatchObject({ id: 'n1', deduction: 2, text: { on_answer: 'for' } });
    expect(isAhead()).toBe(false);
    expect(run).not.toHaveBeenCalled();
  });

  it('続けて2か所をなぞっても、点はそれぞれの指摘に入る', async () => {
    const [one, two] = [later(), later()];
    const first = withAhead(async () => { await one.wait; useStudio.setState({ pending: pending('n1') } as never); });
    keepAhead(k('2'), false, none);
    const second = withAhead(async () => { studio().leaveFinding(); await two.wait; useStudio.setState({ pending: pending('n2') } as never); });
    keepAhead(k('3'), false, none);
    two.done();
    one.done();
    await first;
    await second;
    expect(studio().unsavedDrafts['p1/a1'].map((d) => [d.id, d.deduction])).toEqual([['n1', 2], ['n2', 3]]);
  });

  it('待つ間に閉じても、点は入ってから閉じる', async () => {
    const snap = later();
    const work = withAhead(async () => { await snap.wait; useStudio.setState({ pending: pending('n1') } as never); });
    keepAhead(k('4'), false, none);
    expect(closeAhead()).toBe(true);
    snap.done();
    await work;
    expect(studio().pending).toBeNull();
    expect(studio().unsavedDrafts['p1/a1'][0].deduction).toBe(4);
  });

  it('指摘にならなければ、点は捨て、ほかの指摘に入れない', async () => {
    const work = withAhead(async () => {});
    keepAhead(k('4'), false, none);
    await work;
    expect(isAhead()).toBe(false);
    expect(studio().unsavedDrafts).toEqual({});
  });
});

describe('欄の外で打った字', () => {
  // 偽の時計は毎回 0 から始まるので、前の検査より後の時刻まで進める
  let from = 0;
  beforeEach(() => { vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'performance'] }); vi.advanceTimersByTime(from += 20000); });
  afterEach(() => { vi.advanceTimersByTime(5000); vi.useRealTimers(); });
  const type = (text: string, gap = 80) => [...text].forEach((c) => { strayKey(k(c), false, none); vi.advanceTimersByTime(gap); });

  it('1字だけなら、近道キーとして働く', () => {
    type('f');
    expect(run).not.toHaveBeenCalled();
    vi.advanceTimersByTime(300);
    expect(ran()).toBe('f');
  });

  it('文の中の字は、近道キーとして働かない', () => {
    type('front of');
    vi.advanceTimersByTime(2000);
    expect(run).not.toHaveBeenCalled();
  });

  const place = (id: string) => {
    document.body.innerHTML = `<textarea id="${id}"></textarea>`;
    const area = document.querySelector('textarea')!;
    area.getClientRects = () => [{}] as never;
    return area;
  };

  it('指摘を書いている間なら、文の頭の字は指摘の文の欄に入る', () => {
    const area = place('finding-text');
    useStudio.setState({ pending: pending('n1') } as never);
    type('no');
    expect(area.value).toBe('n');       // o は、移った先の欄にブラウザが入れる
    expect(document.activeElement).toBe(area);
    vi.advanceTimersByTime(2000);
    expect(run).not.toHaveBeenCalled();
  });

  it('指摘を閉じた後は、どんな間で押しても短評や講評に入れず、押した順に全部働く', () => {
    for (const open of [{ cardQuestionId: '1', notesOpen: false }, { cardQuestionId: '1', notesOpen: true }]) {
      for (const gap of [0, 40, 120, 290, 310, 700]) {
        const area = place(open.notesOpen ? 'overall-text' : 'comment-1');
        useStudio.setState(open);
        for (const keys of ['no', 'noo', 'nox', 'onjk']) {
          run.mockReset();
          type(keys, gap);
          vi.advanceTimersByTime(400);
          expect([gap, ran(), area.value, document.activeElement === area]).toEqual([gap, keys, '', false]);
        }
      }
    }
  });

  it('短評の欄の外で打った文は、どこにも入れず、近道キーとしても働かせない', () => {
    const area = place('comment-1');
    useStudio.setState({ cardQuestionId: '1' });
    type('for example');
    vi.advanceTimersByTime(2000);
    expect([ran(), area.value]).toEqual(['', '']);
  });

  it('欄の外で打った文のすぐ後でも、閉じれば次の字から近道キーに戻る', () => {
    place('finding-text');
    useStudio.setState({ pending: pending('n1'), cardQuestionId: '1' } as never);
    type('ab');
    endStray();
    useStudio.setState({ pending: null });
    type('n');
    vi.advanceTimersByTime(400);
    expect(ran()).toBe('n');
  });

  it('続けて押す操作は、待たせず、1つも落とさない', () => {
    type('nnn', 40);
    expect(ran()).toBe('nnn');
    document.body.innerHTML = '<textarea id="comment-1"></textarea>';
    document.querySelector('textarea')!.getClientRects = () => [{}] as never;
    useStudio.setState({ cardQuestionId: '1' });
    type('jj', 40);
    vi.advanceTimersByTime(400);
    expect(ran()).toBe('nnnjj');
  });

  it('文の途中の Backspace では、指摘を消さない', () => {
    expect(strayKey({ code: 'Backspace', key: 'Backspace', shift: false }, false, none)).toBe(false);
    type('ab');
    expect(strayKey({ code: 'Backspace', key: 'Backspace', shift: false }, false, none)).toBe(true);
  });
});
