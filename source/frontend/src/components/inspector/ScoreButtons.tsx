/**
 * 区分ごとの点の行。点を押すと、その行の区分（加点・一致では項目）も一緒に決まる。どれも deduction（失点）で送る。
 * ボタンと数字キーの数は、減点の設問では「引く点」、○×・加点の設問では「取れた点」（紙の得点欄のボタンと同じ。0＝0点）。どちらも下の pickNumber を通る。
 */
import { useRef, useState } from 'react';
import { create } from 'zustand';
import { keyOf, useCurrent, useStudio, withWaiting } from '../../store/studioStore';
import { useShown } from '../../lib/heldMarks';
import { assignmentOf, deductionLimit, markOf } from '../../lib/labels';
import { initialSection, rememberSection } from '../../lib/sectionMemory';
import { deductionFor, earnedWith, isBlank, printedPoints, settledItems } from '../../lib/paperScore';
import type { Answer, Assignment, Issue, IssueCategory, IssueKind, IssuePatch, Question, Score } from '../../types/contract';
import type { PendingIssue } from '../../store/studioStore';
import { Input, PointButton, cx } from '../../ui';

/* ---- 行 ---- */

export interface PointRow {
  id: string;
  label: string;
  /** 引ける点の上限 */
  max: number;
  /** 上限の点しか付けられない（一致の項目・白紙） */
  whole: boolean;
  itemId: string | null;
  sectionId: string | null;
}

export function pointRows(question: Question, answer: Answer, itemId: string | null, sectionId: string | null): PointRow[] {
  // 丸ごと白紙の設問は、サーバーが満点を引く
  if (isBlank(question, answer)) {
    return [{ id: 'blank', label: '白紙', max: question.max_points, whole: true, itemId: question.items[0]?.id ?? null, sectionId: null }];
  }
  if (question.method !== '減点') {
    return question.items.map((i) => ({
      id: i.id, label: i.label, max: i.points, whole: question.method === '一致', itemId: i.id, sectionId: null,
    }));
  }
  const item = question.items.find((i) => i.id === itemId);
  if (item) return [{ id: item.id, label: item.label, max: item.points, whole: false, itemId: item.id, sectionId }];
  if (question.sections.length) {
    return question.sections.map((s) => ({ id: s.id, label: s.name, max: s.max_points, whole: false, itemId: null, sectionId: s.id }));
  }
  return [{ id: 'all', label: '減点', max: question.max_points, whole: false, itemId: null, sectionId: null }];
}

/** 項目で点を付ける行は、名前が長いので上に置く */
const isItemRow = (row: PointRow) => !!row.itemId && row.id !== 'blank';

/* ---- 選んでいる行と、保存の状態の所に出す一言 ---- */

interface PointKeys {
  /** ↑↓ か行を押して選んだ行。指摘が変われば捨てる */
  chosen: { issueId: string; rowId: string } | null;
  notice: { issueId: string; text: string } | null;
}
export const usePointKeys = create<PointKeys>(() => ({ chosen: null, notice: null }));

export function notify(issueId: string, text: string | null) {
  if (!text && !usePointKeys.getState().notice) return;
  usePointKeys.setState({ notice: text ? { issueId, text } : null });
}

const LAST_KEY = 'tensaku_studio_last_section';
let lastRows: Record<string, string> | null = null;
/** 設問ごとの、直前に使った区分。答案を替えても、開き直しても引き継ぐ */
function lastUsed(): Record<string, string> {
  if (lastRows) return lastRows;
  try {
    lastRows = JSON.parse(localStorage.getItem(LAST_KEY) ?? '{}') as Record<string, string>;
  } catch {
    lastRows = {};
  }
  return lastRows;
}
const lastKey = (pid: string, answer: Answer, questionId: string) => `${pid}/${answer.assignment_id}/${questionId}`;

/* ---- 開いている指摘 ---- */

interface Open {
  pid: string;
  answer: Answer;
  assignment: Assignment;
  question: Question;
  pending: PendingIssue | null;
  issue: Issue | null;
  id: string;
  rows: PointRow[];
  row: PointRow | null;
}

/** 点がまだ決まっていない指摘は、区分もまだ決まっていない。白紙の欄で自動で入った点は、決まった点として見せる */
export const pointOf = (pending: PendingIssue | null, issue: Issue | null): number | null =>
  (pending ? (pending.chosen || pending.saving || pending.auto ? pending.deduction : null) : issue?.deduction ?? null);

