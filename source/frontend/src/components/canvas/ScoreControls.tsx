/** 設問の点を、紙の得点欄の所で付ける。減点の設問は「正しい」の ○ だけ（引く点は、指摘で付ける）。押すか、設問を選んで O / X のキー */
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { ChevronDown, Circle, X } from 'lucide-react';
import { create } from 'zustand';
import { hasContent, keyOf, useCurrent, useStudio, withWaiting, type PendingIssue } from '../../store/studioStore';
import { assignmentOf, questionName } from '../../lib/labels';
import { CONTROL_SIZE, isBlank, itemState, nextOpen, placeControls, questionPoints, toJudgement, type ItemState, type Placed } from '../../lib/paperScore';
import { isCorrect, unmarkedOf, useUnmarked } from '../../lib/unmarked';
import type { Answer, Question, RubricItem } from '../../types/contract';
import { JUMP_TO_QUESTION } from '../../lib/changedPlace';
import { Input, cx } from '../../ui';

/* ---- 付ける ---- */

function stateOf(q: Question, item: RubricItem): ItemState {
  const s = useStudio.getState();
  const key = keyOf(s.project!.id, s.answerId!);
  return itemState(q, item, withWaiting(s.envelopes[key].answer, s.unsavedDrafts[key]), s.judgementDrafts[`${key}/${item.id}`]);
}
function isOpen(q: Question): boolean {
  if (q.method !== '減点') return q.items.some((i) => stateOf(q, i).earned === null);
  const s = useStudio.getState();
  return unmarkedOf(s, s.project!.id, s.envelopes[keyOf(s.project!.id, s.answerId!)].answer, [q]).has(q.id);
}

/** 指摘（書きかけも）・白紙で、点がもう決まっている減点の設問。「正しい」は付けられない */
export const isDeducted = (q: Question, answer: Answer, drafts: PendingIssue[] | undefined) =>
  isBlank(q, answer) || answer.issues.some((i) => i.question_id === q.id) || !!drafts?.some((d) => d.question_id === q.id && hasContent(d));

/** 点を決める。指摘で決まっている項目は、その指摘を開く（点は指摘のほうで直す） */
export function judge(q: Question, item: RubricItem, earned: number | null) {
  const s = useStudio.getState();
  const now = stateOf(q, item);
  // この項目の点を、書きかけの指摘が決めている（まだ届いていないだけ）
  const draft = s.unsavedDrafts[keyOf(s.project!.id, s.answerId!)]?.find((d) => d.item_id === item.id && d.deduction !== null && hasContent(d));
  s.setActiveQuestion(q.id, false);
  if (draft) { s.openDraft(draft.id); return; }
  if (now.by === 'finding') { s.selectIssue(now.issueId!, false); return; }
  if (now.earned === earned) return;
  const next = toJudgement(item, earned);
  s.setJudgement(item.id, next.result, next.points);
}

/** 開いている項目の一覧。at は、キーで付ける項目（省くと、まだの1つ目） */
const useList = create<{ open: string | null; at: string | null }>(() => ({ open: null, at: null }));
export const closeList = () => useList.setState({ open: null, at: null });

function advance(from: Question, questions: Question[]) {
  const next = nextOpen(questions, from.id, isOpen);
  if (!next) return;
  useStudio.getState().setActiveQuestion(next.id);
  window.dispatchEvent(new CustomEvent(JUMP_TO_QUESTION, { detail: next.id }));
}

/** その項目に付けられる点か。○× は 0 か満点だけ */
const canEarn = (q: Question, item: RubricItem, n: number) => n === 0 || n === item.points || (q.method === '加点' && n < item.points);

