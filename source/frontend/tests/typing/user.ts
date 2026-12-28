/** 画面の本物の部品を組み、人の操作（なぞる・押す・打つ）をブラウザと同じ順の出来事で送る。打つ速さと、返事の遅れを変えられる */
import { clearTimers, pass, settle } from './clock';
import { createElement, Fragment } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { WORDS, rowY, server } from './server';
import { PageView } from '../../src/components/canvas/PageView';
import { TotalStrip, WorkCard } from '../../src/components/WorkCard';
import { useShortcuts } from '../../src/lib/shortcuts';
import { isBusy } from '../../src/lib/inOrder';
import { joinFinding } from '../../src/lib/findingText';
import { keyOf, useStudio } from '../../src/store/studioStore';


const W = 600;
const H = (600 * 842) / 595;

/* ---- 操作 ---- */
export interface Op {
  /** なぞる（設問の欄の語）・枠の外をなぞる・語を押す・余白を押す・画面の物を押す・キー・まとめて入る字・日本語の変換 */
  do: 'trace' | 'outside' | 'word' | 'blank' | 'press' | 'key' | 'insert' | 'kana';
  /** 押す物の名前か、打つ物 */
  what?: string;
  at?: [question: number, from: number, to: number];
}
export interface Pace { gap: number; hold: number }

const KEYS: Record<string, Partial<KeyboardEventInit>> = {
  Enter: {}, Escape: {}, Backspace: {}, Tab: {}, ArrowUp: {}, ArrowDown: {},
  '⌘Enter': { key: 'Enter', metaKey: true }, '⌘z': { key: 'z', code: 'KeyZ', metaKey: true }, '⇧⌘z': { key: 'z', code: 'KeyZ', metaKey: true, shiftKey: true },
  '⌘e': { key: 'e', code: 'KeyE', metaKey: true }, '⌥↓': { key: 'ArrowDown', altKey: true }, '⌥↑': { key: 'ArrowUp', altKey: true }, '⇧n': { key: 'N', code: 'KeyN', shiftKey: true },
};
const keyOfName = (name: string): KeyboardEventInit => {
  const own = KEYS[name];
  if (own) return { key: name, code: own.key ?? name, ...own };
  return { key: name, code: /\d/.test(name) ? `Digit${name}` : /[a-z]/.test(name) ? `Key${name.toUpperCase()}` : name === ' ' ? 'Space' : name === '「' ? 'BracketLeft' : 'Slash' };
};

const SELECT: Record<string, (q: string) => Element | null | undefined> = {
  row: (q) => [...document.querySelectorAll('.t3-total-strip button.t3-card-row')].find((b) => b.textContent?.startsWith(`問${q}`)),
  total: () => document.querySelector('.t3-total-strip button[aria-expanded]'),
  paper: (q) => document.querySelector(`[data-score-control="${q}"] .t3-mark-now`),
  circle: (q) => document.querySelector(`[data-score-control="${q}"] .t3-mark-cell`),
  last: (q) => [...document.querySelectorAll(`[data-score-control="${q}"] .t3-mark-cell`)].at(-1),
  comment: () => document.querySelector('.t3-total-strip textarea[id^="comment-"]'),
  text: () => document.querySelector('[data-finding-form] #finding-text'),
  close: () => document.querySelector('[data-finding-form] button[aria-label^="閉じる"]'),
  point: (n) => document.querySelectorAll('[data-finding-form] .t3-point')[Number(n)],
  yes: () => [...document.querySelectorAll('.t3-prompt button')].find((b) => b.textContent === '指摘する'),
  no: () => [...document.querySelectorAll('.t3-prompt button')].find((b) => b.textContent === 'やめる'),
  overall: () => [...document.querySelectorAll('.t3-total-strip button.t3-card-row')].find((b) => b.textContent?.startsWith('講評')),
};
const find = (name: string) => { const [kind, arg = ''] = name.split(':'); return SELECT[kind](arg) ?? null; };

