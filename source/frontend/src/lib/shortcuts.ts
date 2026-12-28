/**
 * 画面全体のキー。拡大（⌘＋ ⌘− ⌘0 ⌘9）・ページ送り（[ ]）・Space は、紙の側（pdfViewport.ts）が先に受ける。
 * 1字のキーの行き先は、押した時の画面だけで決まる（速さでは変えない。docs/design_uiux.md 3.5）:
 * 1. カーソルのある欄があれば、その欄。
 * 2. 書いている指摘があれば、点がまだの間の数字は点、ほかの字は指摘の文。
 * 3. どちらもなければ、近道キー。近道でない字は文とみて、続く字も働かせず、入っていないことを知らせる。
 * 返事を待つ操作の間に押したキーは、それが済んでから、押した順に働く（inOrder.ts）。
 * 指摘から離れるのは、どのキーも leaveFinding を通る。
 */
import { useEffect } from 'react';
import { flushSync } from 'react-dom';
import { keyOf, useStudio } from '../store/studioStore';
import { clamp } from './geometry';
import { joinFinding } from './findingText';
import { focusField } from './focusCheck';
import type { Box } from '../types/contract';
import { isHoldingInput } from './holdingInput';
import { dropFocus, focusHeld, holdDigit, moveRow, notify, openFinding, pickByKey, pointOf, releaseDigit } from '../components/inspector/ScoreButtons';
import { closeList, judgeByKey } from '../components/canvas/ScoreControls';
import { ZOOM_WRITING } from '../components/FloatingScoreCard';
import { JUMP_TO_QUESTION } from './changedPlace';
import { inOrder, isBusy, waitingCount, whenGivenUp } from './inOrder';
import { aheadChar, enterAhead, focusAhead, focusEnd, leaveField, takesAhead } from './typeAhead';

/** 矢印キーの微調整はまとめて1回で送る */
let nudge: { id: string; box: Box; timer: number } | null = null;

function nudgeField(dx: number, dy: number, big: boolean) {
  const s = useStudio.getState();
  if (!s.project || !s.answerId || !s.selectedFieldId) return;
  const answer = s.envelopes[keyOf(s.project.id, s.answerId)]?.answer;
  const field = answer?.fields.find((f) => f.id === s.selectedFieldId);
  if (!answer || !field) return;
  const step = big ? 5 : 0.5;
  const base = nudge?.id === field.id ? nudge.box : field.box;
  const w = base[2] - base[0];
  const h = base[3] - base[1];
  const x = clamp(base[0] + (dx * step) / answer.page_width_pt, 0, 1 - w);
  const y = clamp(base[1] + (dy * step) / answer.page_height_pt, 0, 1 - h);
  if (nudge) window.clearTimeout(nudge.timer);
  const next = {
    id: field.id,
    box: [x, y, x + w, y + h] as Box,
    timer: window.setTimeout(() => {
      void useStudio.getState().editLayout([{ id: next.id, action: 'move', snap: false, box: next.box }])
        .finally(() => { if (nudge === next) nudge = null; });
    }, 300),
  };
  nudge = next;
}

const isTyping = (el: EventTarget | null) =>
  el instanceof HTMLElement &&
  (el.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName));

const within = (el: EventTarget | null, selector: string) => el instanceof Element && !!el.closest(selector);

/** 指摘のカードが、いま見えているか。見えない指摘はキーで変えない */
const isCardShown = () => !!document.querySelector('[data-finding-form]')?.getClientRects().length;

/** 操作として使ったまま、まだ離していないキー。押しっぱなしの繰り返しが、後から移った欄に入ったり、2度働いたりしないようにする */
const used = new Set<string>();
/** 押しっぱなしで続けて動くキー */
const RUNS = /^(?:Key[JKN]|Arrow\w+)$/;

function keyUp(code: string) {
  if (used.delete(code) && ![...used].some((c) => /^(?:Digit|Numpad)/.test(c))) releaseDigit();
}

