/** なぞった跡から、選ぶ語を決める。 */
import { touchedUnits, yAt } from './geometry';
import type { Box, Field, LineUnits, Point, Span, Target } from '../types/contract';

export interface Drag {
  path: Point[];
  alt: boolean;
  shift: boolean;
  /** 赤い線や字の上から始めた。押しただけならその指摘を開き、なぞれば新しい指摘にする */
  onMark: string | null;
}

/** なぞった語。読む順に並ぶ。色を付ける所と、下線を引く所は、いつもこれ1つで決める */
export interface Unit { line: number; x0: number; x1: number }
export interface Picked { field: Field; units: Unit[] }

const CLICK_PX = 4;

const boundsOf = (path: Point[]): Box => path.reduce<Box>(
  (b, p) => [Math.min(b[0], p[0]), Math.min(b[1], p[1]), Math.max(b[2], p[0]), Math.max(b[3], p[1])],
  [Infinity, Infinity, -Infinity, -Infinity],
);

/**
 * 軌跡を、スナップに送る矩形と始点・終点にする。大きさは通った点すべての外接矩形で決めるので、
 * 始点の近くで終わる丸囲みもクリックと取り違えない。
 */
export function readGesture({ path }: Pick<Drag, 'path'>, width: number, height: number): { click: boolean; loop: boolean; rect: Box; start: Point; end: Point } {
  const start = path[0];
  const end = path[path.length - 1];
  const rect = boundsOf(path);
  const w = (rect[2] - rect[0]) * width;
  const h = (rect[3] - rect[1]) * height;
  if (w < CLICK_PX && h < CLICK_PX) return { click: true, loop: false, rect: [end[0], end[1], end[0], end[1]], start: end, end };
  const gap = Math.hypot((end[0] - start[0]) * width, (end[1] - start[1]) * height);
  if (gap >= Math.hypot(w, h) * 0.35) return { click: false, loop: false, rect, start, end };
  // 囲み・往復: 始点と終点は範囲を表さないので外接矩形の端を使う。丸は語より大きく描くので、上下を縮めて隣の行を拾わない
  const inset = (rect[3] - rect[1]) * 0.2;
  const inner: Box = [rect[0], rect[1] + inset, rect[2], rect[3] - inset];
  return { click: false, loop: true, rect: inner, start: [inner[0], inner[1]], end: [inner[2], inner[3]] };
}

/** 欄の外から始めても、この近さなら欄の中とみなす（ページ割合。サーバーの NEAR_FIELD と同じ） */
const NEAR_FIELD = 0.02;
/** 語のすぐ脇を押しても、この近さならその語とみなす */
const NEAR_WORD_PX = 8;
/** 両端の語をこれだけしかなぞっていなければ、かすっただけとみなす（語の幅の4分の1まで） */
const GRAZE_PX = 6;
/** 隣の行の中心までの残りがここまで減ったら、その行に届いたとみなす（サーバーの ROW_REACH と同じ） */
const ROW_REACH = 0.2;

const midY = (field: Field, line: number, x: number) => {
  const row = field.rows[line];
  return (yAt(row.top, x) + yAt(row.bottom, x)) / 2;
};

/**
 * 行の中で字がある高さ。字は行の下の線にそって並ぶ（罫線のない印刷の英文は、行の下の端にある）。
 * 行の真ん中で比べると、字のすぐ下をなぞった時に次の行になってしまう。
 */
const textY = (field: Field, line: number, x: number) => {
  const row = field.rows[line];
  const bottom = yAt(row.bottom, x);
  return bottom - (bottom - yAt(row.top, x)) * (field.rows_origin === 'ink' ? 0.25 : 0.4);
};

function rowAt(field: Field, p: Point): number {
  let best = 0;
  field.rows.forEach((_, i) => {
    if (Math.abs(p[1] - textY(field, i, p[0])) < Math.abs(p[1] - textY(field, best, p[0]))) best = i;
  });
  return best;
}

/** 始めの行から、上下にぶれただけでは隣の行へ移らない */
function reachedRow(field: Field, from: number, p: Point): number {
  let line = from;
  for (const step of [1, -1]) {
    for (let next = line + step; field.rows[next]; next += step) {
      const here = textY(field, next - step, p[0]);
      const there = textY(field, next, p[0]);
      if ((p[1] - (there - (there - here) * ROW_REACH)) * step < 0) break;
      line = next;
    }
  }
  return line;
}

export function unitsIn(field: Field, lines: LineUnits[], byChar: boolean): Unit[] {
  return lines.filter((l) => l.field_id === field.id && field.rows[l.line])
    .sort((a, b) => a.line - b.line)
    .flatMap((l) => (byChar && l.script !== 'ja' && l.atoms.length ? l.atoms : l.units).map(([x0, x1]) => ({ line: l.line, x0, x1 })));
}

/** 画面のこの点にある語。語のすぐ脇も含む */
export function wordAt(lines: LineUnits[], fields: Field[], p: Point, reach: number, byChar: boolean): Picked | null {
  let best: { picked: Picked; away: number } | null = null;
  for (const field of fields) {
    if (field.role !== 'answer' || !field.rows.length) continue;
    const line = rowAt(field, p);
    const row = field.rows[line];
    const [top, bottom] = [yAt(row.top, p[0]), yAt(row.bottom, p[0])];
    if (p[1] < top || p[1] > bottom + (bottom - top) * 0.2) continue;
    for (const u of unitsIn(field, lines, byChar)) {
      if (u.line !== line) continue;
      const away = Math.max(u.x0 - p[0], p[0] - u.x1, 0);
      if (away <= reach && (!best || away < best.away)) best = { picked: { field, units: [u] }, away };
    }
  }
  return best?.picked ?? null;
}