/* ---- ブラウザのふるまい ---- */
const typing = (el: Element | null): el is HTMLTextAreaElement => el instanceof HTMLTextAreaElement || el instanceof HTMLInputElement;
const setValue = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!;
const setInput = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
function put(el: HTMLTextAreaElement, text: string, back = 0) {
  const [a, b] = [el.selectionStart ?? el.value.length, el.selectionEnd ?? el.value.length];
  const from = a === b ? Math.max(0, a - back) : a;
  const next = el.value.slice(0, from) + text + el.value.slice(b);
  if (next === el.value) return;
  (el instanceof HTMLInputElement ? setInput : setValue).call(el, next);
  el.setSelectionRange(from + text.length, from + text.length);
  el.dispatchEvent(new Event('input', { bubbles: true }));
}
const focused = () => (document.activeElement && document.activeElement !== document.body ? document.activeElement : document.body);

async function keydown(name: string, repeat = false) {
  const init = keyOfName(name);
  const at = focused();
  const go = at.dispatchEvent(new KeyboardEvent('keydown', { ...init, repeat, bubbles: true, cancelable: true }));
  // 字は、出来事の間に移った先の欄に入る
  const to = document.activeElement;
  if (go && !init.metaKey && !init.altKey) {
    if (typing(to)) {
      if (init.key!.length === 1) put(to, init.key!);
      else if (name === 'Enter' && to instanceof HTMLTextAreaElement) put(to, '\n');
      else if (name === 'Backspace') put(to, '', 1);
    } else if (name === 'Enter' && to instanceof HTMLButtonElement) to.click();
  }
  await settle();
}
async function keyup(name: string) {
  focused().dispatchEvent(new KeyboardEvent('keyup', { ...keyOfName(name), bubbles: true, cancelable: true }));
  await settle();
}
const point = (type: string, x = 0, y = 0) => new PointerEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y, button: 0, pointerId: 1 } as PointerEventInit);
async function drag(path: [number, number][]) {
  const svg = document.querySelector('.t3-sheet > svg')!;
  const [x, y] = path[0];
  svg.dispatchEvent(point('pointerdown', x * W, y * H));
  await settle();
  for (const p of path.slice(1)) { svg.dispatchEvent(point('pointermove', p[0] * W, p[1] * H)); await settle(); }
  const [u, v] = path.at(-1)!;
  svg.dispatchEvent(point('pointerup', u * W, v * H));
  await settle();
}
async function press(el: Element) {
  el.dispatchEvent(point('pointerdown'));
  if (el.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true, detail: 1 }))) {
    const to = el.closest<HTMLElement>('button, textarea, input');
    if (to) { to.focus(); if (typing(to)) to.setSelectionRange(to.value.length, to.value.length); } else (document.activeElement as HTMLElement | null)?.blur();
  }
  await settle();
  el.dispatchEvent(point('pointerup'));
  el.dispatchEvent(new MouseEvent('mouseup', { bubbles: true, cancelable: true, detail: 1 }));
  el.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, detail: 1 }));
  await settle();
}

/* ---- 1回分 ---- */
let root: Root | null = null;
let box: HTMLElement;
let runs = 0;
const Screen = () => {
  useShortcuts();
  const id = useStudio((s) => s.answerId);
  return createElement(Fragment, null, createElement(PageView, { key: id, width: W, page: 1 } as never), createElement(TotalStrip), createElement(WorkCard, { rest: false }));
};

export async function open() {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = false;
  clearTimers();
  localStorage.clear();
  sessionStorage.clear();
  document.body.innerHTML = '';
  server.reset();
  server.wait = () => 5;
  const pid = `p${++runs}`;
  server.pid = pid;
  const project = { ...server.project(), id: pid };
  useStudio.setState({
    project, projectDetails: {}, answerId: null, mode: 'annotate', pending: null, selectedIssueId: null, cardQuestionId: null, notesOpen: false, keyGuard: null, unsavedDrafts: {}, issueDrafts: {},
    commentDrafts: {}, correctDrafts: {}, judgementDrafts: {}, kindDrafts: {}, overallDrafts: {}, outside: null, isSnapping: false, retargetId: null, envelopes: {}, units: {}, inkHidden: false, toasts: [], modal: null,
    connection: 'online', inflight: 0, busy: null, saveState: 'idle', focus: false,
  } as never);
  box = document.body.appendChild(document.createElement('div'));
  root = createRoot(box);
  root.render(createElement(Screen));
  await settle();
  void useStudio.getState().openAnswer('a1');
  await pass(200);
}
export async function close() {
  useStudio.setState({ inkHidden: false });      // 開いた一覧を出して、閉じる
  await settle();
  document.body.dispatchEvent(point('pointerdown'));
  await pass(20000);
  root?.unmount();
  root = null;
  await settle();
  clearTimers();
}

