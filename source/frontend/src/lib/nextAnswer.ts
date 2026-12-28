/** 続きのページに文字で刷った「あなたの答案」を、紙の上でなぞって、指摘の下線を直す */
import type { Answer, Issue, LetterSpan, NextPageRun, Point } from '../types/contract';

/** runs の中の1字。run は runs の番号、at はその中の何字目か */
export interface Letter { run: number; at: number }

/** 押した所にいちばん近い字。どの行の高さにも掛からない所は、近い行にする */
export function letterAt(runs: NextPageRun[], [x, y]: Point): Letter | null {
  let best: { run: number; far: number } | null = null;
  runs.forEach((r, run) => {
    const up = Math.max(r.y0 - y, y - r.y1, 0);
    const side = Math.max(r.edges[0] - x, x - r.edges[r.edges.length - 1], 0);
    const far = up * 100 + side;
    if (!best || far < best.far) best = { run, far };
  });
  if (!best) return null;
  const { run } = best as { run: number };
  const { edges } = runs[run];
  const at = edges.findIndex((e, i) => i > 0 && x < e) - 1;
  return { run, at: at < 0 ? edges.length - 2 : at };
}

const JA = /[぀-ヿ㐀-鿿々]/;
const WORD = /[\p{L}\p{N}'’-]/u;

export interface Traced {
  fieldId: string;
  spans: LetterSpan[];
  /** 選んだ所の帯（紙に対する割合） */
  bands: { x0: number; x1: number; y0: number; y1: number }[];
}

/** なぞった字から、打った文の字の番号へ。英文は語の途中で切らない。欄をまたいだら、始めた欄の中だけ */
export function traced(runs: NextPageRun[], texts: (fieldId: string, line: number) => string, from: Letter, to: Letter): Traced | null {
  const [a, b] = from.run < to.run || (from.run === to.run && from.at <= to.at) ? [from, to] : [to, from];
  const fieldId = runs[from.run].field_id;
  const byLine = new Map<number, [number, number]>();
  runs.forEach((r, i) => {
    if (r.field_id !== fieldId || i < a.run || i > b.run) return;
    const start = r.start + (i === a.run ? a.at : 0);
    const end = r.start + (i === b.run ? b.at + 1 : r.edges.length - 1);
    const had = byLine.get(r.line);
    byLine.set(r.line, had ? [Math.min(had[0], start), Math.max(had[1], end)] : [start, end]);
  });
  const spans: LetterSpan[] = [];
  for (const [line, [start, end]] of [...byLine].sort((p, q) => p[0] - q[0])) {
    const text = texts(fieldId, line);
    let [s, e] = [start, Math.min(end, text.length)];
    while (s < e && /\s/.test(text[s])) s++;
    while (e > s && /\s/.test(text[e - 1])) e--;
    if (e <= s) continue;
    if (!JA.test(text)) {
      if (WORD.test(text[s])) while (s > 0 && WORD.test(text[s - 1])) s--;
      if (WORD.test(text[e - 1])) while (e < text.length && WORD.test(text[e])) e++;
    }
    spans.push({ line, chars: [s, e] });
  }
  if (!spans.length) return null;
  const bands = runs.flatMap((r) => {
    const own = r.field_id === fieldId ? spans.find((s) => s.line === r.line) : undefined;
    const s = own ? Math.max(own.chars[0] - r.start, 0) : 0;
    const e = own ? Math.min(own.chars[1] - r.start, r.edges.length - 1) : 0;
    return e > s ? [{ x0: r.edges[s], x1: r.edges[e], y0: r.y0, y1: r.y1 }] : [];
  });
  return { fieldId, spans, bands };
}

/** どの指摘の下線を直すか。「範囲を変える」の途中ならその指摘、ほかは、いま引いてある線がなぞった所にいちばん重なる物（開いている指摘を先に） */
export function tracedIssue(answer: Answer, questionId: string, t: Traced, selected: string | null, retarget: string | null): Issue | null {
  const own = answer.issues.filter((i) => i.question_id === questionId && i.target.type === 'spans' && i.target.mark === 'underline');
  const asked = answer.issues.find((i) => i.id === retarget && i.question_id === questionId);
  if (asked) return asked;
  const shared = (i: Issue) => (i.target.field_id !== t.fieldId ? 0 : i.target.spans.reduce((n, s) => {
    const to = t.spans.find((x) => x.line === s.line);
    return n + (to && s.chars ? Math.max(0, Math.min(to.chars[1], s.chars[1]) - Math.max(to.chars[0], s.chars[0])) : 0);
  }, 0));
  const open = own.find((i) => i.id === selected);
  if (open && shared(open)) return open;
  const best = own.reduce<Issue | null>((m, i) => (shared(i) > (m ? shared(m) : 0) ? i : m), null);
  return best ?? open ?? (own.length === 1 ? own[0] : null);
}