/** O・X と、○×・加点の設問の数字（取れた点）のキー。いまの設問に付けて、まだの設問へ移る。項目が2つ以上なら、先に一覧を開く */
export function judgeByKey(mark: 'full' | number): boolean {
  const s = useStudio.getState();
  const answer = s.project && s.answerId ? s.envelopes[keyOf(s.project.id, s.answerId)]?.answer : undefined;
  const questions = assignmentOf(s.project, answer)?.questions ?? [];
  const q = questions.find((x) => x.id === s.activeQuestionId);
  if (q?.method === '減点') {
    if (mark !== 'full' || isDeducted(q, answer!, s.unsavedDrafts[keyOf(s.project!.id, s.answerId!)])) return false;
    s.markCorrect(q.id, true);
    advance(q, questions);
    return true;
  }
  if (!q || !q.items.length) return false;
  if (typeof mark === 'number' && !q.items.some((i) => canEarn(q, i, mark))) return false;
  if (q.items.length > 1) {
    window.dispatchEvent(new CustomEvent(JUMP_TO_QUESTION, { detail: q.id }));
    useList.setState({ open: q.id, at: null });
    return true;
  }
  const { by } = stateOf(q, q.items[0]);
  judge(q, q.items[0], mark === 'full' ? q.items[0].points : mark);
  if (by !== 'finding') advance(q, questions);
  return true;
}

/* ---- 部品 ---- */

const WHY = { finding: '点は指摘で決まっています。押すと、その指摘を開きます', blank: '白紙とみなしているので0点です。点を付けると直ります' };
const range = (max: number) => Array.from({ length: max + 1 }, (_, n) => n);

function Cell({ name, on, title, onPick, children }: {
  name: string; on: boolean; title: string; onPick: () => void; children: React.ReactNode;
}) {
  return (
    <button type="button" className={cx('t3-mark-cell', on && 'is-on')} aria-label={name} aria-pressed={on} title={title}
      onClick={(e) => {
        // マウスで押した後にフォーカスを残すと、次の Enter で取り消してしまう
        if (e.detail) e.currentTarget.blur();
        onPick();
      }}>{children}</button>
  );
}

/** 減点の設問の「正しい」。もう一度押すと「まだ」に戻る */
export function RightChoice({ question: q }: { question: Question }) {
  const { key, answer } = useCurrent();
  const on = useStudio((s) => !!answer && isCorrect(s, key, answer, q.id));
  return (
    <Cell name={`${questionName(q, q.id)} 正しい（${q.max_points}点）`} on={on} title="正しい　O"
      onPick={() => { const s = useStudio.getState(); s.setActiveQuestion(q.id, false); s.markCorrect(q.id, !on); }}><Circle aria-hidden /></Cell>
  );
}

/** 1つの項目の点を選ぶボタン。選んである物をもう一度押すと「まだ」に戻る */
export function ItemChoices({ question: q, item, name, only, onPicked }: {
  question: Question; item: RubricItem; name: string;
  /** 加点で、出す点をしぼる（省くと、10点まで全部並べ、超える時は0・満点・数の欄） */
  only?: number[]; onPicked?: () => void;
}) {
  const { answer, key } = useCurrent();
  const draft = useStudio((s) => s.judgementDrafts[`${key}/${item.id}`]);
  const [typed, setTyped] = useState<string | null>(null);
  if (!answer) return null;
  const { earned, by } = itemState(q, item, answer, draft);
  const pick = (n: number) => { judge(q, item, n === earned && by === 'judgement' ? null : n); onPicked?.(); };
  const cell = (n: number, face: React.ReactNode, said: string, hint = '') => (
    <Cell key={n} name={`${name} ${said}`} on={earned === n} onPick={() => pick(n)}
      title={by === 'finding' || by === 'blank' ? WHY[by] : `${said}${hint}`}>{face}</Cell>
  );
  if (q.method === '一致') {
    return <>{cell(item.points, <Circle aria-hidden />, `○（${item.points}点）`, '　O')}{cell(0, <X aria-hidden />, '×（0点）', '　X')}</>;
  }
  const many = item.points > 10;
  const write = () => {
    const n = typed ? Number(typed) : NaN;
    setTyped(null);
    if (n >= 0 && n <= item.points && n !== earned) { judge(q, item, n); onPicked?.(); }
  };
  return (
    <>
      {(only ?? (many ? [0, item.points] : range(item.points))).map((n) => cell(n, n, `${n}点`))}
      {many && !only && (
        <Input inputMode="numeric" className="t3-num" aria-label={`${name}の点（${item.points}点まで）`} placeholder="点"
          style={{ width: 52, height: 24, padding: '0 6px', fontSize: 12 }}
          value={typed ?? (earned && earned < item.points ? `${earned}` : '')}
          onChange={(e) => {
            const v = e.target.value.normalize('NFKC').replace(/\D/g, '');
            if (!v || Number(v) <= item.points) setTyped(v);
          }}
          onBlur={() => { if (typed) write(); else setTyped(null); }}
          onKeyDown={(e) => {
            if (e.key !== 'Enter' || e.nativeEvent.isComposing || e.keyCode === 229) return;
            e.preventDefault();
            write();
          }} />
      )}
    </>
  );
}