/** ほかの指摘か判定で、点がもう決まっている項目。まだ保存していない物も数える */
function settledNow(pid: string, answer: Answer, question: Question, id: string): Map<string, number> {
  const s = useStudio.getState();
  const key = keyOf(pid, answer.id);
  const waiting = (s.unsavedDrafts[key] ?? []).flatMap((d) => (d.deduction === null ? [] : [{ id: d.id, item_id: d.item_id, deduction: d.deduction }]));
  return settledItems(question, answer, id, (itemId) => s.judgementDrafts[`${key}/${itemId}`], waiting);
}

/** いま数字キーで点が付く行 */
export function currentRow(pid: string, answer: Answer, question: Question, rows: PointRow[], id: string,
  now: { itemId: string | null; sectionId: string | null; decided: boolean; fieldId: string }): PointRow | null {
  const by = (rowId: string | null | undefined) => rows.find((r) => r.id === rowId);
  const { chosen } = usePointKeys.getState();
  if (chosen?.issueId === id && by(chosen.rowId)) return by(chosen.rowId)!;
  if (now.decided || question.method !== '減点') {
    const set = by(now.itemId) ?? by(now.sectionId);
    if (set) return set;
  }
  if (question.method !== '減点') {
    // まだ点の付いていない項目から
    const settled = settledNow(pid, answer, question, id);
    return rows.find((r) => !settled.has(r.itemId!)) ?? rows[0] ?? null;
  }
  const field = answer.fields.find((f) => f.id === now.fieldId);
  return by(lastUsed()[lastKey(pid, answer, question.id)]) ?? by(initialSection(pid, answer, question, field)) ?? rows[0] ?? null;
}

export function openFinding(): Open | null {
  const s = useStudio.getState();
  if (!s.project || !s.answerId) return null;
  const key = keyOf(s.project.id, s.answerId);
  const saved = s.envelopes[key]?.answer;
  const answer = saved && withWaiting(saved, s.unsavedDrafts[key]);
  const assignment = assignmentOf(s.project, answer);
  const pending = s.pending;
  const issue = pending ? null : answer?.issues.find((i) => i.id === s.selectedIssueId) ?? null;
  const base = pending ?? issue;
  const question = assignment?.questions.find((q) => q.id === base?.question_id);
  if (!answer || !assignment || !base || !question) return null;
  const rows = pointRows(question, answer, base.item_id, base.section_id);
  const row = currentRow(s.project.id, answer, question, rows, base.id, {
    itemId: base.item_id, sectionId: base.section_id, decided: pointOf(pending, issue) !== null, fieldId: base.target.field_id,
  });
  return { pid: s.project.id, answer, assignment, question, pending, issue, id: base.id, rows, row };
}

/** 行を選ぶだけ。点は変えない */
export function chooseRow(rowId: string) {
  const open = openFinding();
  if (!open) return;
  usePointKeys.setState({ chosen: { issueId: open.id, rowId }, notice: null });
  // 白紙の欄で自動で入る点は、選んだ行（区分・項目）の満点に合わせる
  const row = open.rows.find((r) => r.id === rowId);
  if (!open.pending?.auto || open.pending.chosen || !row || row.id === 'blank') return;
  const s = useStudio.getState();
  if (row.itemId) s.setItem(row.itemId);
  else if (row.sectionId) {
    if (open.pending.item_id) useStudio.setState({ pending: { ...open.pending, item_id: null } });
    s.setSection(row.sectionId);
  }
}

export function moveRow(delta: 1 | -1) {
  const open = openFinding();
  if (!open?.row || open.rows.length < 2) return;
  const at = open.rows.indexOf(open.row) + delta;
  chooseRow(open.rows[Math.max(0, Math.min(open.rows.length - 1, at))].id);
}

const askFocus = () =>
  useStudio.setState((s) => ({ focusRequest: { target: 'corrected', nonce: s.focusRequest.nonce + 1 } }));

/** ○×・加点の行を、取れた点で付けるか */
const isEarned = (q: Question) => q.method !== '減点';

/** ボタンか数字キーの数で点を付ける */
export function pickNumber(row: PointRow, n: number) {
  const open = openFinding();
  if (!open) return;
  const { answer, question, id } = open;
  const item = question.items.find((i) => i.id === row.itemId);
  if (!isEarned(question) || !item) { pickPoint(row, n); return; }
  if (row.id === 'blank') {
    if (n) notify(id, '白紙とみなしているので0点です');
    else pickPoint(row, row.max);
    return;
  }
  if (n > row.max) { notify(id, `${row.label}は${row.max}点までです`); return; }
  if (row.whole && n > 0 && n < row.max) { notify(id, `${row.label}は0点か${row.max}点です`); return; }
  const lost = deductionFor(question, item, answer, id, n);
  if (lost === null) notify(id, `ほかの指摘でも引いているので、${earnedWith(question, item, answer, id, 0)}点までです`);
  else pickPoint(row, lost);
}

