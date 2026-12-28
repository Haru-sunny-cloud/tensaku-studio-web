/**
 * 画面の状態（store）の検査。サーバーは偽物で、架空の答案だけを使う。
 * 先に直すこと1（白紙の設問）と2（枠の外の指摘）。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../src/api/client', async (original) => {
  const real = await original<typeof import('../src/api/client')>();
  const api = new Proxy({} as Record<string, unknown>, { get: (t, k: string) => (t[k] ??= vi.fn()) });
  return { ...real, api };
});
vi.mock('../src/api/events', () => ({ probeServer: vi.fn(async () => true), whenServerUp: vi.fn(async () => undefined) }));

import { api, ApiRequestError } from '../src/api/client';
import { useStudio } from '../src/store/studioStore';
import { rememberSection } from '../src/lib/sectionMemory';
import { chooseRow, pointOf } from '../src/components/inspector/ScoreButtons';

type Fn = ReturnType<typeof vi.fn>;
const server = api as unknown as Record<string, Fn>;
const KEY = 'p1/a1';

const field = (id: string, questionId: string, content: string, y: number, extra: object = {}) => ({
  id, question_id: questionId, role: 'answer', page: 1, box: [0.1, y, 0.9, y + 0.05], origin: 'auto', confirmed: true,
  deleted: false, content, script: 'ja', rows: [], rows_origin: null, auto: { source: 'detect', box: [0.1, y, 0.9, y + 0.05] },
  edit: null, legacy: {}, ...extra,
});
const question = (id: string, max: number, sections: { id: string; name: string; max_points: number }[] = []) => ({
  id, title: '', max_points: max, method: '減点', question_type: '和訳', prompt: '', model_answer: '', deduction_cap: null,
  sections, items: [],
});

const SECTIONS = [{ id: 's1', name: '文構造', max_points: 2 }, { id: 's2', name: '和訳', max_points: 5 }];

function seed(fields: object[]) {
  const answer = {
    id: 'a1', assignment_id: 'as1', revision: 1, page_count: 1, layout_status: 'confirmed', status: 'in_progress',
    fields, issues: [], comments: [], judgements: [], correct: [], overall: null, source_name: '答案01.pdf',
  };
  const project = {
    id: 'p1', name: '作り話', answers: [answer],
    assignments: [{ id: 'as1', course: '作り話', round: 1, questions: [question('1', 20), question('2', 7, SECTIONS)] }],
  };
  useStudio.setState({
    project, answerId: 'a1', pending: null, selectedIssueId: null, unsavedDrafts: {}, issueDrafts: {}, outside: null,
    envelopes: { [KEY]: { answer, score: null, checks: [], can_undo: false, can_redo: false } },
  } as never);
}

const env = () => useStudio.getState().envelopes[KEY];
const bumped = (change: (answer: Record<string, unknown>) => object) => {
  const now = env();
  return { ...now, answer: { ...now.answer, ...change(now.answer as never), revision: now.answer.revision + 1 } };
};
const tick = (ms = 30) => new Promise((r) => setTimeout(r, ms));
const studio = () => useStudio.getState();

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  for (const fn of Object.values(server)) fn.mockReset();
  server.createIssue.mockImplementation(async (_p, _a, _r, body) =>
    bumped((a) => ({ issues: [...(a.issues as object[]), { ...body, category: '白紙', extra_id: null, needs_position_check: false }] })));
  server.patchIssue.mockImplementation(async () => bumped(() => ({})));
});

describe('白紙の設問', () => {
  it('白紙の枠に説明だけ書いて離れると、自動で入った点が選んだ点として保存される', async () => {
    seed([field('f1', '1', '空欄', 0.1)]);
    studio().startWholeField('f1');
    expect(studio().pending?.deduction).toBe(20);
    studio().setText({ why: '書き出しの形から考えます。' });
    studio().leaveFinding();
    await vi.waitFor(() => expect(server.createIssue).toHaveBeenCalledTimes(1));
    const body = server.createIssue.mock.calls[0][3];
    expect(body.deduction).toBe(20);
    expect(body.text.why).toBe('書き出しの形から考えます。');
    // 紙に出る点（書きかけ）と、得点（保存した指摘）が食い違わない
    await vi.waitFor(() => expect(studio().unsavedDrafts[KEY]).toBeUndefined());
    expect(env().answer.issues).toHaveLength(1);
  });

  it('何も書かずに離れたら、今までどおり消す', async () => {
    seed([field('f1', '1', '空欄', 0.1)]);
    studio().startWholeField('f1');
    studio().leaveFinding();
    await tick();
    expect(server.createIssue).not.toHaveBeenCalled();
    expect(studio().unsavedDrafts[KEY]).toBeUndefined();
    expect(studio().pending).toBeNull();
  });

  it('区分のある設問で1つの区分の欄だけが白紙なら、その区分の満点まで', async () => {
    const blank = field('f2', '2', '空欄', 0.3);
    seed([blank, field('f3', '2', '文', 0.5)]);
    rememberSection('p1', 'as1', '2', blank as never, 's1');
    studio().startWholeField('f2');
    expect(studio().pending).toMatchObject({ section_id: 's1', deduction: 2 });
    studio().setText({ why: 'カッコを付けてみましょう。' });
    studio().leaveFinding();
    await vi.waitFor(() => expect(server.createIssue).toHaveBeenCalledTimes(1));
    expect(server.createIssue.mock.calls[0][3]).toMatchObject({ deduction: 2, section_id: 's1' });
  });

  it('区分をまだ選んでいない白紙の欄は、区分を選んだ時にその満点が入る。選ばずに離れたら点を出さない', async () => {
    seed([field('f2', '2', '空欄', 0.7), field('f3', '2', '文', 0.85)]);
    studio().startWholeField('f2');
    expect(studio().pending?.deduction).toBeNull();
    studio().setSection('s2');
    expect(studio().pending).toMatchObject({ section_id: 's2', deduction: 5 });

    seed([field('f2', '2', '空欄', 0.45), field('f3', '2', '文', 0.55)]);
    studio().startWholeField('f2');
    studio().setText({ why: '説明だけ' });
    studio().leaveFinding();
    await tick();
    expect(server.createIssue).not.toHaveBeenCalled();
    expect(studio().unsavedDrafts[KEY]?.[0].deduction).toBeNull();
  });
});

describe('白紙の欄で、点の行（区分）を選ぶ', () => {
  it('行を選ぶと、その区分の満点が入り、カードでも決まった点として見える。別の行に替えると点も替わる', async () => {
    seed([field('f2', '2', '空欄', 0.2), field('f3', '2', '文', 0.9)]);
    studio().startWholeField('f2');
    expect(pointOf(studio().pending, null)).toBeNull();
    chooseRow('s2');
    expect(studio().pending).toMatchObject({ section_id: 's2', deduction: 5 });
    expect(pointOf(studio().pending, null)).toBe(5);
    chooseRow('s1');
    expect(studio().pending).toMatchObject({ section_id: 's1', deduction: 2 });
    studio().setText({ why: 'カッコを付けてみましょう。' });
    studio().leaveFinding();
    await vi.waitFor(() => expect(server.createIssue).toHaveBeenCalledTimes(1));
    expect(server.createIssue.mock.calls[0][3]).toMatchObject({ deduction: 2, section_id: 's1' });
  });
});

describe('枠の外の指摘', () => {
  const trace = { page: 1, rect: [0.2, 0.7, 0.5, 0.72], start: [0.2, 0.7], end: [0.5, 0.72], unit: 'auto', question_id: '1' };
  const made = field('f9', '1', '文', 0.69, { origin: 'manual', auto: null, edit: { op: 'create' } });

  beforeEach(() => {
    seed([field('f1', '1', '文', 0.1)]);
    server.patchLayout.mockImplementation(async () => bumped((a) => ({ fields: [...(a.fields as object[]), made] })));
    server.confirmLayout.mockImplementation(async () => bumped(() => ({})));
    server.discardField.mockImplementation(async () =>
      bumped((a) => ({ fields: (a.fields as { id: string }[]).filter((f) => f.id !== 'f9') })));
    server.snap.mockResolvedValue({
      question_id: '1', target: null, confidence: 'high', reasons: [], text_candidates: [], alternatives: [], units: [], existing_issue_ids: [],
    });
    useStudio.setState({ outside: trace } as never);
  });

  it('「指摘する」を押したあと何も書かずにやめたら、足した枠も消す', async () => {
    await studio().pointOutside();
    expect(studio().pending?.target.field_id).toBe('f9');
    studio().leaveFinding();
    await vi.waitFor(() => expect(server.discardField).toHaveBeenCalledTimes(1));
    expect(server.discardField.mock.calls[0].slice(0, 2)).toEqual(['p1', 'a1']);
    expect(server.discardField.mock.calls[0][3]).toEqual({ field_id: 'f9' });
    await vi.waitFor(() => expect(env().answer.fields.map((f) => f.id)).toEqual(['f1']));
  });

  it('説明を書いた・点を選んだ時は、枠を残す', async () => {
    await studio().pointOutside();
    studio().setText({ why: 'カッコの位置が違います。' });
    studio().leaveFinding();
    await tick();
    expect(server.discardField).not.toHaveBeenCalled();

    seed([field('f1', '1', '文', 0.1)]);
    useStudio.setState({ outside: trace } as never);
    await studio().pointOutside();
    studio().chooseDeduction(1);
    await vi.waitFor(() => expect(server.createIssue).toHaveBeenCalledTimes(1));
    studio().leaveFinding();
    await tick();
    expect(server.discardField).not.toHaveBeenCalled();
  });
});

describe('もう指摘がある1語をなぞる', () => {
  const again = async (another?: boolean) => {
    seed([field('f1', '9', '英文', 0.1)]);
    const old = { id: 'old', question_id: '9', item_id: null, section_id: null, kind: '通常', deduction: 2, text: { correct_form: '', rule: '', why: '' }, target: { field_id: 'f1', type: 'spans', mark: 'underline', spans: [{ line: 0, x0: 0.2, x1: 0.3 }], text: '', text_source: null } };
    useStudio.setState({ envelopes: { [KEY]: { ...env(), answer: { ...env().answer, issues: [old] } } } } as never);
    server.snap.mockResolvedValue({ question_id: '9', target: old.target, confidence: 'high', reasons: [], text_candidates: [], alternatives: [], units: [{ line: 0, x0: 0.2, x1: 0.3 }], existing_issue_ids: ['old'] });
    await studio().snapSelection({ page: 1, rect: [0.2, 0.1, 0.3, 0.12], start: [0.2, 0.1], end: [0.3, 0.12], unit: 'auto', another });
  };
  it('その指摘を開いたまま、もう一度なぞったら、2件目を始める', async () => {
    await again(true);
    expect(studio().pending).toMatchObject({ question_id: '9', deduction: null });
    expect(studio().selectedIssueId).not.toBe('old');
  });
  it('そうでなければ、前の指摘を開く', async () => {
    await again();
    expect(studio().pending).toBeNull();
    expect(studio().selectedIssueId).toBe('old');
  });
});

describe('○×を付けた後の指摘', () => {
  const snapTo = async (judgement: object | null) => {
    seed([field('f1', '9', '記号', 0.1)]);
    const s = studio();
    const q = { ...question('9', 4), method: '一致', items: [{ id: 'i9', label: '正答', points: 4, section_id: null }] };
    useStudio.setState({
      project: { ...s.project!, assignments: [{ ...s.project!.assignments[0], questions: [q] }] },
      envelopes: { [KEY]: { ...env(), answer: { ...env().answer, judgements: judgement ? [judgement] : [] } } },
    } as never);
    const target = { field_id: 'f1', type: 'spans', mark: 'underline', spans: [{ line: 0, x0: 0.2, x1: 0.3 }], text: '', text_source: null };
    server.snap.mockResolvedValue({ question_id: '9', target, confidence: 'high', reasons: [], text_candidates: [], alternatives: [], units: [], existing_issue_ids: [] });
    await studio().snapSelection({ page: 1, rect: [0.2, 0.1, 0.3, 0.12], start: [0.2, 0.1], end: [0.3, 0.12], unit: 'auto' });
  };
  it('× の所をなぞると、その項目と点が入っていて、説明を書いて離れると保存する', async () => {
    await snapTo({ item_id: 'i9', result: '得ていない', points: null });
    expect(studio().pending).toMatchObject({ item_id: 'i9', deduction: 4, auto: true });
    studio().setText({ why: '作り話の説明です。' });
    studio().leaveFinding();
    await vi.waitFor(() => expect(server.createIssue).toHaveBeenCalledTimes(1));
    expect(server.createIssue.mock.calls[0][3]).toMatchObject({ item_id: 'i9', deduction: 4 });
  });
  it('× の所をなぞっただけで離れたら、指摘は残さない', async () => {
    await snapTo({ item_id: 'i9', result: '得ていない', points: null });
    studio().leaveFinding();
    await tick();
    expect(server.createIssue).not.toHaveBeenCalled();
    expect(studio().unsavedDrafts[KEY]).toBeUndefined();
  });
  it('○・まだの所では、点は入れない', async () => {
    await snapTo({ item_id: 'i9', result: '得た', points: null });
    expect(studio().pending).toMatchObject({ item_id: 'i9', deduction: null });
    await snapTo(null);
    expect(studio().pending).toMatchObject({ item_id: 'i9', deduction: null });
  });
});

describe('左の一覧', () => {
  it('解答解説を並べたらしまい、やめたら戻す。その間の開け閉めは覚えない', () => {
    useStudio.setState({ sidebarPaired: false, sidebarOpen: true, layout: { ...studio().layout, leftOpen: true } });
    vi.stubGlobal('innerWidth', 1920);
    studio().pairSidebar(true);
    expect(studio().sidebarOpen).toBe(false);
    studio().toggleSidebar();
    expect(studio().sidebarOpen).toBe(true);
    studio().pairSidebar(true);
    expect(studio().sidebarOpen).toBe(true);
    studio().toggleSidebar();
    expect(studio().layout.leftOpen).toBe(true);
    studio().pairSidebar(false);
    expect(studio().sidebarOpen).toBe(true);
    vi.unstubAllGlobals();
  });
});

describe('解答解説を設問の所へ動かす合図', () => {
  it('設問が替わった時だけ進む。同じ設問の間は、人がめくった所に居る', () => {
    seed([field('f1', '1', '文', 0.1), field('f2', '2', '文', 0.3)]);
    const turn = () => studio().questionTurn;
    let last = turn();
    const moved = (act: () => void) => { act(); const now = turn(); const yes = now > last; last = now; return yes; };
    studio().setActiveQuestion('1');
    last = turn();
    expect(moved(() => studio().setActiveQuestion('2'))).toBe(true);
    expect(moved(() => studio().setActiveQuestion('2'))).toBe(false);
    expect(moved(() => studio().setActiveQuestion('2', false))).toBe(false);
    expect(moved(() => useStudio.setState({ activeQuestionId: '1' }))).toBe(true);
    expect(moved(() => studio().setText({ why: '文' }))).toBe(false);
  });
});

describe('設定の保存', () => {
  it('開いている答案の「直す所」と紙の赤入れを、すぐ取り直す', async () => {
    seed([field('f1', '1', '文', 0.1)]);
    const asked = vi.fn(async () => undefined);
    const { requestBuild, refreshAnswer } = studio();
    useStudio.setState({ requestBuild: asked, refreshAnswer: asked });
    server.putSettings = vi.fn(async (x: unknown) => x) as never;
    server.health = vi.fn(async () => null) as never;
    await studio().saveSettings({ grader_surname: '山田' } as never);
    await vi.waitFor(() => expect(asked).toHaveBeenCalledTimes(2));
    useStudio.setState({ requestBuild, refreshAnswer });
  });
});

describe('新しい案件', () => {
  const pdf = (name: string) => new File(['x'], name);
  const body = { name: '見本 第1回', assignments: [] };

  it('読めない PDF があれば、案件を作る前に止め、どのファイルかを言う', async () => {
    server.checkPdf = vi.fn(async () => { throw new ApiRequestError(422, { code: 'PDF_INVALID', message: 'PDF として読めません。', fix: '確かめてください。', where: null, current_revision: null }); }) as never;
    server.createProject = vi.fn() as never;
    expect(await studio().createProject(body, [pdf('乙.pdf')])).toBe(false);
    expect(server.createProject).not.toHaveBeenCalled();
    expect(studio().toasts.at(-1)?.message).toContain('乙.pdf');
  });

  it('答案を渡せなかった時は、空の案件を消す。答案が入っていれば消さない', async () => {
    server.checkPdf = vi.fn(async () => undefined) as never;
    server.createProject = vi.fn(async () => ({ id: 'p9', assignments: [{ id: 'as9' }], answers: [] })) as never;
    server.uploadAnswers = vi.fn(async () => { throw new Error('失敗'); }) as never;
    server.deleteProject = vi.fn(async () => undefined) as never;
    server.getProject = vi.fn(async () => ({ id: 'p9', answers: [] })) as never;
    expect(await studio().createProject(body, [pdf('甲.pdf')])).toBe(false);
    expect(server.deleteProject).toHaveBeenCalledWith('p9');
    server.getProject = vi.fn(async () => ({ id: 'p9', answers: [{ id: 'a1' }] })) as never;
    await studio().createProject(body, [pdf('甲.pdf')]);
    expect(server.deleteProject).toHaveBeenCalledTimes(1);
  });
});

describe('下線の端を動かす', () => {
  it('保存した形が届くまで終わらない（紙は、動かした形のまま待てる）', async () => {
    seed([field('f1', '1', '文', 0.1)]);
    const span = (x1: number) => ({ line: 0, x0: 0.2, x1, underline_offset: null, chars: null, manual: false });
    const target = (x1: number) => ({ field_id: 'f1', type: 'spans', mark: 'underline', spans: [span(x1)], text: '', text_source: null });
    const now = env();
    useStudio.setState({ envelopes: { [KEY]: { ...now, answer: { ...now.answer, issues: [{ id: 'i1', question_id: '1', target: target(0.6) }] } } } } as never);
    server.snapAdjust = vi.fn(async () => ({ target: target(0.5) })) as never;
    let arrive = () => {};
    server.patchIssue.mockImplementation((_p, _a, _r, _id, body) => new Promise((done) => {
      arrive = () => done(bumped((a) => ({ issues: (a.issues as object[]).map((i) => ({ ...i, ...body })) })));
    }));
    let over = false;
    const moving = studio().adjustTarget('i1', target(0.5) as never, true).then(() => { over = true; });
    await vi.waitFor(() => expect(server.patchIssue).toHaveBeenCalledTimes(1));
    await tick();
    expect(over).toBe(false);
    arrive();
    await moving;
    expect(env().answer.issues[0].target.spans[0].x1).toBe(0.5);
  });
});