/** 項目の一覧。得点欄の下（入らなければ上）に開く。開いている間のキーはここが受ける */
function ItemList({ question: q, anchor }: { question: Question; anchor: HTMLElement }) {
  const box = useRef<HTMLDivElement>(null);
  const { assignment } = useCurrent();
  const at = useList((s) => s.at);
  useStudio((s) => s.envelopes);
  useStudio((s) => s.judgementDrafts);
  const now = q.items.find((i) => i.id === at) ?? q.items.find((i) => stateOf(q, i).earned === null) ?? q.items[0];

  useLayoutEffect(() => {
    const m = box.current!;
    const r = anchor.getBoundingClientRect();
    const below = r.bottom + 4;
    m.style.left = `${Math.max(8, Math.min(window.innerWidth - m.offsetWidth - 8, r.right - m.offsetWidth))}px`;
    m.style.top = `${Math.max(8, below + m.offsetHeight > window.innerHeight - 8 ? r.top - m.offsetHeight - 4 : below)}px`;
  });

  const picked = (byKey: boolean) => {
    if (isOpen(q)) { useList.setState({ at: null }); return; }
    closeList();
    if (byKey) advance(q, assignment?.questions ?? []);
  };
  /** 数の欄に書きかけの点があれば、決めてから閉じる */
  const leave = () => {
    const focus = document.activeElement;
    if (focus instanceof HTMLInputElement && box.current?.contains(focus)) focus.blur();
    closeList();
  };
  const keys = useRef<(e: KeyboardEvent) => void>(() => {});
  keys.current = (e) => {
    if (e.isComposing || e.keyCode === 229) return;
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); leave(); return; }
    // 数の欄で打っている字は、欄に渡す（画面全体のキーは、一覧が出ている間は効かない）
    if (e.target instanceof HTMLInputElement) return;
    e.stopPropagation();
    if (e.metaKey || e.ctrlKey || e.altKey || e.repeat) return;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const to = q.items.indexOf(now) + (e.key === 'ArrowDown' ? 1 : -1);
      useList.setState({ at: q.items[Math.max(0, Math.min(q.items.length - 1, to))].id });
      return;
    }
    const digit = /^(?:Digit|Numpad)([0-9])$/.exec(e.code);
    const earned = e.shiftKey ? null : e.code === 'KeyO' ? now.points : e.code === 'KeyX' ? 0 : digit ? Number(digit[1]) : null;
    if (earned !== null && canEarn(q, now, earned)) {
      e.preventDefault();
      const { by } = stateOf(q, now);
      judge(q, now, earned);
      if (by === 'finding') closeList();
      else picked(true);
    }
  };
  useEffect(() => {
    box.current?.focus({ preventScroll: true });
    const key = (e: KeyboardEvent) => keys.current(e);
    const outside = (e: PointerEvent) => {
      const t = e.target as Node;
      if (!box.current?.contains(t) && !anchor.contains(t)) leave();
    };
    window.addEventListener('keydown', key, true);
    window.addEventListener('pointerdown', outside, true);
    window.addEventListener('wheel', closeList, { passive: true });
    window.addEventListener('resize', closeList);
    return () => {
      window.removeEventListener('keydown', key, true);
      window.removeEventListener('pointerdown', outside, true);
      window.removeEventListener('wheel', closeList);
      window.removeEventListener('resize', closeList);
    };
  }, [anchor]);

  const title = questionName(q, q.id);
  return createPortal(
    <div ref={box} role="group" aria-label={`${title}の点`} tabIndex={-1} className="t3-menu t3-glass t3-scroll t3-item-list">
      {q.items.map((item) => (
        <div key={item.id} className={cx('t3-item-row', q.items.length > 1 && item === now && 'is-on')}>
          <span>{q.items.length > 1 ? item.label : title}<span className="t3-num">　{item.points}点</span></span>
          <span className="t3-item-cells"><ItemChoices question={q} item={item} name={q.items.length > 1 ? item.label : title} onPicked={() => picked(false)} /></span>
        </div>
      ))}
    </div>,
    document.body,
  );
}