/** 知らせは6秒で消える（App.tsx と同じ） */
useStudio.subscribe((s, p) => {
  if (s.toasts === p.toasts) return;
  for (const t of s.toasts) if (!p.toasts.includes(t)) setTimeout(() => useStudio.getState().dismissToast(t.id), 6000);
});

/* ---- 結果 ---- */
export function result() {
  const s = useStudio.getState();
  const name = (i: { question_id: string; target: { spans: { x0: number; x1: number }[]; type: string } }) => `問${i.question_id}[${i.target.spans.map((x) => `${x.x0.toFixed(2)}-${x.x1.toFixed(2)}`)}]`;
  const answers = Object.fromEntries([...server.docs.keys()].map((id) => {
    const a = server.docs.get(id)!.now;
    const waiting = (s.unsavedDrafts[keyOf(s.project!.id, id)] ?? []).map((d) => `書きかけ ${name(d)} ${d.kind} ${d.deduction} ${JSON.stringify(joinFinding(d.kind, d.text))}`);
    return [id, [
      ...a.issues.map((i) => `${name(i)} ${i.kind} −${i.deduction} ${i.item_id ?? i.section_id ?? ''} ${JSON.stringify(joinFinding(i.kind, i.text))}`), ...waiting,
      ...a.comments.filter((c) => c.body).map((c) => `短評 問${c.question_id} ${JSON.stringify(c.body)}`),
      ...a.correct.map((q) => `○ 問${q}`), ...a.judgements.map((j) => `判定 ${j.item_id} ${j.result} ${j.points ?? ''}`), ...(a.overall.reply + a.overall.strengths + a.overall.mistakes + a.overall.improvement + a.overall.next ? [`講評 ${JSON.stringify(a.overall)}`] : []),
    ].sort()];
  }));
  const env = s.envelopes[keyOf(s.project!.id, s.answerId!)];
  const now = s.pending ?? env?.answer.issues.find((i) => i.id === s.selectedIssueId);
  const at = document.activeElement;
  return {
    answers, answer: s.answerId, question: s.activeQuestionId, card: s.cardQuestionId, finding: now ? name(now) : null, outside: s.outside ? s.outside.question_id : null, notes: s.notesOpen, mode: s.mode, hidden: s.inkHidden,
    field: typing(at) ? [at.closest('[data-ahead]') ? 'ahead' : at.id, at.value, at.selectionStart] : null, list: !!document.querySelector('.t3-item-list'),
  };
}

/* ---- 続けて行う ---- */
const wait = async (until: () => boolean, most = 15000) => { for (let t = 0; t < most && !until(); t += 10) await pass(10); };

/** その操作ができるか（押す物が見えている・打つ欄にカーソルがある） */
const can = (op: Op) => (op.do === 'press' ? !!find(op.what!) : op.do === 'insert' || op.do === 'kana' ? typing(document.activeElement) : op.do === 'key' || !!document.querySelector('.t3-sheet > svg'));

/**
 * 操作の列を行い、済んだ後の結果を返す。pace を省くと、1打1秒の「ゆっくり」。
 * ゆっくりの時にできなかった操作（押す物がない）は skipped に入れ、速い時も飛ばす。
 */
