import type { Box, Field, LineEq, LineUnits, Point, Row, Span, Target } from '../types/contract';

export const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

export const yAt = (line: LineEq, x: number) => line[0] + line[1] * x;

export const rectFrom = (a: Point, b: Point): Box => [
  Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1]),
];

export function rowOf(field: Field | undefined, line: number): Row | null {
  return field?.rows[line] ?? null;
}

/** 下線の y（ページ割合）。下の罫線 + 差。行がなければ欄の下端を使う。 */
export function underlineY(field: Field | undefined, span: Span, x: number): number {
  const offset = span.underline_offset ?? -0.004;
  const row = rowOf(field, span.line);
  if (row) return yAt(row.bottom, x) + offset;
  return (field?.box[3] ?? 0) + offset;
}

export function spanTopY(field: Field | undefined, span: Span, x: number): number {
  const row = rowOf(field, span.line);
  if (row) return yAt(row.top, x);
  return (field?.box[1] ?? underlineY(field, span, x) - 0.025);
}

/** 点がいちばん近い行の番号 */
export function nearestLine(field: Field, p: Point): number {
  let best = 0;
  let bestDistance = Infinity;
  field.rows.forEach((row, i) => {
    const top = yAt(row.top, p[0]);
    const bottom = yAt(row.bottom, p[0]);
    const d = p[1] >= top && p[1] <= bottom ? 0 : Math.min(Math.abs(p[1] - top), Math.abs(p[1] - bottom));
    if (d < bestDistance) {
      best = i;
      bestDistance = d;
    }
  });
  return best;
}

/** ドラッグ中の点灯用。保存される範囲はサーバーの snap が決める。 */
export function touchedUnits(lines: LineUnits[], fields: Field[], rect: Box) {
  const hits: { field: Field; line: number; x0: number; x1: number }[] = [];
  const isClick = rect[2] - rect[0] < 0.004 && rect[3] - rect[1] < 0.004;
  for (const l of lines) {
    const field = fields.find((f) => f.id === l.field_id);
    const row = rowOf(field, l.line);
    if (!field || !row) continue;
    for (const [x0, x1] of l.units) {
      const mid = (x0 + x1) / 2;
      const top = yAt(row.top, mid);
      const bottom = yAt(row.bottom, mid);
      if (isClick) {
        if (rect[0] >= x0 && rect[0] <= x1 && rect[1] >= top && rect[1] <= bottom) {
          hits.push({ field, line: l.line, x0, x1 });
        }
        continue;
      }
      const core = (bottom - top) * 0.25;
      if (rect[3] < top + core || rect[1] > bottom - core * 0.4) continue;
      const overlap = Math.min(x1, rect[2]) - Math.max(x0, rect[0]);
      if (overlap / Math.max(x1 - x0, 1e-6) >= 0.5) hits.push({ field, line: l.line, x0, x1 });
    }
  }
  return hits;
}

/** 下線の端を別の行まで引っ張ったときの区間を作る */
export function reshapeSpans(
  field: Field,
  target: Target,
  end: 'start' | 'end',
  p: Point,
  units: LineUnits[],
): Span[] {
  const spans = [...target.spans].sort((a, b) => a.line - b.line);
  if (spans.length === 0) return spans;
  const first = spans[0];
  const last = spans[spans.length - 1];
  const extent = (line: number): [number, number] => {
    const known = spans.find((s) => s.line === line);
    const u = units.find((l) => l.field_id === field.id && l.line === line);
    if (u && u.units.length) return [u.units[0][0], u.units[u.units.length - 1][1]];
    return known ? [known.x0, known.x1] : [field.box[0] + 0.005, field.box[2] - 0.005];
  };
  const x = clamp(p[0], field.box[0], field.box[2]);
  const pointerLine = field.rows.length ? nearestLine(field, p) : first.line;
  const from = end === 'start' ? Math.min(pointerLine, last.line) : first.line;
  const to = end === 'end' ? Math.max(pointerLine, first.line) : last.line;
  const next: Span[] = [];
  for (let line = from; line <= to; line++) {
    const known = spans.find((s) => s.line === line);
    let [x0, x1] = extent(line);
    if (line === first.line && !(end === 'start')) x0 = first.x0;
    if (line === last.line && !(end === 'end')) x1 = last.x1;
    if (line === from && end === 'start') x0 = x;
    if (line === to && end === 'end') x1 = x;
    if (x1 - x0 < 0.006) {
      if (end === 'start') x0 = x1 - 0.006;
      else x1 = x0 + 0.006;
    }
    next.push({
      line, x0, x1,
      underline_offset: known?.underline_offset ?? first.underline_offset,
      chars: null,
      manual: true,
    });
  }
  return next;
}