/** 紙の設問を押した。右の一覧で押した時と同じに開く（紙は、見ている所から動かさない） */
export function selectOnPaper(id: string) {
  useStudio.getState().setActiveQuestion(id, false);
  useStudio.setState({ cardQuestionId: id, notesOpen: false });
}

const compact = (points: string) => points.replace(' / ', '/');

function Control({ at, printed }: { at: Placed; printed: boolean }) {
  const { score, answer, key } = useCurrent();
  const { question: q, kind } = at;
  const active = useStudio((s) => s.activeQuestionId === q.id);
  const listed = useList((s) => s.open === q.id);
  const drafts = useStudio((s) => s.judgementDrafts);
  const unmarked = useUnmarked();
  const opener = useRef<HTMLButtonElement>(null);
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  useEffect(() => { setAnchor(opener.current); }, [kind]);
  useEffect(() => () => { if (useList.getState().open === q.id) closeList(); }, [q.id]);
  if (!answer) return null;

  const name = questionName(q, q.id);
  const item = q.items[0];
  // 押した物は、サーバーの返事を待たずに出す
  const states = q.method === '減点' ? [] : q.items.map((i) => itemState(q, i, answer, drafts[`${key}/${i.id}`]));
  const text = unmarked.has(q.id) || states.some((s) => s.earned === null) ? 'まだ'
    : q.method !== '減点' && q.items.length === 1 ? `${states[0].earned} / ${q.max_points}` : questionPoints(score, q);
  const more = (face: string) => (
    <button ref={opener} type="button" className="t3-mark-more t3-num" aria-expanded={listed} aria-label={`${name}の点を選ぶ（いま ${text}）`} title="点を選ぶ"
      onClick={() => { useStudio.getState().setActiveQuestion(q.id, false); useList.setState(listed ? { open: null } : { open: q.id, at: null }); }}>
      {face}<ChevronDown aria-hidden />
    </button>
  );
  const now = <button type="button" className="t3-mark-now t3-num" title="この設問を開く"
    onClick={(e) => { if (e.detail) e.currentTarget.blur(); selectOnPaper(q.id); }}>{compact(text)}</button>;
  const { width, height } = CONTROL_SIZE[kind];
  return (
    <div role="group" aria-label={`${name}の点`} aria-current={active || undefined} data-score-control={q.id}
      className={cx('t3-mark t3-on-paper', `is-${kind}`, active && 'is-active', printed && !listed && text !== 'まだ' && 'is-printed')}
      style={{ left: at.left, top: at.top, width, height, transform: at.scale < 1 ? `scale(${at.scale})` : undefined }}>
      {kind === 'right' && <>{now}<RightChoice question={q} /></>}
      {(kind === 'marks' || kind === 'points') && <>{now}<ItemChoices question={q} item={item} name={name} /></>}
      {kind === 'short' && <>
        <ItemChoices question={q} item={item} name={name} only={[0]} />
        {more(states[0].earned === null ? 'まだ' : states[0].earned && states[0].earned < item.points ? `${states[0].earned}` : '点')}
        <ItemChoices question={q} item={item} name={name} only={[item.points]} />
      </>}
      {kind === 'list' && more(compact(text))}
      {listed && anchor && <ItemList question={q} anchor={anchor} />}
    </div>
  );
}

/** このページに置く分。紙の上に重ねる */
export function ScoreControls({ page, width, height, printed }: {
  page: number; width: number; height: number;
  /** 紙にもう点が刷られている設問。ボタンは、欄に乗せた時だけ出す */
  printed: (questionId: string) => boolean;
}) {
  const { answer, assignment, key } = useCurrent();
  const drafts = useStudio((s) => s.unsavedDrafts[key]);
  if (!answer || !assignment) return null;
  const questions = assignment.questions.filter((q) => q.method !== '減点' || !isDeducted(q, answer, drafts));
  return <>{placeControls(questions, answer.fields, width, height).filter((p) => p.page === page)
    .map((p) => <Control key={p.question.id} at={p} printed={printed(p.question.id)} />)}</>;
}

