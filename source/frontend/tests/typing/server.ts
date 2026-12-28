/** 履歴つきの小さな偽物のサーバー。返事の遅れを変えられる。答案は作り話 */
import type { Answer, AnswerEnvelope, Field, Issue, Question, Score } from '../../src/types/contract';

const text = () => ({ error_kind: '', corrected: '', on_answer: '', on_answer_auto: true, rule: '', why: '' });
const item = (id: string, points: number) => ({ id, label: `項目${id}`, points, section_id: null, legacy: {} });
const q = (id: string, method: string, max: number, items: object[] = [], sections: object[] = []) => ({
  id, title: `問${id}`, max_points: max, method, question_type: '和訳', prompt: '', model_answer: '', deduction_cap: null, sections, items, legacy: {},
}) as unknown as Question;
export const QUESTIONS = [
  q('1', '減点', 10), q('2', '一致', 4, [item('2-a', 4)]), q('3', '加点', 3, [item('3-a', 3)]),
  q('4', '加点', 5, [item('4-a', 2), item('4-b', 3)]), q('5', '減点', 6, [], [{ id: '5-x', name: '前半', max_points: 3, legacy: {} }, { id: '5-y', name: '後半', max_points: 3, legacy: {} }]),
  q('6', '減点', 5),
];
/** 語の左右。どの欄も1行に4語 */
export const WORDS: [number, number][] = [[0.12, 0.26], [0.3, 0.44], [0.48, 0.62], [0.66, 0.78]];
export const rowY = (n: number) => 0.06 + n * 0.12;
const FIELDS = QUESTIONS.map((x, i) => {
  const y = rowY(i);
  return {
    id: `f${x.id}`, question_id: x.id, role: 'answer', page: 1, box: [0.1, y, 0.8, y + 0.04], origin: 'auto', confirmed: true, deleted: false, content: '文', script: 'en',
    rows: [{ top: [y, 0], bottom: [y + 0.04, 0], text: null }], rows_origin: 'rule', auto: null, edit: null, legacy: {},
  };
}) as unknown as Field[];

type Doc = Answer;
interface Kept { now: Doc; undos: Doc[]; redos: Doc[] }
const fresh = (id: string): Doc => ({
  id, revision: 1, assignment_id: 'as1', source_name: `${id}.pdf`, source_sha256: id, normalized_sha256: id, page_count: 1, page_width_pt: 595, page_height_pt: 842,
  student: { name: '', course: '' }, student_message: '', writing_style: '短め', status: 'editing', layout_status: 'confirmed', fields: FIELDS, issues: [], judgements: [], comments: [],
  overall: { reply: '', strengths: '', mistakes: '', improvement: '', next: '' }, exported: null, updated_at: '', legacy: {}, nudges: [], correct: [],
}) as unknown as Doc;

const loss = (x: Question, a: Doc, id: string) => {
  const lost = a.issues.filter((i) => i.item_id === id).map((i) => i.deduction);
  const own = x.items.find((i) => i.id === id)!;
  const sum = lost.reduce((n, m) => n + m, 0);
  return lost.length ? (x.method === '加点' && x.items.length === 1 && sum <= own.points ? sum : Math.min(own.points, Math.max(...lost))) : null;
};
function score(a: Doc): Score {
  const place = (i: Issue) => QUESTIONS.findIndex((x) => x.id === i.question_id) * 10 + (i.target.spans[0]?.x0 ?? 0);
  const sorted = [...a.issues].sort((m, n) => place(m) - place(n) || (m.id < n.id ? -1 : 1));
  const ungraded: string[] = [];
  const questions = QUESTIONS.map((x) => {
    let got = x.max_points;
    if (x.method === '減点') got -= a.issues.filter((i) => i.question_id === x.id).reduce((n, i) => n + i.deduction, 0);
    else {
      got = 0;
      for (const i of x.items) {
        const lost = loss(x, a, i.id);
        const j = a.judgements.find((v) => v.item_id === i.id);
        if (lost !== null) got += i.points - lost;
        else if (!j) ungraded.push(i.id);
        else got += j.result === '得た' ? i.points : j.result === '裁量' ? j.points ?? 0 : 0;
      }
    }
    return { question_id: x.id, method: x.method, max_points: x.max_points, subtotal: Math.max(0, got), display: '', items: [] };
  });
  return {
    answer_id: a.id, answer_revision: a.revision, total: questions.reduce((n, x) => n + x.subtotal, 0), max_points: 33, provisional: false, ungraded_item_ids: ungraded, questions,
    marks: Object.fromEntries(sorted.map((i, n) => [i.id, `（${'アイウエオカキクケコサシスセソタチツテト'[n] ?? n}）`])),
    issue_points: Object.fromEntries(sorted.map((i) => [i.id, i.deduction ? `−${i.deduction}` : '減点なし'])), warnings: [],
  } as Score;
}

