/**
 * 欄に入る前に打った字の行き先。
 * 1. なぞってから指摘の欄が出るまで（語の位置を尋ねている間）に押した点と、続けて打った文を預かり、できた指摘へ順に入れる。
 * 2. 欄の外で文を続けて打った時、その中の字を近道キーとして働かせない。指摘を書いている間なら、その文の欄へ入れる。
 * 指摘を書いていない時は、近道キーだけの続き（N・O など）は、押した順に全部働かせる。短評の欄へは入れない（余計な字が紙に出るため）。
 */
import { flushSync } from 'react-dom';
import { create } from 'zustand';
import { keyOf, useStudio } from '../store/studioStore';
import { openFinding, pickByKey } from '../components/inspector/ScoreButtons';
import { joinFinding, splitFinding } from './findingText';

export interface Key { code: string; key: string; shift: boolean }

/** 近道キーを働かせる前に、文の続きが来ないかを待つ長さ（ミリ秒） */
const HOLD = 300;
/** この長さだけ手が止まるまでは、同じ文の続き */
const PAUSE = 1000;

const numberOf = (k: Key) => (k.shift ? null : /^(?:Digit|Numpad)([0-9])$/.exec(k.code)?.[1] ?? null);
const isShortcut = (k: Key) => k.key === '?' || /^Key[FHJKNOPUXZ]$/.test(k.code);
/** 続けて何度も押す操作どうし */
const REPEATED = [/^Key[JKN]$/, /^Key[OX]$/];
const goTogether = (a: Key, b: Key) => REPEATED.some((r) => r.test(a.code) && r.test(b.code));

let run: (k: Key) => void = () => {};
/** 近道キーの働き（shortcuts.ts）をつなぐ */
export const connectShortcuts = (f: (k: Key) => void) => { run = f; };

/* ---- 1. なぞってから欄が出るまで ---- */

interface Ahead {
  keys: Key[];
  /** 打った文。まだ打っていなければ null */
  text: string | null;
  /** 待つ間に閉じた。入れたら、その指摘から離れる */
  close: boolean;
}

/** now: いま打つ物の行き先。待っていなければ null */
export const useAhead = create<{ now: Ahead | null }>(() => ({ now: null }));
const show = (now: Ahead | null) => useAhead.setState({ now: now && { ...now } });
const filled = (a: Ahead | null) => !!a && (a.keys.length > 0 || !!a.text);

let mine: Ahead | null = null;
let latest: Ahead | null = null;
let working = 0;
let last: Promise<void> = Promise.resolve();
let composing = false;
let composed: (() => void) | null = null;

const setMine = (a: Ahead | null) => { mine = a; show(a); };
export const isAhead = () => !!mine;
export const pointAhead = (a: Ahead | null) => a?.keys.map(numberOf).find((n) => n !== null) ?? null;

const area = () => document.querySelector<HTMLTextAreaElement>('[data-ahead] textarea');
export function focusAhead() {
  if (mine && mine.text === null) flushSync(() => { mine!.text = ''; show(mine); });
  area()?.focus({ preventScroll: true });
}
export const writeAhead = (text: string) => { if (mine) { mine.text = text; show(mine); } };
export function composeAhead(on: boolean) {
  composing = on;
  // 変換を決めた字が欄に入ってから移す
  if (!on) window.setTimeout(() => { if (!composing) { composed?.(); composed = null; } });
}

/** 待つ間の1打を預かる。字は、すぐ出す仮の欄へそのまま入る（変換もそこで始まる）。預かったら true */
export function keepAhead(k: Key, repeat: boolean, prevent: () => void): boolean {
  if (!mine) return false;
  if (k.key === 'Backspace') { prevent(); mine.keys.pop(); show(mine); return true; }
  if (k.key.length !== 1) return false;
  if (repeat) { prevent(); return true; }
  const pointed = pointAhead(mine) !== null;
  if (!pointed && (numberOf(k) !== null || (!mine.keys.length && isShortcut(k)))) {
    prevent();
    mine.keys.push(k);
    show(mine);
    return true;
  }
  if (!pointed) {
    mine.text = mine.keys.map((x) => x.key).join('');
    mine.keys = [];
    flushSync(() => show(mine));
  }
  focusAhead();
  const el = area();
  el?.setSelectionRange(el.value.length, el.value.length);
  return true;
}

/** Esc・⌘Enter。打った分はできた指摘へ入れ、その指摘を閉じる */
export function closeAhead(): boolean {
  if (!filled(mine)) return false;
  if (working) mine!.close = true;
  setMine(null);
  return true;
}

const focusEnd = (el: HTMLTextAreaElement | HTMLInputElement | null) => {
  el?.focus({ preventScroll: true });
  el?.setSelectionRange(el.value.length, el.value.length);
};

function append(text: string) {
  const open = openFinding();
  if (!open) return;
  const s = useStudio.getState();
  const kind = open.pending?.kind ?? open.issue!.kind;
  const now = open.pending?.text ?? s.issueDrafts[`${keyOf(open.pid, open.answer.id)}/${open.id}`] ?? open.issue!.text;
  s.setText(splitFinding(kind, joinFinding(kind, now) + text));
}