export async function play(ops: Op[], pace?: (i: number) => Pace, late?: (what: string) => number, skipped = new Set<number>()) {
  await open();
  if (late) server.wait = late;
  const up: { name: string; at: number }[] = [];
  let clock = 0;
  const go = async (ms: number) => {
    const until = clock + ms;
    for (;;) {
      const first = up.filter((k) => k.at <= until).sort((a, b) => a.at - b.at)[0];
      if (!first) break;
      up.splice(up.indexOf(first), 1);
      await pass(Math.max(0, first.at - clock));
      clock = Math.max(clock, first.at);
      await keyup(first.name);
    }
    await pass(until - clock);
    clock = until;
  };
  const steps: unknown[] = [];
  let moved = false;
  for (let i = 0; i < ops.length; i++) {
    const op = ops[i];
    const { gap, hold } = pace?.(i) ?? { gap: 1000, hold: 60 };
    if (!pace && !can(op)) { skipped.add(i); continue; }
    if (skipped.has(i)) continue;
    // 人は、見えた物を押し、カーソルのある欄に打つ
    // 答案を替えた後は、次の答案が出てから、紙や欄を押す
    if (op.do !== 'key' && moved && isBusy()) await wait(() => !isBusy(), 12000);
    if (op.do !== 'key') moved = false;
    if (op.what === '⌥↓' || op.what === '⌥↑') moved = true;
    if (!can(op)) { await go(300); await wait(() => can(op)); }
    if (op.do === 'key') {
      const down = up.find((k) => k.name === op.what);
      if (down) { up.splice(up.indexOf(down), 1); await keyup(down.name); }
      await keydown(op.what!);
      up.push({ name: op.what!, at: clock + hold });
    } else if (op.do === 'press') await press(find(op.what!)!);
    else if (op.do === 'insert') { const el = document.activeElement; if (typing(el)) put(el, op.what!); await settle(); }
    else if (op.do === 'kana') await kana(op.what!, go, Math.min(120, gap));
    else {
      const [q, a, b] = op.at!;
      const y = rowY(q) + 0.022;
      if (op.do === 'trace') await drag([[WORDS[a][0] + 0.01, y], [WORDS[b][1] - 0.03, y], [WORDS[b][1] - 0.01, y]]);
      else if (op.do === 'outside') await drag([[0.3, y + 0.06], [0.4, y + 0.06], [0.42, y + 0.06]]);
      else if (op.do === 'word') await drag([[(WORDS[a][0] + WORDS[a][1]) / 2, y]]);
      else await drag([[0.9, y + 0.06]]);
    }
    steps.push([op, result()]);
    await go(gap);
  }
  await go(1000);
  await pass(8000);
  const out = result();
  const toasts = useStudio.getState().toasts.map((t) => t.message);
  await close();
  return { out, steps, toasts };
}

/** かな漢字変換。字を打つ間のキーは、どれも変換中（229）として届く */
async function kana(text: string, go: (ms: number) => Promise<void>, gap: number) {
  const el = document.activeElement;
  if (!typing(el)) return;
  const code229 = (code: string, on: boolean) => { const e = new KeyboardEvent('keydown', { key: code === 'Enter' ? 'Enter' : 'Process', code, isComposing: on, bubbles: true, cancelable: true }); Object.defineProperty(e, 'keyCode', { value: 229 }); focused().dispatchEvent(e); };
  el.dispatchEvent(new CompositionEvent('compositionstart', { bubbles: true }));
  const from = el.selectionStart ?? el.value.length;
  for (let n = 1; n <= text.length; n++) {
    code229('KeyK', true);
    const now = document.activeElement as HTMLTextAreaElement;
    if (now !== el) return;      // 変換の途中で欄が替わった。字は失われる
    const next = el.value.slice(0, from) + text.slice(0, n) + el.value.slice(from + n - 1);
    setValue.call(el, next);
    el.setSelectionRange(from + n, from + n);
    el.dispatchEvent(new Event('input', { bubbles: true }));
    await settle();
    await go(gap);
  }
  code229('Enter', true);
  if (document.activeElement !== el) return;
  el.dispatchEvent(new CompositionEvent('compositionend', { bubbles: true }));
  await settle();
}

Element.prototype.getClientRects = function () { return (this.isConnected ? [{}] : []) as never; };
Element.prototype.getBoundingClientRect = function () { return { left: 0, top: 0, x: 0, y: 0, width: W, height: H, right: W, bottom: H } as DOMRect; };
Element.prototype.setPointerCapture = () => {};
Element.prototype.scrollIntoView = () => {};