const isWriting = () => {
  const s = useStudio.getState();
  return (!!s.pending || !!s.selectedIssueId) && s.mode === 'annotate' && isCardShown();
};
/** 開いて見ているだけの指摘か。点を押すか、文を書き始めるまでは、1字のキーで変えない */
const isViewing = () => {
  const { pending, selectedIssueId, keyGuard } = useStudio.getState();
  const id = pending?.id ?? selectedIssueId;
  return !!id && keyGuard?.id === id;
};
/** 書いている指摘があり、字がその文に入るか。紙の側（pdfViewport.ts）も見る */
/** 押した Space が、文の空白になるかもしれないか（先に打った字が、まだ欄に入っていない）。紙をつかむのは、そうでない時だけ */
export const spaceWaits = () => waitingCount() > 0 || focusHeld();
export const takesText = () => takesAhead() || (isWriting() && !isViewing());

/* ---- 行き先のない字 ---- */

const STRAY = '文を書く欄が開いていないので、打った字は入れていません';
/** この知らせが出ている間は、続く字も文とみて、働かせない */
const strayShown = () => useStudio.getState().toasts.find((t) => t.message === STRAY);
function tellStray() {
  const old = strayShown();
  if (old) useStudio.getState().dismissToast(old.id);
  useStudio.getState().toast({ tone: 'info', message: STRAY });
}
function endStray(): boolean {
  const old = strayShown();
  if (old) useStudio.getState().dismissToast(old.id);
  return !!old;
}

/* ---- 1字の近道キー ---- */

const isShortcut = (e: KeyboardEvent) => e.key === '?' || /^Key[FJKNOPXZ]$/.test(e.code);

function press({ code, key, shiftKey: shift }: KeyboardEvent) {
  const s = useStudio.getState();
  if (key === '?') { s.setModal('help'); return; }
  // 指摘のカードのボタンにいるときは、指摘の行き来だけ
  if (within(document.activeElement, '[data-finding-form]') && !/^Key[JK]$/.test(code)) return;
  // 配列（US / JIS）に左右されないよう、押した字で判定する
  switch (code) {
    case 'KeyZ': if (!shift) window.dispatchEvent(new Event(ZOOM_WRITING)); break;
    // 指摘を開いている間は付けない（いまの設問と、開いている指摘を取り違えないため）
    case 'KeyO':
    case 'KeyX': if (!shift && !s.selectedIssueId && s.mode === 'annotate') judgeByKey(code === 'KeyO' ? 'full' : 0); break;
    case 'KeyP': s.toggleInk(); break;
    case 'KeyF': s.setMode(s.mode === 'adjust' ? 'annotate' : 'adjust'); break;
    case 'KeyJ':
    case 'KeyK': s.stepIssue(code === 'KeyJ' ? 1 : -1); break;
    case 'KeyN': {
      s.stepQuestion(shift ? -1 : 1);
      const id = useStudio.getState().activeQuestionId;
      if (id) window.dispatchEvent(new CustomEvent(JUMP_TO_QUESTION, { detail: id }));
      break;
    }
  }
}

/* ---- 待たせた物を、後から働かせる ---- */

const replayed = new WeakSet<Event>();
/** 待たせたキーは、もう離してあるかもしれないので、押したままとはみなさない */
const use = (e: KeyboardEvent) => { if (!replayed.has(e)) used.add(e.code); };

function clickNow(target: Element, init: MouseEventInit = {}) {
  const again = new MouseEvent('click', { bubbles: true, cancelable: true, ...init });
  replayed.add(again);
  flushSync(() => target.dispatchEvent(again));
}

/** 待たせたキーを、いまの画面で押したことにする。欄にいれば、ブラウザの代わりに字を入れる */
function replay(e: KeyboardEvent) {
  const { key, code, shiftKey, altKey, metaKey, ctrlKey } = e;
  const again = new KeyboardEvent('keydown', { key, code, shiftKey, altKey, metaKey, ctrlKey, bubbles: true, cancelable: true });
  replayed.add(again);
  let go = true;
  flushSync(() => {});      // 前の操作の描き直しを済ませ、カーソルの行き先を決める
  if (code === 'Space' && !isTyping(document.activeElement)) return;      // もう離した Space で、紙はつかまない
  flushSync(() => { go = (document.activeElement ?? document.body).dispatchEvent(again); });
  if (!go) return;
  const at = document.activeElement;
  if (editsField(e)) { if (isTyping(at)) editNow(e); return; }
  if (altKey || metaKey || ctrlKey) return;
  if (at instanceof HTMLButtonElement) {
    if (key === 'Enter' || key === ' ') clickNow(at);
    return;
  }
  if (!(at instanceof HTMLTextAreaElement || at instanceof HTMLInputElement)) return;
  flushSync(() => {
    if (key.length === 1) insert(at, key);
    else if (key === 'Enter' && at instanceof HTMLTextAreaElement) insert(at, '\n');
    else if (key === 'Backspace') insert(at, null);
  });
}