export class Server {
  docs = new Map<string, Kept>();
  pid = '';
  /** 返事までの時間 */
  wait: (what: string) => number = () => 5;
  reset() { this.docs = new Map(['a1', 'a2', 'a3'].map((id) => [id, { now: fresh(id), undos: [], redos: [] }])); }
  envelope(id: string): AnswerEnvelope {
    const d = this.docs.get(id)!;
    return {
      answer: d.now, score: score(d.now), checks: [], can_undo: d.undos.length > 0, can_redo: d.redos.length > 0,
      undo_revision: d.undos.at(-1)?.revision ?? null, redo_revision: d.redos.at(-1)?.revision ?? null,
    };
  }
  project() {
    return { schema_version: 1, id: 'p1', name: '作り話', revision: 1, created_at: '', updated_at: '', completed: null, answers: [...this.docs.values()].map((d) => d.now),
      assignments: [{ id: 'as1', legacy_id: '', subject: '英語', course: '作り話', round: 1, max_points: 33, template_id: null, questions: QUESTIONS, legacy: {}, answer_key_pdf: null }] };
  }
  private async late(what: string) { await new Promise<void>((done) => { setTimeout(done, this.wait(what)); }); }
  private edit(id: string, revision: number, change: (a: Doc) => Partial<Doc>) {
    const d = this.docs.get(id)!;
    if (d.now.revision !== revision) throw new Error(`版が違う ${d.now.revision} ${revision}`);
    d.undos.push(d.now);
    d.redos = [];
    d.now = { ...d.now, ...change(d.now), revision: d.now.revision + 1 };
    return this.envelope(id);
  }
  private back(id: string, from: 'undos' | 'redos') {
    const d = this.docs.get(id)!;
    const to = from === 'undos' ? 'redos' : 'undos';
    const last = d[from].pop();
    if (!last) return this.envelope(id);
    d[to].push(d.now);
    d.now = { ...last, revision: d.now.revision + 1 };
    return this.envelope(id);
  }
  api(): Record<string, (...a: never[]) => Promise<unknown>> {
    const save = async <T>(run: () => T) => { await this.late('save'); const out = run(); return out; };
    const all = {
      getAnswer: async (_p: string, id: string) => { await this.late('open'); return this.envelope(id); },
      getProject: async () => { await this.late('open'); return this.project(); },
      listProjects: async () => [],
      getUnits: async () => { await this.late('units'); return { page: 1, lines: FIELDS.map((f) => ({ field_id: f.id, line: 0, script: 'en', units: WORDS, atoms: [] })), extents: [], ocr_pending: false }; },
      snap: async (_p: string, id: string, b: { rect: number[]; field_id: string | null }) => {
        const answer = this.docs.get(id)!.now;
        await this.late('snap');
        const [x0, y0, x1, y1] = b.rect;
        const field = answer.fields.find((f) => (b.field_id ? f.id === b.field_id : (y0 + y1) / 2 >= f.box[1] && (y0 + y1) / 2 <= f.box[3] && x1 > f.box[0] && x0 < f.box[2]));
        const words = field ? WORDS.filter((w) => (x0 === x1 ? x0 >= w[0] && x0 <= w[1] : Math.min(w[1], x1) - Math.max(w[0], x0) > 0.01)) : [];
        const base = { confidence: 'high', reasons: [], text_candidates: [], alternatives: [], units: [], existing_issue_ids: [] as string[] };
        if (!field || !words.length) return { ...base, question_id: field?.question_id ?? null, target: null };
        const span = { line: 0, x0: words[0][0], x1: words.at(-1)![1], underline_offset: null, chars: null, manual: true };
        return { ...base, question_id: field.question_id, target: { field_id: field.id, type: 'spans', mark: 'underline', spans: [span], text: 'word', text_source: 'ocr' },
          existing_issue_ids: answer.issues.filter((i) => i.target.field_id === field.id && i.target.spans.some((s) => Math.min(s.x1, span.x1) > Math.max(s.x0, span.x0))).map((i) => i.id) };
      },
      snapAdjust: async (_p: string, _id: string, b: { field_id: string; spans: object[] }) => {
        await this.late('snap');
        return { target: { field_id: b.field_id, type: 'spans', mark: 'underline', spans: b.spans.map((s) => ({ underline_offset: null, chars: null, manual: true, ...s })), text: 'word', text_source: 'ocr' } };
      },
      createIssue: (_p: string, id: string, r: number, b: Partial<Issue>) => save(() => this.edit(id, r, (a) => ({
        issues: [...a.issues, { extra_id: null, needs_position_check: false, legacy: {}, ...b, category: b.kind === '減点なし' ? '減点なし' : '途中から誤り', text: { ...text(), ...b.text } } as Issue],
      }))),
      patchIssue: (_p: string, id: string, r: number, issue: string, b: Partial<Issue>) => save(() => {
        if (!this.docs.get(id)!.now.issues.some((i) => i.id === issue)) throw new Error('指摘がない');
        return this.edit(id, r, (a) => ({ issues: a.issues.map((i) => (i.id === issue ? { ...i, ...b, text: { ...i.text, ...b.text } } : i)) }));
      }),
      deleteIssue: (_p: string, id: string, r: number, issue: string) => save(() => this.edit(id, r, (a) => ({ issues: a.issues.filter((i) => i.id !== issue) }))),
      putCorrect: (_p: string, id: string, r: number, b: { question_ids: string[]; on: boolean }) => save(() => {
        const now = this.docs.get(id)!.now.correct;
        const next = QUESTIONS.map((x) => x.id).filter((x) => (b.question_ids.includes(x) ? b.on : now.includes(x)));
        return next.join() === now.join() ? this.envelope(id) : this.edit(id, r, () => ({ correct: next }));
      }),
      putJudgements: (_p: string, id: string, r: number, b: { judgements: { item_id: string; result: string | null; points: number | null }[] }) => save(() => this.edit(id, r, (a) => ({
        judgements: [...a.judgements.filter((j) => !b.judgements.some((x) => x.item_id === j.item_id)), ...b.judgements.filter((j) => j.result).map((j) => ({ ...j, blank: false, legacy: {} }))] as Doc['judgements'],
      }))),
      putComments: (_p: string, id: string, r: number, b: { comments: { question_id: string; title: string; body: string }[] }) => save(() => this.edit(id, r, (a) => ({
        comments: [...a.comments.filter((c) => !b.comments.some((x) => x.question_id === c.question_id)), ...b.comments.map((c) => ({ ...c, legacy: {} }))],
      }))),
      putOverall: (_p: string, id: string, r: number, b: Doc['overall']) => save(() => this.edit(id, r, () => ({ overall: b }))),
      patchAnswer: (_p: string, id: string, r: number, b: object) => save(() => this.edit(id, r, () => b)),
      patchLayout: (_p: string, id: string, r: number, b: { edits: { question_id: string; box: number[] }[] }) => save(() => this.edit(id, r, (a) => ({
        fields: [...a.fields, ...b.edits.map((e, n) => ({ ...a.fields[0], id: `m${a.revision}-${n}`, question_id: e.question_id, box: e.box, confirmed: false, rows: [{ top: [e.box[1], 0], bottom: [e.box[3], 0], text: null }] }))] as Field[],
      }))),
      confirmLayout: (_p: string, id: string, r: number) => save(() => this.edit(id, r, (a) => ({ fields: a.fields.map((f) => ({ ...f, confirmed: true })) }))),
      discardField: (_p: string, id: string, _r: number, b: { field_id: string }) => save(() => {
        const d = this.docs.get(id)!;
        if (d.now.issues.some((i) => i.target.field_id === b.field_id)) return this.envelope(id);
        const drop = (a: Doc) => ({ ...a, fields: a.fields.filter((f) => f.id !== b.field_id) });
        d.now = { ...drop(d.now), revision: d.now.revision + 1 };
        return this.envelope(id);
      }),
      undo: (_p: string, id: string) => save(() => this.back(id, 'undos')),
      redo: (_p: string, id: string) => save(() => this.back(id, 'redos')),
      readQuestion: async () => [], listTemplates: async () => [],
    } as unknown as Record<string, (...a: unknown[]) => Promise<unknown>>;
    // 前の列の残りの要求は、いまの列の答案に触らせない
    return Object.fromEntries(Object.entries(all).map(([k, run]) => [k, async (...a: unknown[]) => {
      if (typeof a[0] === 'string' && a[0] !== this.pid) throw new Error('前の列の残り');
      return run(...a);
    }])) as never;
  }
}
export const server = new Server();
