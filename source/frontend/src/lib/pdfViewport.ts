/**
 * 答案・解答解説・返却PDF・講評の4つに共通の、紙の拡大・表示合わせ・つかんで動かす動き（デザイン指示 7章）。
 * 倍率と合わせ方は、画面ごとに studioStore の pdfViews が覚える。
 *
 *   const v = usePdfViewport('preview', { place, pageCount, pageWidth: 595, pageHeight: 842 });
 *   <div className="relative h-full">
 *     <PdfToolbar {...v.toolbar} />
 *     <div ref={v.stageRef} className={`${v.stageClass} absolute inset-x-0 top-10 bottom-0`}>
 *       <div style={v.pagesStyle}>
 *         {v.ready && <div data-page={1} style={{ width: v.width, height: v.height }}>…</div>}
 *       </div>
 *     </div>
 *   </div>
 *
 * ページの要素には data-page（1 から）を必ず付ける。1ページずつ出す画面では、いまのページの1つだけでよい。
 */
import { spaceWaits, takesText } from './shortcuts';
import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from 'react';
import { flushSync } from 'react-dom';
import { keyOf, useStudio, type PdfView, type PdfViewKey } from '../store/studioStore';
import { ZOOM_STEP, clampZoom, type PdfToolbarProps, type ZoomMode } from '../ui/PdfToolbar';

/** 1pt の、100%（実寸）での画素 */
const PX_PER_PT = 96 / 72;
const PAGE_MAX = 960;
const EDGE = 16;
const TOP = 12;
/** 右上に浮くカードの分として、紙の右に空ける幅 */
export const CARD_SPACE = 308;
/** 「いま見ている所」とみなす高さ（窓の上からの割合） */
const EYE = 0.35;
const MAC = typeof navigator !== 'undefined' && /Mac/.test(navigator.platform);

/** 画面の幅に見合う、ページ画像の細かさ */
export const pageDpi = (width: number): 144 | 200 => (width * (window.devicePixelRatio || 1) > 1320 ? 200 : 144);

/** 紙の上の場所。x・y はページの幅・高さに対する割合（0〜1） */
export interface PdfSpot { page: number; x?: number; y: number; /** 下の端。渡すと、倍率を変えた後もここまで見せる */ y1?: number }

export interface PdfViewportOptions {
  /** 出している物の名前。変わったら頭（か startPage）から見せる */
  place: string;
  pageCount: number;
  /** ページの大きさ（pt）。大きさの違うページがあるときは、1ページ目 */
  pageWidth: number;
  pageHeight: number;
  /** 右上に浮くカードがある画面。紙の右をいつも空けておく */
  card?: boolean;
  /** カードが紙の右に重なっている間。紙の大きさは変えず、カードの分だけ右へ余分に送れるようにする */
  over?: boolean;
  startPage?: number;
  /** 閉じて開き直しても、place ごとに読んでいた所へ戻す */
  remember?: boolean;
  /** 見ているページが送りで変わったとき。1ページずつ出す画面では、出してほしいページ */
  onPage?: (page: number) => void;
  /** 倍率・紙の大きさ・窓が変わっても、画面に残す所（選んでいる語・開いている設問）。なければ、見ていた所を保つ */
  anchor?: () => PdfSpot | null;
  /** 利用者が送った・拡大した後の場所（窓やパネルの大きさが変わって動いた時は呼ばない） */
  onView?: (at: ViewPlace) => void;
}

/** 見ている場所と倍率。show に渡すと、同じ所を出す */
export interface ViewPlace extends PdfView {
  page: number; x: number; y: number; atTop: boolean;
  /** 見ていた線でなく、窓のいちばん上に出す */
  head?: boolean;
}

/** 組み直した後も同じ所に出すための控え */
interface Hold { page: number; x: number; y: number; top: number; atTop: boolean; spot: boolean }

const spotKey = (s: PdfSpot | null) => (s ? `${s.page}/${s.x}/${s.y}` : '');

const zoomModeOf = (v: PdfView): ZoomMode => (v.mode === 'fitWidth' ? 'width' : v.mode === 'fitPage' ? 'page' : v.scale);