/** 欄の中でカーソルを動かすキーと、⌘A・C・V・X。ブラウザに任せる */
const editsField = (e: KeyboardEvent) => (e.metaKey || e.ctrlKey ? /^Key[ACVX]$/.test(e.code) && !e.altKey : false)
  || /^(?:ArrowLeft|ArrowRight|Home|End)$/.test(e.key) || (/^Arrow/.test(e.key) && !e.altKey);

/** 待たせたそのキーを、ブラウザの代わりに行う。貼り付けは代わりに行えないので、そう知らせる */
function editNow({ key, code, shiftKey, altKey, metaKey, ctrlKey }: KeyboardEvent) {
  if (code === 'KeyV') useStudio.getState().toast({ tone: 'info', message: '貼り付けが間に合いませんでした。もう一度貼り付けてください' });
  else if (code === 'KeyA') (document.activeElement as HTMLTextAreaElement).select?.();
  else if (/^Key/.test(code)) document.execCommand?.(code === 'KeyC' ? 'copy' : 'cut');
  else {
    const upDown = /Up|Down/.test(key);
    window.getSelection()?.modify?.(shiftKey ? 'extend' : 'move', /Left|Up|Home/.test(key) ? 'backward' : 'forward',
      metaKey || /Home|End/.test(key) ? (upDown ? 'documentboundary' : 'lineboundary') : upDown ? 'line' : altKey || ctrlKey ? 'word' : 'character');
  }
}

/** 欄のカーソルの所に入れる（null は1字消す）。ブラウザの編集として入れ、欄の中の ⌘Z で戻せるようにする */
function insert(at: HTMLTextAreaElement | HTMLInputElement, text: string | null) {
  if (document.execCommand?.(text === null ? 'delete' : 'insertText', false, text ?? undefined)) return;
  const [from, to] = [at.selectionStart ?? at.value.length, at.selectionEnd ?? at.value.length];
  const start = text === null && from === to ? Math.max(0, from - 1) : from;
  const value = at.value.slice(0, start) + (text ?? '') + at.value.slice(to);
  if (value === at.value) return;
  // React は、欄の value への代入を見張っている。元の setter で入れないと、変わったと気づかない
  Object.getOwnPropertyDescriptor(Object.getPrototypeOf(at), 'value')!.set!.call(at, value);
  at.setSelectionRange(start + (text ?? '').length, start + (text ?? '').length);
  at.dispatchEvent(new Event('input', { bubbles: true }));
}

const MODIFIERS = ['Shift', 'Alt', 'Meta', 'Control', 'CapsLock', 'Fn'];
const digitOf = (e: KeyboardEvent) => (e.shiftKey ? null : /^(?:Digit|Numpad)([0-9])$/.exec(e.code)?.[1] ?? null);

/** 前の操作が済むのを待つ間のキー。true なら、ここで受けた */
function whileBusy(e: KeyboardEvent): boolean {
  if (!isBusy()) return false;
  const ahead = within(document.activeElement, '[data-ahead]');
  const plain = !e.metaKey && !e.ctrlKey && !e.altKey;
  if (e.code === 'Space' && !isTyping(document.activeElement) && !spaceWaits()) return false;      // 紙をつかむ
  const leaves = e.key === 'Escape' || (e.key === 'Enter' && !plain);
  // カーソルのある欄で打つ字は、その欄の物。仮の欄での ⌥↑↓ は、点が付いて文の欄に居るかで行き先が変わるので待つ
  const steps = ahead && e.altKey && e.key.startsWith('Arrow');
  if (isTyping(document.activeElement) && !leaves && !steps && !waitingCount()) return true;
  if (e.repeat) { e.preventDefault(); return true; }
  // 貼り付けと、点の数字を離す前に押した欄の中のキー。移った先の仮の欄で、ブラウザが行う
  if (takesAhead() && !waitingCount() && editsField(e) && (focusHeld() || e.code === 'KeyV')) {
    releaseDigit();
    focusAhead();
    return true;
  }
  // 先に待っている操作があれば、その後に並ぶ
  if (takesAhead() && !waitingCount() && plain && (e.key.length === 1 || (focusHeld() && ['Enter', 'Backspace'].includes(e.key)))) {
    takeAhead(e);
    return true;
  }
  e.preventDefault();
  e.stopImmediatePropagation();
  used.add(e.code);
  if (leaves && ahead && !waitingCount()) (document.activeElement as HTMLElement).blur();
  inOrder(() => replay(e));
  return true;
}

