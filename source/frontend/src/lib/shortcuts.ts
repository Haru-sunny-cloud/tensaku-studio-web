/**
 * 画面全体のキー。拡大（⌘＋ ⌘− ⌘0 ⌘9）・ページ送り（[ ]）・Space は、紙の側（pdfViewport.ts）が先に受ける。
 * 数字はいつも点（デザイン指示 6章）。指摘から離れるのは、どのキーも leaveFinding を通る。
 */
import { useEffect } from 'react';
import { keyOf, useStudio } from '../store/studioStore';
import { clamp } from './geometry';
import type { Box } from '../types/contract';
import { isHoldingInput } from './holdingInput';
import { toggleKind } from '../components/inspector/FindingForm';
import { holdDigit, moveRow, openFinding, pickPoint, releaseDigit } from '../components/inspector/ScoreButtons';
import { judgeByKey } from '../components/canvas/ScoreControls';
import { JUMP_TO_QUESTION, ZOOM_WRITING } from '../components/FloatingScoreCard';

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

/** 押している数字キー。離すまで入力欄へ移らず、押しっぱなしの繰り返しも捨てる */
const digitsDown = new Set<string>();

function digitUp(code: string) {
  if (digitsDown.delete(code) && !digitsDown.size) releaseDigit();
}

/** ⌘Z。消した直後は、知らせの「元に戻す」と同じことをする（書きかけは、サーバーの履歴に残らないため） */
function undoLast() {
  const s = useStudio.getState();
  const last = s.toasts[s.toasts.length - 1];
  if (last?.action?.label === '元に戻す') {
    s.dismissToast(last.id);
    last.action.run();
  } else s.undo();
}

export function useShortcuts() {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      // 日本語の変換中は、確定と取り消しだけに使う
      if (e.isComposing || e.keyCode === 229 || e.key === 'Process') return;
      // 点に使った数字の繰り返しは、入力欄へ移った後でも入れない
      if (e.repeat && digitsDown.has(e.code)) { e.preventDefault(); return; }
      const s = useStudio.getState();
      const mod = e.metaKey || e.ctrlKey;
      const typing = isTyping(e.target) || isTyping(document.activeElement);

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
        if (typing) (document.activeElement as HTMLElement).blur();
        s.leaveFinding();
        return;
      }
      if (e.key === 'Escape') {
        e.preventDefault();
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
        if (e.shiftKey) s.redo();
        else undoLast();
        return;
      }
      if (mod) return;

      if (e.altKey && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
        e.preventDefault();
        s.stepAnswer(e.key === 'ArrowDown' ? 1 : -1);
        return;
      }
      if (e.altKey) return;
      if (e.code === 'KeyZ' && !e.shiftKey) {
        e.preventDefault();
        if (!e.repeat) window.dispatchEvent(new Event(ZOOM_WRITING));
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

      const writing = (!!s.pending || !!s.selectedIssueId) && s.mode === 'annotate' && isCardShown();
      /** 開き直した保存済みの指摘。点のボタンを押すまで、キーでは変えない */
      const guarded = !s.pending && !!s.selectedIssueId && s.keyGuard?.id === s.selectedIssueId;

      // 全角入力のままでも数字が効くように code を見る
      const digit = /^(?:Digit|Numpad)([0-9])$/.exec(e.code);
      if (digit && !e.shiftKey) {
        // 語が決まるのを待つ間の数字は、直前の指摘へ誤って入るので捨てる
        if (!writing || s.isSnapping || e.repeat) {
          if (writing || s.isSnapping) e.preventDefault();
          // 何も書いていない時は、加点の設問の点
          else if (!e.repeat && s.mode === 'annotate' && !s.pending && !s.selectedIssueId && judgeByKey(Number(digit[1]))) e.preventDefault();
          return;
        }
        e.preventDefault();
        if (guarded) { s.bumpKeyGuard(); return; }
        const row = openFinding()?.row;
        if (!row) return;
        digitsDown.add(e.code);
        holdDigit();
        pickPoint(row, Number(digit[1]));
        return;
      }

      if (writing && !e.shiftKey && (e.key === 'ArrowUp' || e.key === 'ArrowDown')) {
        // 下線の両端の丸や、選ぶ欄の上では、そちらの動きに任せる
        if (within(e.target, '[role="slider"], [role="combobox"]')) return;
        e.preventDefault();
        moveRow(e.key === 'ArrowDown' ? 1 : -1);
        return;
      }

      // 指摘のカードのボタンにいるときは、字のキーは指摘に使う物だけ
      const own = ['KeyU', 'KeyH', 'Backspace', 'Delete'].includes(e.code);
      if (own) {
        if (!writing || e.repeat) return;
        e.preventDefault();
        if (e.code === 'KeyU' || e.code === 'KeyH') {
          if (guarded) s.bumpKeyGuard();
          else toggleKind(e.code === 'KeyU' ? 'うっかり' : '判読できない');
        } else s.deleteIssue();
        return;
      }
      if (within(e.target, '[data-finding-form]')) return;

      // 指摘を書いている間は付けない（いまの設問と、書いている指摘を取り違えないため）
      if (e.code === 'KeyO' || e.code === 'KeyX') {
        if (e.shiftKey || e.repeat || s.pending || s.selectedIssueId || s.isSnapping || s.mode !== 'annotate') return;
        if (judgeByKey(e.code === 'KeyO' ? 'full' : 0)) e.preventDefault();
        return;
      }

      if (e.key === '?') { e.preventDefault(); s.setModal('help'); return; }
      // 配列（US / JIS）に左右されないよう、押した字で判定する
      switch (e.code) {
        case 'KeyP': s.toggleInk(); break;
        case 'KeyF': s.setMode(s.mode === 'adjust' ? 'annotate' : 'adjust'); break;
        case 'KeyJ':
        case 'KeyK': {
          s.stepIssue(e.code === 'KeyJ' ? 1 : -1);
          // 送っていく途中の数字で、保存済みの点が変わらないようにする
          const id = useStudio.getState().selectedIssueId;
          if (id) useStudio.setState({ keyGuard: { id, bumped: 0, another: null } });
          break;
        }
        case 'KeyN': {
          s.stepQuestion(e.shiftKey ? -1 : 1);
          const id = useStudio.getState().activeQuestionId;
          if (id) window.dispatchEvent(new CustomEvent(JUMP_TO_QUESTION, { detail: id }));
          break;
        }
      }
    };
    const onKeyUp = (e: KeyboardEvent) => digitUp(e.code);
    const onBlur = () => [...digitsDown].forEach(digitUp);
    window.addEventListener('keydown', onKey);
    window.addEventListener('keyup', onKeyUp);
    window.addEventListener('blur', onBlur);
    return () => {
      window.removeEventListener('keydown', onKey);
      window.removeEventListener('keyup', onKeyUp);
      window.removeEventListener('blur', onBlur);
    };
  }, []);
}