/**
 * 数字キーで点を付ける。項目が2つ以上ある設問で、人が選んでいない行の、もう付いている点は書き換えない。
 * 何も選ばずに付くのは、まだ点のない項目か、この指摘で付けた項目だけ。
 */
export function pickByKey(n: number) {
  const open = openFinding();
  if (!open?.row) return;
  if (asksRow(open, n)) notify(open.id, `「${open.row.label}」はもう点が付いています。付ける行の点を押します`);
  else pickNumber(open.row, n);
}
export function asksRow({ pid, answer, question, pending, issue, id, rows, row }: Open, earned: number): boolean {
  if (!row?.itemId || !isEarned(question) || rows.length < 2 || issue || pending?.chosen || usePointKeys.getState().chosen?.issueId === id) return false;
  const now = settledNow(pid, answer, question, id).get(row.itemId);
  return now !== undefined && now !== earned;
}

/** 点を付ける。区分（項目）と失点を、1回でまとめて送る。上限を超える点は付けず、理由を出す */
export function pickPoint(row: PointRow, points: number) {
  const open = openFinding();
  if (!open) return;
  const { pid, answer, question, pending, issue, id } = open;
  const name = row.id === 'all' ? 'この設問' : row.label;
  if (points > row.max) {
    notify(id, `${name}は${row.max}点までです`);
    return;
  }
  if (row.whole && points > 0 && points !== row.max) {
    notify(id, `${name}で引く点は${row.max}点だけです`);
    return;
  }
  const s = useStudio.getState();
  s.unlockKeys();
  usePointKeys.setState({ chosen: null, notice: null });
  if (row.sectionId && !row.itemId) {
    const last = { ...lastUsed(), [lastKey(pid, answer, question.id)]: row.sectionId };
    lastRows = last;
    try {
      localStorage.setItem(LAST_KEY, JSON.stringify(last));
    } catch {
      /* 保存できなくても、開いている間は覚えている */
    }
    const field = answer.fields.find((f) => f.id === (pending ?? issue)!.target.field_id);
    if (field) rememberSection(pid, answer.assignment_id, question.id, field, row.sectionId);
  }

  if (pending) {
    useStudio.setState({ pending: { ...pending, item_id: row.itemId, section_id: row.sectionId } });
    if (row.id === 'blank') {
      // 丸ごと白紙は、項目の配点を超えて設問の満点を引く
      useStudio.setState((st) => (st.pending ? { pending: { ...st.pending, deduction: points } } : {}));
      s.createIssue();
      askFocus();
    } else if (points) s.chooseDeduction(points);
    else {
      s.chooseNoDeduction();
      askFocus();
    }
    return;
  }

  const patch: IssuePatch = {};
  if (row.itemId !== issue!.item_id) patch.item_id = row.itemId;
  if (!row.itemId && row.sectionId !== issue!.section_id) patch.section_id = row.sectionId;
  if (points === 0) {
    const category: IssueCategory = question.method === '減点' ? '減点なし' : '別解で正解';
    if (issue!.kind !== '減点なし') Object.assign(patch, { kind: '減点なし', category });
    if (issue!.deduction !== 0) patch.deduction = 0;
  } else {
    if (issue!.kind === '減点なし') Object.assign(patch, { kind: '通常', category: '途中から誤り' });
    if (issue!.deduction !== points) patch.deduction = points;
  }
  if (Object.keys(patch).length) void s.patchSelected(patch);
  askFocus();
}

/* ---- 数字キーを離すまで待つ ---- */

let held = false;
let waiting: (() => void) | null = null;
/** 数字を離すのを待って、文の欄へ移る所か */
export const focusHeld = () => held && !!waiting;
export const holdDigit = () => { held = true; };
export function releaseDigit() {
  held = false;
  const run = waiting;
  waiting = null;
  run?.();
}
/** 紙を押した。待っていた「文の欄へ移る」は、もうしない */
export const dropFocus = () => { waiting = null; };
/** 数字キーを押している間は待つ。すぐ欄へ移ると、その数字が欄に入ってしまう */
export function whenDigitReleased(run: () => void) {
  if (held) waiting = run;
  else run();
}