const pagesIn = (el: Element) => [...el.querySelectorAll<HTMLElement>('[data-page]')];
const pageIn = (el: Element, n: number) => el.querySelector<HTMLElement>(`[data-page="${n}"]`);
const numberOf = (p: HTMLElement) => Number(p.dataset.page);

/** 長さ size の物を、room の中に収める位置。入っていればそのまま。入りきらなければ、頭を見せる */
export const keepInside = (at: number, size: number, room: number, gap: number) => Math.max(gap, Math.min(at, room - size - gap));

/** その高さにあるページ（紙と紙の間なら、上のページ） */
const pageAt = (el: Element, y: number) => {
  const all = pagesIn(el);
  return all.filter((p) => p.getBoundingClientRect().top <= y).pop() ?? all[0];
};

/* ---- キーと、つかんで動かす合図。画面に何枚出ていても、受けるのは1か所 ---- */

interface Controller {
  key: PdfViewKey;
  el: HTMLElement;
  zoomBy(factor: number): void;
  fit(mode: 'width' | 'page'): void;
  turn(delta: number): void;
}

const live: Controller[] = [];
let hovered: Controller | null = null;
let spaceHeld = false;
/** いまのボタンへ、Tab で来たか。:focus-visible は、キーを1つ押しただけで変わるので使えない */
let tabbed = false;

/** キーが効く紙: 最後に乗せた物。なければ、解答解説ではないほう */
const active = () => (hovered && live.includes(hovered) ? hovered : live.find((c) => c.key !== 'reference') ?? live[0]);

const typing = (el: Element | null) =>
  el instanceof HTMLElement && (el.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName));

const holdSpace = (on: boolean) => {
  spaceHeld = on;
  for (const c of live) {
    if (on) c.el.dataset.pan ??= '';
    else if (c.el.dataset.pan !== 'drag') delete c.el.dataset.pan;
  }
};

function onKeyDown(e: KeyboardEvent) {
  if (e.key === 'Tab') tabbed = true;
  if (e.isComposing || e.keyCode === 229 || e.key === 'Process' || e.altKey) return;
  const c = active();
  if (!c || useStudio.getState().modal || document.querySelector('[role="dialog"], .t3-menu')) return;
  // この先の画面全体のキー（shortcuts.ts）には渡さない
  const take = () => { e.preventDefault(); e.stopPropagation(); };

  if (MAC ? e.metaKey && !e.ctrlKey : e.ctrlKey && !e.metaKey) {
    // 「;」は、日本語配列で「＋」のあるキー
    if (['+', '=', ';'].includes(e.key)) { take(); c.zoomBy(ZOOM_STEP); }
    else if (e.key === '-') { take(); c.zoomBy(1 / ZOOM_STEP); }
    else if (e.key === '0') { take(); c.fit('width'); }
    else if (e.key === '9') { take(); c.fit('page'); }
    return;
  }
  const focus = document.activeElement;
  if (e.metaKey || e.ctrlKey || typing(focus)) return;
  if (e.key.length === 1 && e.code !== 'Space' && takesText()) return;      // 書いている指摘の文に入る
  if (e.key === '[' || e.key === '「') { take(); c.turn(-1); }
  else if (e.key === ']' || e.key === '」') { take(); c.turn(1); }
  else if (e.code === 'Space') {
    if (spaceWaits()) return;
    // ボタンにキーで居る時は、ボタンに渡す。マウスで押した後に残っているだけなら、紙をつかむほうを優先する
    const button = focus?.closest('button, a, summary, [role="button"], [role="slider"], [role="separator"]');
    if (button && (!hovered || tabbed)) return;
    take();
    if (!spaceHeld) holdSpace(true);
  }
}
const onKeyUp = (e: KeyboardEvent) => {
  if (e.code !== 'Space' || !spaceHeld) return;
  // フォーカスの残ったボタンが、離した時に押されないようにする
  e.preventDefault();
  holdSpace(false);
};
const onBlur = () => holdSpace(false);
const onPress = () => { tabbed = false; };