function hand(a: Ahead) {
  const front = mine === a;
  const held = !!document.activeElement?.closest('[data-ahead]');
  if (front) flushSync(() => setMine(null));
  // 文まで打ってあれば、そこにある前の指摘には混ぜず、もう1つ作る
  if (a.text) useStudio.getState().keyGuard?.another?.();
  flushSync(() => {
    for (const k of a.keys) {
      const n = numberOf(k);
      const s = useStudio.getState();
      // 打ったばかりの1字は、まだ文の続きが来るかもしれない
      if (n === null) { if (a.keys.length === 1) hold(k); else run(k); }
      else if (!s.pending && s.keyGuard?.id === s.selectedIssueId) s.bumpKeyGuard();
      else pickByKey(Number(n));
    }
  });
  if (a.text) flushSync(() => append(a.text!));
  if (a.close) useStudio.getState().leaveFinding();
  else if (front && (held || a.text)) focusEnd(document.querySelector('#finding-text'));
}

async function settle(a: Ahead) {
  if (mine !== a && !filled(a)) return;
  // 枠の外なら、どの設問かの答えを待つ
  if (useStudio.getState().outside) return;
  if (mine === a && composing) await new Promise<void>((done) => { composed = done; });
  const s = useStudio.getState();
  if (s.pending || s.selectedIssueId) { hand(a); return; }
  // 指摘にならなかった。打った文は、次になぞるまで出しておく
  if (mine !== a || a.text) return;
  setMine(null);
  a.keys.filter((k) => numberOf(k) === null).forEach(hold);
}

/** なぞった所を指摘にする仕事。終わるまでに打った物を預かり、できた指摘へ入れる */
export function withAhead(work: () => Promise<void>): Promise<void> {
  // 前の所に打った物があれば、それが入るまで次を始めない
  const before = working && filled(latest) ? last : null;
  const a = !working && mine ? mine : { keys: [], text: null, close: false };
  latest = a;
  setMine(a);
  working++;
  last = (async () => {
    try {
      await before;
      await work();
    } finally {
      working--;
      await settle(a);
    }
  })();
  return last;
}

useStudio.subscribe((s, prev) => {
  if (!mine || (s.answerId === prev.answerId && !(prev.outside && !s.outside && !working))) return;
  setMine(null);
  composed?.();
  composed = null;
});

/* ---- 2. 欄の外で続けて打った字 ---- */

/** 待たせている字。押した順 */
let held: { k: Key; timer: number }[] = [];
let textUntil = 0;

/** 書いている指摘の文の欄。指摘を開いていなければ null */
function writingPlace(): HTMLTextAreaElement | null {
  const s = useStudio.getState();
  if (s.mode !== 'annotate') return null;
  const el = s.pending || s.selectedIssueId ? document.querySelector<HTMLTextAreaElement>('#finding-text') : null;
  return el && el.getClientRects().length ? el : null;
}

const drop = () => {
  const keys = held.map((h) => h.k);
  held.forEach((h) => window.clearTimeout(h.timer));
  held = [];
  return keys;
};
/** 1字ずつ、押してから HOLD だけ待って働かせる。続けて押しても、最後の字までまとめて待たせない */
const hold = (k: Key) => {
  const mine = { k, timer: 0 };
  mine.timer = window.setTimeout(() => {
    held = held.filter((h) => h !== mine);
    if (isShortcut(k)) run(k);
  }, isShortcut(k) ? HOLD : PAUSE);
  held.push(mine);
};
/** 待たせている近道キーを、いま働かせる。次の操作（Enter・⌥↓・⌘Z・クリックなど）より先に済ませないと、替わった先の設問や答案に効いてしまう */
export function flushShortcut() {
  drop().filter(isShortcut).forEach(run);
}
export const dropShortcut = () => { drop(); };
/** 閉じるキー（Esc・⌘Enter）を押した。前に押した近道キーを先に働かせ、次の字からは文の続きとみなさない */
export function endStray() {
  flushShortcut();
  textUntil = 0;
}

/** 欄の外の1打。文の続きなら欄へ送り、近道キーなら、続きが来ないと分かってから働かせる。受けたら true */
export function strayKey(k: Key, repeat: boolean, prevent: () => void): boolean {
  const now = performance.now();
  const inText = now < textUntil;
  if (k.key === 'Backspace' || k.key === 'Delete') {
    if (!drop().length && !inText) return false;
    prevent();
    return true;
  }
  if (k.key.length !== 1) { flushShortcut(); return false; }
  if (numberOf(k) !== null && !inText && held.every((h) => isShortcut(h.k))) { flushShortcut(); return false; }
  if (repeat && !goTogether(k, k)) { prevent(); return true; }

  const place = writingPlace();
  const apart = held.some((h) => !goTogether(h.k, k));
  // 指摘を書いていなければ、近道キーどうしの続きは文ではない
  if (inText || (apart && (place || !isShortcut(k) || !held.every((h) => isShortcut(h.k))))) {
    const before = drop().map((b) => b.key).join('');
    textUntil = now + PAUSE;
    if (!place) { prevent(); return true; }
    focusEnd(place);
    if (before) {
      place.setRangeText(before, place.value.length, place.value.length, 'end');
      place.dispatchEvent(new Event('input', { bubbles: true }));
    }
    return true;       // この字は、移った先の欄に入る
  }
  prevent();
  if (!apart) flushShortcut();
  // 設問も講評も開いていない時の、続けて押す操作は待たせない
  const { cardQuestionId, notesOpen } = useStudio.getState();
  if (!place && !held.length && !cardQuestionId && !notesOpen && goTogether(k, k)) run(k);
  else hold(k);
  return true;
}