/** なぞってから欄が出るまでの1打。字は、移った先の仮の欄にブラウザが入れる */
function takeAhead(e: KeyboardEvent) {
  if (e.key.length !== 1) {      // 点のすぐ後の Enter・Backspace。空の欄では何も起きない
    e.preventDefault();
    if (e.key === 'Enter') enterAhead();
    releaseDigit();
    return;
  }
  const digit = digitOf(e);
  if (digit !== null) holdDigit();
  if (aheadChar(digit) === 'text') return;
  e.preventDefault();
  use(e);
  if (replayed.has(e)) releaseDigit();
}

/** 押したボタンへカーソルが移るか。Safari では移らない */
const MOVES = navigator.vendor !== 'Apple Computer, Inc.';
const FIELD = 'textarea, input, select';

/** 押した物を、前の操作が済んでから押したことにする */
function clickInOrder(e: MouseEvent) {
  if (!isBusy() || replayed.has(e) || within(e.target, '[data-ahead]')) return;
  e.preventDefault();
  e.stopImmediatePropagation();
  const target = e.target as Element;
  const name = target.closest('button')?.getAttribute('aria-label');
  inOrder(() => {
    flushSync(() => {});
    // 描き直しで別の物に替わっていたら、同じ名前の物を押す
    const to = target.isConnected ? target : name ? document.querySelector(`button[aria-label="${CSS.escape(name)}"]`) : null;
    if (!to) useStudio.getState().toast({ tone: 'info', message: '画面が変わったので、押した物は働いていません' });
    else clickNow(to, { detail: e.detail, metaKey: e.metaKey, shiftKey: e.shiftKey, altKey: e.altKey, ctrlKey: e.ctrlKey });
  });
}
/** カーソルも、前の操作が済んでから移る。先に移ると、待っているキーがそこで働いてしまう */
function focusInOrder(e: MouseEvent) {
  if (!isBusy() || within(e.target, '[data-ahead]')) return;
  e.preventDefault();
  const target = e.target as Element;
  inOrder(() => {
    leaveField();
    const to = target.closest<HTMLElement>(MOVES ? `button, ${FIELD}` : FIELD);
    if (to?.isConnected) to.focus({ preventScroll: true });
  });
}

