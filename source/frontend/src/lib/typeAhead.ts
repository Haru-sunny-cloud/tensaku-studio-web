/**
 * 語をなぞってから、指摘の欄が出るまで（語の位置を尋ねている間）に打った物。
 * 初めの数字は点、ほかの字は文として、すぐ出す仮の欄で受け、できた指摘へそのまま入れる。
 * 字のほかのキーと、押した物は、欄が出るまで待たせる（inOrder.ts）。
 */
import { flushSync } from 'react-dom';
import { create } from 'zustand';
import { useStudio } from '../store/studioStore';
import { dropFocus, openFinding, pickByKey, pointOf, releaseDigit, whenDigitReleased } from '../components/inspector/ScoreButtons';
import { splitFinding } from './findingText';
import { holdOn, inOrder, waitingCount } from './inOrder';

interface Ahead {
  /** 初めに打った数字。まだなら null */
  point: string | null;
  /** 打った文。欄に入っていなければ null */
  text: string | null;
  /** 文を打ち始めた（消して空に戻しても） */
  wrote?: boolean;
  /** 文の欄が空のまま Enter を押した。枠の外の問いかけが出たら「指摘する」になる */
  enter?: boolean;
}

/** now: いま打つ物の行き先。待っていなければ null */
export const useAhead = create<{ now: Ahead | null }>(() => ({ now: null }));

let mine: Ahead | null = null;
/** いま語を合わせている、1つのなぞり */
let running: Ahead | null = null;
let composing = false;
let composed: (() => void) | null = null;

const show = () => useAhead.setState({ now: mine && { ...mine } });
const setMine = (a: Ahead | null) => { mine = a; show(); };

const area = () => document.querySelector<HTMLTextAreaElement>('[data-ahead] textarea');
export const writeAhead = (text: string) => { if (mine) { mine.text = text; mine.wrote = true; show(); } };
export function composeAhead(on: boolean) {
  composing = on;
  // 変換を決めた字が欄に入ってから移す
  if (!on) window.setTimeout(() => { if (!composing) { composed?.(); composed = null; } });
}

export const focusEnd = (el: HTMLTextAreaElement | HTMLInputElement | null) => {
  el?.focus({ preventScroll: true });
  el?.setSelectionRange(el.value.length, el.value.length);
};
/** 紙を押したら、カーソルは欄を離れる。待つ間に移った欄からも */
export function leaveField(answering = false) {
  dropFocus();
  const at = document.activeElement;
  if (at instanceof HTMLElement && at !== document.body && !(answering && at.closest('[data-ahead]'))) at.blur();
}

/** 仮の欄へ移る */
export function focusAhead() {
  if (!mine) return;
  if (mine.text === null) flushSync(() => { mine!.text = ''; show(); });
  focusEnd(area());
}

/** 空の欄で Enter を押した */
export const enterAhead = () => { if (mine) mine.enter = true; };

/** 仮の欄が、いま打つ物を受けるか。語を合わせている間は、後ろに待たせた操作があれば、その後の物なので受けない */
export const takesAhead = () => !!mine && (running === mine ? !waitingCount() : !!useStudio.getState().outside);

/** 欄の外で打った1字を受ける。take なら、点として使った（字は入れない） */
export function aheadChar(digit: string | null): 'take' | 'text' {
  if (digit !== null && mine!.point === null && mine!.text === null) {
    const a = mine!;
    a.point = digit;
    show();
    // 枠の外の問いかけが出ていれば、「指摘する」に居るまま。Enter で答えられる
    whenDigitReleased(() => { if (mine === a && !useStudio.getState().outside) focusAhead(); });
    return 'take';
  }
  releaseDigit();
  focusAhead();
  return 'text';
}

/** 行き先のない文は、入れずに、そう知らせる */
function drop(a: Ahead) {
  const text = `${a.point ?? ''}${a.text ? ` ${a.text}` : ''}`.trim();
  if (text) useStudio.getState().toast({ tone: 'info', message: `「${text.length > 20 ? `${text.slice(0, 20)}…` : text}」は、付ける指摘がないので入れていません` });
}

/** 移した文の、打ったままの形。空の行や四角の印も、欄が替わる間に落とさない */
let handed: { id: string; text: string } | null = null;
export const handedText = (id: string) => (handed?.id === id ? handed.text : null);

/** 数字を点にする。その設問で付けられない数なら false */
function pick(n: string): boolean {
  pickByKey(Number(n));
  const open = openFinding();
  return !!open && (open.pending ? !!open.pending.chosen : pointOf(null, open.issue) !== null);
}

/** できた指摘へ入れる */
function hand(a: Ahead) {
  const el = mine === a ? area() : null;
  const caret = el && document.activeElement === el ? [el.selectionStart, el.selectionEnd] : null;
  const typed = a.text ?? '';
  let text = typed;
  flushSync(() => {
    if (!useStudio.getState().pending) {
      drop(a);
      if (mine === a) setMine(null);
      return;
    }
    // 付けられない数の後の数字は、ゆっくり押した時と同じに、次の点とみなす
    let n = a.point;
    while (n !== null && !pick(n)) {
      n = a.enter ? null : /^[0-9]/.exec(text)?.[0] ?? null;
      if (n !== null) text = text.slice(1);
      else if (!text && !a.enter) caret?.splice(0);
    }
    // 点が付かない間の Enter は、文の欄へ進むだけ
    text = text.replace(/^\n+/, '');
    const open = openFinding();
    if (text && open) {
      const kind = open.pending?.kind ?? open.issue!.kind;
      handed = { id: open.id, text };
      useStudio.getState().setText(splitFinding(kind, text));
    }
    if (mine === a) setMine(null);
  });
  handed = null;
  if (!caret?.length) return;
  const to = document.querySelector<HTMLTextAreaElement>('[data-finding-form] #finding-text');
  to?.focus({ preventScroll: true });
  const cut = typed.length - text.length;
  to?.setSelectionRange(Math.max(0, caret[0] - cut), Math.max(0, caret[1] - cut));
}

/** なぞった所を指摘にする仕事を、順番どおりに行う。answering は、枠の外の問いかけへの答え（打ってある物を引き継ぐ） */
export function withAhead(work: () => Promise<unknown>, answering = false) {
  // 枠の外の問いかけに答えずに、次をなぞった。前の所に打った物を、次の所へ入れない
  if (mine && !answering && running !== mine) drop(mine);
  const ahead: Ahead = answering && mine ? mine : { point: null, text: null };
  setMine(ahead);
  inOrder(() => {
    leaveField(answering);
    const release = holdOn();
    running = ahead;
    void work().catch(() => undefined).then(() => settle(ahead)).finally(() => {
      if (running === ahead) running = null;
      release();
    });
  });
}

async function settle(a: Ahead) {
  if (mine === a && composing) await new Promise<void>((done) => { composed = done; });
  const s = useStudio.getState();
  if (s.outside) {
    // 枠の外なら、どの設問かの答えを待つ。もう次をなぞっていれば、答えは来ない
    if (mine !== a) drop(a);
    else if (a.enter) { a.enter = false; await s.pointOutside(); await settle(a); }
    return;
  }
  if (s.pending || s.selectedIssueId) { hand(a); return; }
  drop(a);
  if (mine === a) setMine(null);
}

useStudio.subscribe((s, prev) => {
  if (!mine || running === mine || (s.answerId === prev.answerId && !(prev.outside && !s.outside))) return;
  const a = mine;
  setMine(null);
  composed?.();
  composed = null;
  if (s.answerId !== prev.answerId) drop(a);
});