/* ---- 点の注意 ---- */

/** 減点の上限（区分・設問）に達していて、点を変えても小計が動かないときの理由 */
function capReason(question: Question, answer: Answer | null, score: Score | null, issueId: string, itemId: string | null, sectionId: string | null): string | null {
  if (question.method !== '減点' || !answer || !score) return null;
  const item = question.items.find((i) => i.id === itemId);
  const section = question.sections.find((s) => s.id === (item ? item.section_id : sectionId));
  const limit = section ? section.max_points : question.deduction_cap ?? question.max_points;
  const issue = answer.issues.find((i) => i.id === issueId);
  let taken = 0;
  let mine = 0;
  for (const entry of score.questions.find((q) => q.question_id === question.id)?.items ?? []) {
    const sectionOf = question.items.find((i) => i.id === entry.item_id)?.section_id
      ?? answer.issues.find((i) => i.extra_id === entry.item_id)?.section_id;
    if (section && sectionOf !== section.id) continue;
    const lost = Math.max(0, -entry.points);
    taken += lost;
    if (issue && (entry.item_id === issue.item_id || entry.item_id === issue.extra_id)) mine += lost;
  }
  const where = section ? `「${section.name}」` : 'この設問';
  if (taken - mine >= limit) return `${where}は、ほかの指摘だけで上限の${limit}点を引いています。この指摘の点を変えても、小計は変わりません。`;
  if (taken > limit) return `${where}で引けるのは${limit}点までです（指摘の合計は${taken}点）。`;
  return null;
}

/** 同じ項目をほかの指摘でも使っているときに添える一言 */
function sameItemNote(score: Score | null, others: Issue[]): string {
  const marks = others.map((o) => markOf(score, o) || '別の指摘');
  return `${[...new Set(marks)].join('・')}と同じ項目（点は二重に引きません）`;
}

const NOTE = { margin: '4px 0 0', fontSize: 12, lineHeight: '18px', color: 'var(--t3-muted-on-gray)' } as const;

/** ボタンで並べる点の数。これを超える点は「ほか」の欄に数で入れる */
const BUTTONS = 10;