export function useShortcuts() {
  useEffect(() => {
    /** ほかの部品より先に見る分 */
    const first = (e: KeyboardEvent) => {
      if (replayed.has(e) || (e.defaultPrevented && !isTyping(document.activeElement)) || e.isComposing || e.keyCode === 229 || e.key === 'Process' || MODIFIERS.includes(e.key)) return;
      if (e.repeat && used.has(e.code) && (isTyping(document.activeElement) || !RUNS.test(e.code))) {
        e.preventDefault();
        e.stopImmediatePropagation();
        return;
      }
      if (whileBusy(e)) return;
      // 点の数字を離す前に、次のキーを押した。先に文の欄へ移り、そこで押したことにする
      if (focusHeld() && !e.repeat) {
        releaseDigit();
        if (editsField(e)) return;
        e.preventDefault();
        e.stopImmediatePropagation();
        used.add(e.code);
        replay(e);
      }
    };

    const onKey = (e: KeyboardEvent) => {
      // 日本語の変換中は、確定と取り消しだけに使う
      if (e.isComposing || e.keyCode === 229 || e.key === 'Process' || MODIFIERS.includes(e.key)) return;
      const typing = isTyping(e.target) || isTyping(document.activeElement);
      if (isBusy() && !replayed.has(e)) return;
      onStroke(e, typing);
      // 操作として使った。離すまでの繰り返しを見分ける
      if (e.defaultPrevented) use(e);
    };

    const onStroke = (e: KeyboardEvent, typing: boolean) => {
      const s = useStudio.getState();
      const mod = e.metaKey || e.ctrlKey;
      const char = e.key.length === 1 && !mod && !e.altKey;

      if (s.modal) {
        if (e.key === 'Escape' && !isHoldingInput()) s.setModal(null);
        return;
      }
      // 削除の確認など、店の外で開いたダイアログや、メニューがある間は効かせない
      if (document.querySelector('[role="dialog"], .t3-menu')) return;

      if (mod && e.code === 'KeyB' && !e.altKey && !e.shiftKey) {
        e.preventDefault();
        s.toggleSidebar();
        return;
      }
      // ホームでは、サイドバーの開閉と使い方だけ
      if (!s.answerId) {
        if (e.key === '?' && !typing) { e.preventDefault(); s.setModal('help'); }
        return;
      }

      if (mod && e.key === 'Enter') {
        e.preventDefault();
        endStray();
        if (typing) (document.activeElement as HTMLElement).blur();
        s.dismissOutside();
        s.leaveFinding();
        return;
      }
      if (e.key === 'Escape') {
        e.preventDefault();
        if (endStray()) return;
        if (s.outside) s.dismissOutside();
        else if (typing) {
          // 指摘・講評の欄で書いている時は、1回で閉じる。欄を離れる時に決まる物（「ほか」の点・対象の語句）は、先に決める
          const at = document.activeElement as HTMLElement | null;
          const inFinding = within(at, '[data-finding-form]');
          const inNotes = within(at, '[data-notes-form]');
          at?.blur();
          if (inFinding) useStudio.getState().leaveFinding();
          else if (inNotes) useStudio.getState().openNotes(false);
        }
        else if (s.creatingField) s.setCreatingField(null);
        else if (s.retargetId) s.setRetarget(null);
        else if (s.pending || s.selectedIssueId) s.leaveFinding();
        else if (s.selectedFieldId) s.selectField(null);
        else if (s.mode === 'adjust') s.setMode('annotate');
        else if (s.notesOpen) s.openNotes(false);
        else if (s.cardQuestionId) s.openQuestion(null);
        else if (s.inkHidden) s.toggleInk(false);
        else if (s.focus) s.toggleFocus(false);
        return;
      }
      if (typing) return;

      if (mod && e.code === 'KeyZ') {
        e.preventDefault();
        endStray();
        if (e.shiftKey) s.redo();
        else s.undo();
        return;
      }
      if (mod && e.code === 'KeyV' && takesText()) {      // 貼り付けは、移った先の欄に入る
        if (takesAhead()) aheadChar(null);
        else focusEnd(textPlace());
        return;
      }
      if (mod) return;

      if (e.altKey && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
        e.preventDefault();
        endStray();
        s.stepAnswer(e.key === 'ArrowDown' ? 1 : -1);
        return;
      }
      if (e.altKey) return;

      // 枠の外の問いかけに答える前に打った物も、できる指摘の物
      if (char && takesAhead()) { takeAhead(e); return; }

      const digit = digitOf(e);
      const writing = isWriting();

      if (writing && !isViewing() && char) {
        const place = textPlace();
        if (digit !== null) { pickOpen(e, digit); return; }
        // 字は、移った先の欄にブラウザが入れる
        if (place) focusEnd(place);
        else { e.preventDefault(); tellStray(); }
        return;
      }

      // 文とみた字が続いている
      if (strayShown()) {
        if (char || ['Enter', 'Backspace', 'Delete'].includes(e.key)) {
          e.preventDefault();
          tellStray();
          return;
        }
        endStray();
      }

      if (digit !== null) {
        if (e.repeat) return;
        if (writing && s.keyGuard?.stepped) { pickOpen(e, digit); return; }
        if (writing) { e.preventDefault(); s.bumpKeyGuard(); return; }
        // 何も書いていない時は、○×・加点の設問の点
        if (s.mode === 'annotate' && !s.pending && !s.selectedIssueId && judgeByKey(Number(digit))) e.preventDefault();
        return;
      }
      if (char && e.key !== ' ') {
        e.preventDefault();
        if (isShortcut(e)) press(e);
        else if (s.mode === 'annotate') tellStray();
        return;
      }

      if (s.mode === 'adjust' && s.selectedFieldId && e.key.startsWith('Arrow')) {
        e.preventDefault();
        nudgeField(e.key === 'ArrowLeft' ? -1 : e.key === 'ArrowRight' ? 1 : 0,
          e.key === 'ArrowUp' ? -1 : e.key === 'ArrowDown' ? 1 : 0, e.shiftKey);
        return;
      }
      if (e.key === 'Tab' && s.pending?.snap.alternatives.length) {
        if (e.target === document.body) {
          e.preventDefault();
          s.cycleAlternative();
        }
        return;
      }

      // Enter は文を書く所へ: 指摘を開いていればその文、閉じた後はその設問の短評。ボタンの上では、ボタンを押す
      if (e.key === 'Enter' && !e.repeat && e.target === document.body) {
        if (writing) {
          e.preventDefault();
          focusEnd(textPlace());
        } else if (s.cardQuestionId && !s.notesOpen && !s.outside && !s.pending && !s.selectedIssueId) {
          e.preventDefault();
          // 解答解説の上に1行だけ出している時は、ここで開く
          s.openQuestion(s.cardQuestionId);
          focusField(`comment-body-${s.cardQuestionId}`);
        }
        return;
      }

      if (writing && !e.shiftKey && (e.key === 'ArrowUp' || e.key === 'ArrowDown')) {
        // 下線の両端の丸や、選ぶ欄の上では、そちらの動きに任せる
        if (within(e.target, '[role="slider"], [role="combobox"]')) return;
        e.preventDefault();
        moveRow(e.key === 'ArrowDown' ? 1 : -1);
        return;
      }

      if (e.key === 'Backspace' || e.key === 'Delete') {
        if (!writing || e.repeat) return;
        e.preventDefault();
        s.deleteIssue();
      }
    };
    const onKeyUp = (e: KeyboardEvent) => keyUp(e.code);
    const onBlur = () => [...used].forEach(keyUp);
    const onPointer = (e: PointerEvent) => {
      endStray();
      dropFocus();
      // 待っているキーが、後から知らせや一覧を出すことがある
      const inList = within(e.target, '.t3-item-list, [data-score-control]');
      if (isBusy()) inOrder(() => { endStray(); if (!inList) closeList(); });
    };
    whenGivenUp(() => useStudio.getState().toast({ tone: 'warn', message: '返事が来ないので、待つ間に押したキーは働かせていません' }));
    window.addEventListener('pointerdown', onPointer, true);
    window.addEventListener('mousedown', focusInOrder, true);
    window.addEventListener('click', clickInOrder, true);
    window.addEventListener('keydown', first, true);
    window.addEventListener('keydown', onKey);
    window.addEventListener('keyup', onKeyUp);
    window.addEventListener('blur', onBlur);
    return () => {
      window.removeEventListener('pointerdown', onPointer, true);
      window.removeEventListener('mousedown', focusInOrder, true);
      window.removeEventListener('click', clickInOrder, true);
      window.removeEventListener('keydown', first, true);
      window.removeEventListener('keydown', onKey);
      window.removeEventListener('keyup', onKeyUp);
      window.removeEventListener('blur', onBlur);
    };
  }, []);
}

/** 開いている指摘に、数字キーで点を付ける。点も文も入れた指摘は、もう書き終えた物なので、数字1打では変えない */
function pickOpen(e: KeyboardEvent, digit: string) {
  e.preventDefault();
  const open = openFinding();
  if (e.repeat || !open) return;
  const { pending, issue } = open;
  const text = useStudio.getState().issueDrafts[`${keyOf(open.pid, open.answer.id)}/${open.id}`] ?? (pending ?? issue)!.text;
  const done = pending ? !!pending.chosen : pointOf(null, issue) !== null;
  if (done && joinFinding((pending ?? issue)!.kind, text).trim()) { notify(open.id, '変えるときは点を押します'); return; }
  if (!open.row) return;
  if (!replayed.has(e)) holdDigit();
  use(e);
  pickByKey(Number(digit));
}

/** 開いている指摘の、文の欄。判読できない指摘にはない */
const textPlace = () => document.querySelector<HTMLTextAreaElement>('[data-finding-form] #finding-text');