function register(c: Controller) {
  if (!live.length) {
    window.addEventListener('keydown', onKeyDown, true);
    window.addEventListener('keyup', onKeyUp, true);
    window.addEventListener('blur', onBlur);
    window.addEventListener('pointerdown', onPress, true);
  }
  live.push(c);
  if (spaceHeld) c.el.dataset.pan = '';
  return () => {
    live.splice(live.indexOf(c), 1);
    if (hovered === c) hovered = null;
    if (live.length) return;
    spaceHeld = false;
    window.removeEventListener('keydown', onKeyDown, true);
    window.removeEventListener('keyup', onKeyUp, true);
    window.removeEventListener('blur', onBlur);
    window.removeEventListener('pointerdown', onPress, true);
  };
}

/** つかんで動かす。紙の上の「なぞる」より先に受ける */
function bindPan(el: HTMLElement) {
  let grab: { id: number; x: number; y: number; left: number; top: number } | null = null;
  const down = (e: PointerEvent) => {
    if (!(e.button === 1 || (spaceHeld && e.button === 0))) return;
    e.preventDefault();
    e.stopPropagation();
    grab = { id: e.pointerId, x: e.clientX, y: e.clientY, left: el.scrollLeft, top: el.scrollTop };
    el.setPointerCapture(e.pointerId);
    el.dataset.pan = 'drag';
  };
  const move = (e: PointerEvent) => {
    if (grab?.id !== e.pointerId) return;
    e.stopPropagation();
    el.scrollLeft = grab.left + grab.x - e.clientX;
    el.scrollTop = grab.top + grab.y - e.clientY;
  };
  const end = () => {
    if (!grab) return;
    const { id } = grab;
    grab = null;
    if (el.hasPointerCapture(id)) el.releasePointerCapture(id);
    if (spaceHeld) el.dataset.pan = '';
    else delete el.dataset.pan;
  };
  const up = (e: PointerEvent) => {
    if (grab?.id !== e.pointerId) return;
    e.stopPropagation();
    end();
  };
  // Windows の中ボタンの自動送りと、つかんだ所の click を止める
  const mouse = (e: MouseEvent) => {
    if (e.button === 1 || spaceHeld) { e.preventDefault(); e.stopPropagation(); }
  };
  el.addEventListener('pointerdown', down, true);
  el.addEventListener('pointermove', move, true);
  el.addEventListener('pointerup', up, true);
  el.addEventListener('pointercancel', up, true);
  el.addEventListener('lostpointercapture', end);
  el.addEventListener('mousedown', mouse, true);
  el.addEventListener('click', mouse, true);
  window.addEventListener('blur', end);
  return () => {
    end();
    el.removeEventListener('pointerdown', down, true);
    el.removeEventListener('pointermove', move, true);
    el.removeEventListener('pointerup', up, true);
    el.removeEventListener('pointercancel', up, true);
    el.removeEventListener('lostpointercapture', end);
    el.removeEventListener('mousedown', mouse, true);
    el.removeEventListener('click', mouse, true);
    window.removeEventListener('blur', end);
  };
}

/** Safari のピンチ（ほかのブラウザは ctrl の付いた wheel で届く） */
type GestureEvent = UIEvent & { scale: number; clientX: number; clientY: number };

/** remember の控え。閉じても残す */
const places = new Map<string, Hold>();