export function ScoreButtons({ issueId, question, kind, deduction, itemId, sectionId, fieldId }: {
  issueId: string; question: Question; kind: IssueKind; deduction: number | null;
  itemId: string | null; sectionId: string | null; fieldId: string;
}) {
  const { project, answer: saved, score, key } = useCurrent();
  const drafts = useStudio((s) => s.unsavedDrafts[key]);
  const { score: shown } = useShown();
  usePointKeys((s) => s.chosen);
  const unlock = useStudio((s) => s.unlockKeys);
  const [typed, setTyped] = useState<Record<string, string>>({});
  /** Enter で決めた直後の、欄を離れる動きでは決め直さない */
  const entered = useRef(false);
  if (!saved || !project) return null;
  const answer = withWaiting(saved, drafts);

  const rows = pointRows(question, answer, itemId, sectionId);
  const decided = deduction !== null;
  const now = currentRow(project.id, answer, question, rows, issueId, { itemId, sectionId, decided, fieldId });
  const none = decided && kind === '減点なし';
  const isSet = (row: PointRow) => decided && !none && (rows.length === 1 || (row.itemId ? row.itemId === itemId : row.sectionId === sectionId));
  const item = question.items.find((i) => i.id === itemId);
  const reason = decided ? capReason(question, answer, score, issueId, itemId, sectionId) : null;
  const sharing = item ? answer.issues.filter((i) => i.item_id === item.id && i.id !== issueId) : [];

  const earning = isEarned(question);
  /** その行の、いま付いている数（引く点か、取れた点）。まだなら null */
  const setNumber = (row: PointRow): number | null => {
    if (!decided) return null;
    if (!earning) return isSet(row) ? deduction : null;
    if (row.id === 'blank') return 0;
    const own = question.items.find((i) => i.id === row.itemId);
    return own && own.id === itemId ? earnedWith(question, own, answer, issueId, deduction) : null;
  };
  /** 0（減点は、上の「減点なし」）から小さい順に 10 まで。10点を超える分は、その後ろに置く（取れた点は満点と「ほか」、減点は「ほか」）。配点が違っても、小さい点の場所は同じ */
  const numbers = (row: PointRow): number[] => {
    if (row.id === 'blank') return [earning ? 0 : row.max];
    if (!earning) return Array.from({ length: Math.min(BUTTONS, row.max) }, (_, i) => i + 1);
    if (row.whole) return [0, row.max];
    return [...Array.from({ length: Math.min(BUTTONS, row.max) + 1 }, (_, i) => i), ...(row.max > BUTTONS ? [row.max] : [])];
  };

  return (
    <div role="group" aria-label={earning ? '取れた点' : '点'} style={{ marginTop: 12 }}>
      {/* いちばん上に置く。配点で点のボタンの段の数が変わっても、場所が動かない */}
      {rows.length > 0 && !earning && (
        <div style={{ display: 'grid', gridTemplateColumns: isItemRow(rows[0]) ? '1fr' : '60px 1fr', gap: isItemRow(rows[0]) ? 0 : 8, marginTop: 6 }}>
          {!isItemRow(rows[0]) && <span />}
          <span><PointButton points={0} selected={none} disabled={rows[0].id === 'blank'} onClick={() => now && pickPoint(now, 0)} /></span>
        </div>
      )}
      {rows.map((row) => {
        const stacked = isItemRow(row);
        const points = numbers(row);
        const set = setNumber(row);
        const current = row === now && rows.length > 1;
        const over = set !== null && !points.includes(set) && !row.whole;
        return (
          <div key={row.id} style={{ display: 'grid', gridTemplateColumns: stacked ? '1fr' : '60px 1fr', alignItems: 'start', gap: stacked ? 0 : 8, marginTop: 6 }}>
            <button type="button" aria-pressed={rows.length > 1 ? current : undefined} title={row.label}
              onClick={() => { chooseRow(row.id); unlock(); }}
              style={{
                minHeight: stacked ? 0 : 28, padding: stacked ? '4px 0 6px' : 0, border: 0, background: 'none', textAlign: 'left', cursor: 'pointer', overflowWrap: 'anywhere',
                fontSize: 12, lineHeight: stacked ? '16px' : row.label.length > 5 ? '14px' : '28px',
                fontWeight: current ? 500 : 400, color: current ? 'var(--t3-ink)' : 'var(--t3-muted-on-gray)',
              }}>
              {row.label}
            </button>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
              {points.map((n) => (
                <PointButton key={n} points={n} label={earning ? `${n}` : row.id === 'blank' ? `＋0/${n}` : undefined} selected={set === n} aria-label={`${row.label} ${n}点${earning ? '' : '引く'}`}
                  onClick={() => pickNumber(row, n)} />
              ))}
              {!row.whole && row.max > BUTTONS && (
                <Input inputMode="numeric" aria-label={`${row.label}で${earning ? '取れた' : '引く'}ほかの点（${row.max}点まで）`} title={`${row.max}点まで`} placeholder="ほか"
                  className={cx('t3-num t3-other', over && 'is-on')} style={{ width: 56, height: 28, padding: '0 8px' }}
                  value={typed[row.id] ?? (over ? String(set) : '')}
                  onChange={(e) => setTyped({ ...typed, [row.id]: e.target.value.normalize('NFKC').replace(/\D/g, '') })}
                  onBlur={(e) => {
                    // Enter を押さずに欄を離れても、書いた数を捨てない。移った先の欄はそのままにする
                    const n = Number(typed[row.id]);
                    const to = e.relatedTarget as HTMLElement | null;
                    setTyped({});
                    if (entered.current) { entered.current = false; return; }
                    if (!(n > 0) || n === set) return;
                    pickNumber(row, n);
                    if (to) requestAnimationFrame(() => { if (to.isConnected) to.focus(); });
                  }}
                  onKeyDown={(e) => {
                    if (e.key !== 'Enter' || e.nativeEvent.isComposing || e.keyCode === 229) return;
                    e.preventDefault();
                    const n = Number(typed[row.id]);
                    // 上限を超えた数は点にならず欄に残るので、次に欄を離れた時に決め直せるようにする
                    if (n > 0) { entered.current = n <= row.max; pickNumber(row, n); }
                  }} />
              )}
            </div>
          </div>
        );
      })}
      {rows.length === 0 && <p style={NOTE}>この設問には基準の項目がありません。左の一覧の「…」から、設問と配点を直してください。</p>}
      {reason && <p role="status" style={NOTE}>{reason}</p>}
      {sharing.length > 0 && <p style={NOTE}>{sameItemNote(shown, sharing)}</p>}
      {question.method === '減点' && item && decided && !none && deduction !== item.points && deduction! <= deductionLimit(question, itemId, sectionId) && (
        <p style={NOTE}>基準では {'\u2212'}{item.points} です。{'\u2212'}{deduction} は裁量として記録します。</p>
      )}
    </div>
  );
}