const overlapArea = (a: Box, b: Box) =>
  Math.max(0, Math.min(a[2], b[2]) - Math.max(a[0], b[0]) + 1e-4) * Math.max(0, Math.min(a[3], b[3]) - Math.max(a[1], b[1]) + 1e-4);

/**
 * なぞった語を決める。通った語は一部だけでも入り、語の間・行の外で離しても減らない。
 * 隣の語の端を数ピクセルかすっただけなら入れない。
 * 語の位置が分からない所（枠の外・字のない行）は null。そのときは範囲をサーバーに決めてもらう。
 */
export function pickWords(trace: Pick<Drag, 'path' | 'alt'>, lines: LineUnits[], fields: Field[], width: number, height: number): Picked | null {
  const g = readGesture(trace, width, height);
  if (g.click) return wordAt(lines, fields, g.end, NEAR_WORD_PX / width, trace.alt);
  const answers = fields.filter((f) => f.role === 'answer' && f.rows.length);
  const has = (f: Field, p: Point) => p[0] >= f.box[0] - NEAR_FIELD && p[0] <= f.box[2] + NEAR_FIELD && p[1] >= f.box[1] && p[1] <= f.box[3];
  const field = answers.find((f) => has(f, g.start))
    ?? answers.map((f) => ({ f, area: overlapArea(f.box, g.rect) })).filter((x) => x.area > 0).sort((a, b) => b.area - a.area)[0]?.f;
  if (!field) return null;
  const units = unitsIn(field, lines, trace.alt);

  if (g.loop) {
    const hits = touchedUnits(lines, [field], g.rect);
    const inside = units.map((u, i) => ({ u, i })).filter(({ u }) => hits.some((h) => h.line === u.line && Math.min(h.x1, u.x1) > Math.max(h.x0, u.x0)));
    if (inside.length) return { field, units: units.slice(inside[0].i, inside[inside.length - 1].i + 1) };
  }

  const startRow = rowAt(field, g.start);
  const endRow = reachedRow(field, startRow, g.end);
  if (!units.some((u) => u.line === startRow) || !units.some((u) => u.line === endRow)) return null;
  const forward = endRow > startRow || (endRow === startRow && g.end[0] >= g.start[0]);
  const [from, to] = forward
    ? [{ line: startRow, x: g.start[0] }, { line: endRow, x: g.end[0] }]
    : [{ line: endRow, x: g.end[0] }, { line: startRow, x: g.start[0] }];
  const graze = (u: Unit) => Math.min(GRAZE_PX / width, 0.25 * (u.x1 - u.x0));
  const first = units.findIndex((u) => u.line > from.line || (u.line === from.line && u.x1 - from.x >= graze(u)));
  const last = units.filter((u) => u.line < to.line || (u.line === to.line && to.x - u.x0 >= graze(u))).length - 1;
  if (first >= 0 && last >= first) return { field, units: units.slice(first, last + 1) };
  // 語の間や行の端だけをなぞった: いちばん近い1語
  const away = (u: Unit) => Math.max(u.x0 - g.end[0], g.end[0] - u.x1, 0);
  return { field, units: [units.filter((u) => u.line === endRow).reduce((a, b) => (away(b) < away(a) ? b : a))] };
}

/** 行ごとの、なぞった語の左端から右端まで */
function extents({ units }: Picked): Unit[] {
  const out: Unit[] = [];
  for (const u of units) {
    const row = out.find((o) => o.line === u.line);
    if (!row) out.push({ ...u });
    else {
      row.x0 = Math.min(row.x0, u.x0);
      row.x1 = Math.max(row.x1, u.x1);
    }
  }
  return out;
}

export const spansOf = (picked: Picked): Span[] =>
  extents(picked).map((e) => ({ ...e, underline_offset: null, chars: null, manual: true }));

/** サーバーが同じ語を選ぶ矩形と始点・終点。端は語の端、高さは行の真ん中に合わせる */
export function snapArgs(picked: Picked): { rect: Box; start: Point; end: Point } {
  const { field, units } = picked;
  const first = units[0];
  const last = units[units.length - 1];
  const start: Point = [first.x0, midY(field, first.line, first.x0)];
  const end: Point = [last.x1, midY(field, last.line, last.x1)];
  const row = field.rows[first.line];
  const pad = (yAt(row.bottom, first.x0) - yAt(row.top, first.x0)) * 0.1;
  return {
    start, end,
    rect: [Math.min(...units.map((u) => u.x0)), Math.min(start[1], end[1]) - pad, Math.max(...units.map((u) => u.x1)), Math.max(start[1], end[1]) + pad],
  };
}

/** 下線が、色の付いていた所と同じか */
export const sameRange = (target: Target, picked: Picked) => {
  const want = extents(picked);
  return target.field_id === picked.field.id && target.spans.length === want.length && want.every((w) =>
    target.spans.some((s) => s.line === w.line && Math.abs(s.x0 - w.x0) < 0.002 && Math.abs(s.x1 - w.x1) < 0.002));
};