export function usePdfViewport(key: PdfViewKey, options: PdfViewportOptions) {
  const { place, pageCount, pageWidth, pageHeight, card = false, over = false, startPage = 1 } = options;
  const view = useStudio((s) => s.pdfViews[key]);
  const setPdfView = useStudio((s) => s.setPdfView);
  const [el, stageRef] = useState<HTMLDivElement | null>(null);
  const [size, setSize] = useState<{ width: number; height: number } | null>(null);
  const [page, setPage] = useState(startPage);

  const full = pageWidth * PX_PER_PT;
  const fitWidth = Math.min(((size?.width ?? 0) - EDGE - (card ? CARD_SPACE : EDGE) - 2) / full, PAGE_MAX / full);
  const fitPage = Math.min(fitWidth, ((size?.height ?? 0) - 28) / (pageHeight * PX_PER_PT));
  const scale = view.mode === 'custom' ? view.scale : Math.max(0.2, view.mode === 'fitPage' ? fitPage : fitWidth);

  /** 出来事の受け手から読む、いちばん新しい値 */
  const now = useRef({ options, scale, view, page });
  now.current = { options, scale, view, page };
  const hold = useRef<Hold | null>(null);
  /** hold の所へ出した直後の送りの位置。ここから動いていない間は、端で止まってずれていても hold を取り直さない */
  const kept = useRef<{ left: number; top: number; spot: string } | null>(null);
  /** note で見た、いちばん新しい場所 */
  const latest = useRef<Hold | null>(null);
  /** show で頼まれて、まだ出していない場所 */
  const goal = useRef<ViewPlace | null>(null);
  const opened = useRef<string | null>(null);
  const drawn = useRef('');
  /** 拡大の間、動かさない点（紙の上の割合と、画面の上の位置） */
  const still = useRef<{ page: number; x: number; y: number; atX: number; atY: number } | null>(null);
  /** ボタンやキーで送った直後は、送りの途中の位置からページを決め直さない */
  const quiet = useRef(0);

  /** 見ている所を控える。anchor が見えていれば、それを優先する */
  const note = (stage: HTMLElement) => {
    const r = stage.getBoundingClientRect();
    const p = pageAt(stage, r.top + r.height * EYE);
    if (!p) return;
    const b = p.getBoundingClientRect();
    const seen: Hold = {
      page: numberOf(p),
      x: (r.left + stage.clientWidth / 2 - b.left) / b.width,
      y: (r.top + r.height * EYE - b.top) / b.height,
      top: r.height * EYE,
      atTop: stage.scrollTop < 1,
      spot: false,
    };
    latest.current = seen;
    const { anchor, remember, place: at } = now.current.options;
    if (remember) places.set(`${key}/${at}`, seen);
    const spot = anchor?.() ?? null;
    const k = kept.current;
    if (k && k.spot === spotKey(spot) && Math.abs(k.left - stage.scrollLeft) < 1 && Math.abs(k.top - stage.scrollTop) < 1) return;
    kept.current = null;
    const q = spot && pageIn(stage, spot.page);
    if (spot && q) {
      const c = q.getBoundingClientRect();
      const top = c.top + spot.y * c.height - r.top;
      if (top > 0 && top < r.height) { hold.current = { ...seen, page: spot.page, y: spot.y, top, atTop: false, spot: true }; return; }
    }
    hold.current = seen;
  };

  /** 控えた所を、同じ高さに出す */
  const restore = (stage: HTMLElement, h: Hold) => {
    const p = pageIn(stage, h.page);
    if (!p) return;
    const r = stage.getBoundingClientRect();
    const b = p.getBoundingClientRect();
    stage.scrollLeft += b.left + h.x * b.width - (r.left + stage.clientWidth / 2);
    if (!h.atTop) {
      // 低くなった窓からはみ出す語は、見える所へ出す
      const top = h.spot && h.top > r.height - 32 ? r.height * EYE : h.top;
      stage.scrollTop += b.top + h.y * b.height - r.top - top;
    }
    hold.current = h;
    kept.current = { left: stage.scrollLeft, top: stage.scrollTop, spot: spotKey(now.current.options.anchor?.() ?? null) };
  };

  /** 利用者が動かした後の場所を知らせる */
  const tell = () => {
    const h = latest.current;
    if (h) now.current.options.onView?.({ page: h.page, x: h.x, y: h.y, atTop: h.atTop, ...now.current.view });
  };

  /** 覚えておいた場所を、同じ倍率で出す。紙がまだなければ、描けた時に出す */
  const show = (at: ViewPlace) => {
    goal.current = at;
    setPdfView(key, { mode: at.mode, scale: at.scale });
  };

  /** いまの倍率のまま、その高さを窓の上に出す */
  const showHead = (at: { page: number; y: number }) => show({ ...now.current.view, page: at.page, x: 0.5, y: at.y, atTop: false, head: true });

  const track = (stage: HTMLElement) => {
    const r = stage.getBoundingClientRect();
    const p = pageAt(stage, r.top + r.height * EYE);
    if (p) setPage(numberOf(p));
    return p ? numberOf(p) : null;
  };

  /** anchor が見えていれば、倍率を変えた後もはみ出さない位置に留める */
  const stayAt = (stage: HTMLElement, next: number) => {
    const spot = now.current.options.anchor?.() ?? null;
    const p = spot && pageIn(stage, spot.page);
    if (!spot || !p) return null;
    const r = stage.getBoundingClientRect();
    const b = p.getBoundingClientRect();
    const end = spot.y1 ?? spot.y;
    const top = b.top + spot.y * b.height - r.top;
    if (b.top + end * b.height - r.top < 0 || top > stage.clientHeight) return null;
    const tall = (end - spot.y) * pageHeight * PX_PER_PT * next;
    const room = stage.clientWidth - (card ? CARD_SPACE - EDGE : 0);
    const x = spot.x ?? (r.left + room / 2 - b.left) / b.width;
    return {
      page: spot.page, x, y: spot.y,
      atX: r.left + keepInside(b.left + x * b.width - r.left, 0, room, EDGE),
      atY: r.top + keepInside(top, tall, stage.clientHeight, STAY),
    };
  };

  /** 動かさない点を決めて倍率を変える。点を省くと、anchor か、紙の見えている所の中央 */
  const zoom = (mode: ZoomMode, clientX?: number, clientY?: number) => {
    const next = mode === 'width' ? Math.max(0.2, fitWidth) : mode === 'page' ? Math.max(0.2, fitPage) : clampZoom(mode);
    const stay = el && clientX === undefined ? stayAt(el, next) : null;
    if (stay) still.current = stay;
    else if (el) {
      const r = el.getBoundingClientRect();
      const atX = clientX ?? r.left + (el.clientWidth - (card ? CARD_SPACE - EDGE : 0)) / 2;
      const atY = clientY ?? r.top + el.clientHeight / 2;
      const p = pageAt(el, atY);
      if (p) {
        const b = p.getBoundingClientRect();
        still.current = { page: numberOf(p), x: (atX - b.left) / b.width, y: (atY - b.top) / b.height, atX, atY };
      }
    }
    setPdfView(key, mode === 'width' ? { mode: 'fitWidth', scale: now.current.view.scale }
      : mode === 'page' ? { mode: 'fitPage', scale: now.current.view.scale }
        : { mode: 'custom', scale: clampZoom(mode) });
  };

  const goTo = (n: number) => {
    const to = Math.min(pageCount, Math.max(1, n));
    const p = el && pageIn(el, to);
    if (!el || !p) {
      now.current.options.onPage?.(to);
      return;
    }
    quiet.current = performance.now() + 200;
    el.scrollTop += p.getBoundingClientRect().top - el.getBoundingClientRect().top - TOP;
    setPage(to);
    if (to !== now.current.page) now.current.options.onPage?.(to);
  };

  /** 見えていなければ、その場所を見える所まで寄せる */
  const reveal = (spot: PdfSpot & { x1?: number }, behavior: ScrollBehavior = 'auto') => {
    const p = el && pageIn(el, spot.page);
    if (!el || !p) return;
    const r = el.getBoundingClientRect();
    const b = p.getBoundingClientRect();
    const to: ScrollToOptions = { behavior };
    const y = b.top + spot.y * b.height - r.top;
    if (y < 32 || y > r.height - 64) to.top = el.scrollTop + y - r.height * EYE;
    if (spot.x !== undefined) {
      const x0 = b.left + spot.x * b.width - r.left;
      const x1 = b.left + (spot.x1 ?? spot.x) * b.width - r.left;
      const room = el.clientWidth - (card ? CARD_SPACE - EDGE : 0);
      if (x0 < 0 || x1 > room) to.left = el.scrollLeft + Math.min(x0 - 24, x1 - room + 24);
    }
    if (to.top !== undefined || to.left !== undefined) el.scrollTo(to);
  };

  const act = useRef({ zoom, goTo, note, track, tell });
  act.current = { zoom, goTo, note, track, tell };

  // 窓やパネルで大きさが変わったら、その場で合わせ直す（あとからだと、ブラウザが送りの位置を詰めてしまう）
  useLayoutEffect(() => {
    if (!el) return;
    const measure = () => setSize((s) =>
      (s?.width === el.clientWidth && s.height === el.clientHeight ? s : { width: el.clientWidth, height: el.clientHeight }));
    measure();
    const observer = new ResizeObserver(() => flushSync(measure));
    observer.observe(el);
    return () => observer.disconnect();
  }, [el]);

  // 描いた後: 開いた直後は頭から、倍率を変えたら点を保ち、大きさが変わったら見ていた所を保つ
  useLayoutEffect(() => {
    if (!el || !size || !pagesIn(el).length) return;
    const shape = [scale, el.clientWidth, el.clientHeight, el.scrollWidth, el.scrollHeight].join('/');
    const fixed = still.current;
    still.current = null;
    const asked = goal.current;
    goal.current = null;
    if (asked) {
      opened.current = place;
      el.scrollTop = 0;
      const top = asked.head ? HEAD_GAP : el.getBoundingClientRect().height * EYE;
      restore(el, { page: asked.page, x: asked.x, y: asked.y, top, atTop: asked.atTop, spot: false });
      quiet.current = performance.now() + 200;
      track(el);
    } else if (opened.current !== place) {
      opened.current = place;
      kept.current = null;
      const back = options.remember ? places.get(`${key}/${place}`) : undefined;
      const first = pagesIn(el).length > 1 && startPage > 1 ? pageIn(el, startPage) : null;
      el.scrollTop = 0;
      if (back) restore(el, back);
      else if (first) el.scrollTop = first.getBoundingClientRect().top - el.getBoundingClientRect().top - TOP;
      quiet.current = performance.now() + 200;
      if (first && !back) setPage(startPage);
      else track(el);
    } else if (fixed) {
      kept.current = null;
      const p = pageIn(el, fixed.page);
      if (p) {
        const b = p.getBoundingClientRect();
        el.scrollLeft += b.left + fixed.x * b.width - fixed.atX;
        el.scrollTop += b.top + fixed.y * b.height - fixed.atY;
      }
      track(el);
    } else if (shape !== drawn.current && hold.current) restore(el, hold.current);
    drawn.current = shape;
    note(el);
    if (fixed && !asked) tell();
  });

  useEffect(() => {
    if (!el) return;
    const zoomBy = (factor: number, x?: number, y?: number) => act.current.zoom(clampZoom(now.current.scale * factor), x, y);
    const controller: Controller = {
      key, el, zoomBy,
      fit: (mode) => act.current.zoom(mode),
      turn: (delta) => act.current.goTo(now.current.page + delta),
    };
    const scroll = () => {
      act.current.note(el);
      // 組み直して動いただけの時は、kept の所に居る
      if (!kept.current) act.current.tell();
      if (performance.now() < quiet.current) return;
      const before = now.current.page;
      const n = act.current.track(el);
      if (n !== null && n !== before) now.current.options.onPage?.(n);
    };
    const wheel = (e: WheelEvent) => {
      if (!e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      const delta = e.deltaY * (e.deltaMode === 1 ? 16 : 1);
      // ピンチは小さな値が続けて届き、ホイールは1回が大きい
      zoomBy(Math.exp(-delta * (Math.abs(delta) < 40 ? 0.01 : 0.002)), e.clientX, e.clientY);
    };
    let pinch = 1;
    const pinchStart = (e: Event) => { e.preventDefault(); pinch = now.current.scale; };
    const pinchMove = (e: Event) => {
      e.preventDefault();
      const g = e as GestureEvent;
      act.current.zoom(clampZoom(pinch * g.scale), g.clientX, g.clientY);
    };
    const enter = () => { hovered = controller; };
    // 答案は2回押しを語の選択に使うので、ほかの3つだけ
    const twice = (e: MouseEvent) => {
      if (key === 'answer' || (e.target as Element).closest('button, a')) return;
      act.current.zoom(now.current.view.mode === 'fitWidth' ? 2 : 'width', e.clientX, e.clientY);
    };
    el.addEventListener('scroll', scroll, { passive: true });
    el.addEventListener('wheel', wheel, { passive: false });
    el.addEventListener('gesturestart', pinchStart);
    el.addEventListener('gesturechange', pinchMove);
    el.addEventListener('pointerenter', enter);
    el.addEventListener('dblclick', twice);
    const unbindPan = bindPan(el);
    const unregister = register(controller);
    return () => {
      el.removeEventListener('scroll', scroll);
      el.removeEventListener('wheel', wheel);
      el.removeEventListener('gesturestart', pinchStart);
      el.removeEventListener('gesturechange', pinchMove);
      el.removeEventListener('pointerenter', enter);
      el.removeEventListener('dblclick', twice);
      unbindPan();
      unregister();
    };
  }, [el, key]);

  const toolbar: PdfToolbarProps = {
    page: Math.min(page, Math.max(1, pageCount)),
    pageCount,
    onPrevPage: () => goTo(page - 1),
    onNextPage: () => goTo(page + 1),
    scale,
    mode: zoomModeOf(view),
    onModeChange: (mode) => zoom(mode),
  };
  const pagesStyle: CSSProperties = {
    display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 16,
    width: 'max-content', minWidth: '100%', padding: `${TOP}px ${card || over ? CARD_SPACE : EDGE}px ${over ? UNDER_CARD : 48}px ${EDGE}px`,
  };

  return {
    /** 紙を送る枠（overflow: auto の要素）に付ける */
    stageRef,
    stageClass: STAGE,
    /** その中の、ページを並べる要素に付ける */
    pagesStyle,
    /** 枠の大きさが分かり、紙を描いてよいか */
    ready: size !== null && size.width > 0,
    /** いまの実際の倍率（1 = 100%） */
    scale,
    /** 1ページ目の、画面での大きさ（px） */
    width: full * scale,
    height: pageHeight * PX_PER_PT * scale,
    /** 大きさの違うページ（pt）の、画面での大きさ */
    sizeOf: (widthPt: number, heightPt: number) => ({ width: widthPt * PX_PER_PT * scale, height: heightPt * PX_PER_PT * scale }),
    page,
    goTo,
    reveal,
    show,
    showHead,
    /** 枠の、いまの幅（px） */
    stageWidth: size?.width ?? 0,
    zoom,
    toolbar,
  };
}

/** 下に重ねる指摘の欄の分。紙の終わりまで、欄の上へ送れる */
const UNDER_CARD = 280;
/** 倍率を変えた後、画面に残す所の上下に空ける幅（px） */
const STAY = 40;
/** showHead で、見出しの上に残すすき間（px） */
const HEAD_GAP = 12;
const STAGE = 't3-scroll [scrollbar-gutter:stable] data-pan:cursor-grab data-[pan=drag]:cursor-grabbing [&[data-pan]_*]:pointer-events-none!';

/**
 * 全ページを縦に並べる画面と、いまのページ（studioStore の page）をつなぐ。
 * 送って変わったページは覚え、ほかから変えられたページ（「直す」・短評の欄など）へは紙を送る。
 *   const v = usePdfViewport('review', { …, onPage: usePageSync((n) => v.goTo(n)) });
 */
export function usePageSync(goTo: (page: number) => void) {
  const page = useStudio((s) => s.page);
  const last = useRef(page);
  const go = useRef(goTo);
  useEffect(() => { go.current = goTo; });
  useEffect(() => {
    if (last.current === page) return;
    last.current = page;
    go.current(page);
  }, [page]);
  return (n: number) => {
    const s = useStudio.getState();
    const answer = s.project && s.answerId ? s.envelopes[keyOf(s.project.id, s.answerId)]?.answer : undefined;
    // 返却PDFの続きのページは、答案にはない
    if (!answer || n > answer.page_count || n === s.page) return;
    last.current = n;
    s.setPage(n);
  };
}
