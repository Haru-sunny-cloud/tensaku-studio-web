/**
 * 答案の紙に重ねる赤入れ。返却PDF から位置ごと取り出した物なので、開き直さなくても仕上がりがそのまま見える。
 * 直したばかりの所は次の組版（数秒）まで古いので、何が古いかをここで決める。
 */
import type { Answer, AnswerEnvelope, Build, Issue, IssueText, Nudge, OverallComment, Target } from '../types/contract';
import { markOf, pointsOf } from './labels';

export interface InkText {
  x: number; y: number; w: number; size: number; font: 'zen' | 'inter' | 'noto';
  text: string; color: string; stroke: number | null;
  /** 記号と点。同じ語に付いた指摘が全部入る */
  marks?: string[];
  /** 説明・短評の行。指摘の文なら issue も付く */
  question?: string; issue?: string | null;
  subtotal?: string; verdict?: string; total?: boolean; praise?: boolean; overall?: boolean;
  /** つかんで動かせる説明のかたまり（text:設問・rest:設問） */
  block?: string;
}
export interface InkPath { d: string; stroke: string | null; width: number; fill: string | null; marks?: string[]; verdict?: string; /** 判定印ではなく、ほめ言葉の枠 */ word?: boolean; praise?: boolean; block?: string }
export interface InkPage { width: number; height: number; texts: InkText[]; paths: InkPath[] }
type Kept = Pick<Issue, 'target' | 'kind' | 'deduction' | 'item_id' | 'section_id' | 'question_id' | 'text'>;
export interface Ink {
  pages: InkPage[];
  snapshot: { issues: Record<string, Kept>; comments: Record<string, string>; overall: OverallComment; nudges?: Nudge[] };
}

/** 中身が同じか（キーの並びは問わない） */
export function same(a: unknown, b: unknown): boolean {
  if (a === b) return true;
  if (typeof a !== 'object' || typeof b !== 'object' || !a || !b) return false;
  const x = a as Record<string, unknown>;
  const y = b as Record<string, unknown>;
  return Object.keys({ ...x, ...y }).every((k) => same(x[k] ?? null, y[k] ?? null));
}

export interface Freshness {
  /** 下線の場所が、紙の赤入れのままの指摘（同じ所に記号が並ぶ指摘は、全部がそのままの時だけ） */
  placed: Set<string>;
  /** 文も紙の赤入れのままの指摘 */
  written: Set<string>;
}

/** 紙に刷る形だけ。語句の控えと、手で動かした印は刷らない */
const drawn = ({ text: _, text_source: __, spans, ...rest }: Target) => ({ ...rest, spans: spans.map(({ manual: ___, ...s }) => s) });

/**
 * drafts は、まだ送っていない書きかけの文（指摘の番号 → 文）。
 * settled は、この紙が今の内容で組んだ物の時。下線が重なる指摘は、紙では1本にまとまるので場所が違ったままになるが、文はもう古くない。
 */
export function freshness(ink: Ink, answer: Answer, drafts: (id: string) => IssueText | undefined, settled = false): Freshness {
  const placed = new Set<string>();
  const written = new Set<string>();
  for (const issue of answer.issues) {
    const old = ink.snapshot.issues[issue.id];
    if (!old) continue;
    const text = drafts(issue.id) ?? issue.text;
    const still = same(drawn(old.target), drawn(issue.target));
    if (still) placed.add(issue.id);
    if (settled ? same(text, issue.text) : still && old.kind === issue.kind && same(old.text, text)) written.add(issue.id);
  }
  // 記号は、同じ語の指摘の分がひと続きの字で刷られる。1つでも動いたら、全部をその場で描き直す
  for (const page of ink.pages) {
    for (const { marks } of page.texts) {
      if (marks && !marks.every((id) => placed.has(id))) for (const id of marks) placed.delete(id);
    }
  }
  return { placed, written };
}

/** つかんで動かせる赤入れの名前（種類:番号）。記号と点は、並んだ指摘をまとめて1つ */
export const grabKey = (t: Pick<InkText, 'marks' | 'block'>): string | null => t.block ?? (t.marks?.length ? `mark:${t.marks[0]}` : null);
export const nudgeKey = (n: Pick<Nudge, 'kind' | 'id'>) => `${n.kind}:${n.id}`;

/** 紙に出ている赤入れを、いまの場所まであと何 pt ずらすか。動かした後、組み直したものが届くまでの間だけ 0 でなくなる */
export function pendingShift(ink: Ink, answer: Answer): (key: string | null) => [number, number] {
  const now = new Map(answer.nudges.map((n) => [nudgeKey(n), n]));
  const old = new Map((ink.snapshot.nudges ?? []).map((n) => [nudgeKey(n), n]));
  return (key) => {
    if (!key) return [0, 0];
    const [a, b] = [now.get(key), old.get(key)];
    return [(a?.dx ?? 0) - (b?.dx ?? 0), (a?.dy ?? 0) - (b?.dy ?? 0)];
  };
}

const POINTS = /(?:[−-]\d+|＋\d+(?:\/\d+)?)$/;

/** 指摘が増えて記号がずれた時は、組み直すのを待たずに、同じ場所で字だけ替える */
export function relabel(text: string, issues: string[], build: Build, env: AnswerEnvelope): string {
  let out = text;
  for (const id of issues) {
    const issue = env.answer.issues.find((i) => i.id === id);
    const before = build.marks[id];
    if (!issue || !before || !out.includes(before)) continue;
    const now = markOf(env.score, issue);
    if (now && now !== before) out = out.replace(before, now);
  }
  // 点の字は「−2」「＋0/6」「＋3」
  if (issues.length === 1 && POINTS.test(out)) {
    const issue = env.answer.issues.find((i) => i.id === issues[0]);
    const points = issue && pointsOf(env.score, issue);
    if (points && POINTS.test(points)) out = out.replace(POINTS, points);
  }
  return out;
}

/** 「→8ページに続く」（続きの所へ）と、続きの頭の「問1の続き」（元の設問へ）。どちらも組版が入れた行で、直す文ではない */
export function linkOf(page: InkPage, t: InkText): 'rest' | 'home' | null {
  if (!t.question || t.issue || t.stroke !== null) return null;
  if (/^→(\d+ページ|このページの下)に続く$/.test(t.text)) return 'rest';
  const head = t.block === `rest:${t.question}` && !page.texts.some((x) => x.block === t.block && x.y < t.y - 1);
  return head && t.text === `${t.question.includes('問') ? '' : '問'}${t.question}の続き` ? 'home' : null;
}

/** その設問の説明の続きが始まる所（紙に対する割合）。別紙に続く時は、別紙の題の所 */
export function restSpot(ink: Ink, build: Build, question: string): { page: number; x: number; y: number } | null {
  for (const [n, page] of ink.pages.entries()) {
    const first = page.texts.filter((t) => t.block === `rest:${question}`).sort((a, b) => a.y - b.y)[0];
    if (first) return { page: n + 1, x: first.x / page.width, y: first.y / page.height };
  }
  const head = build.next_page?.find((p) => p.question_id === question);
  return head ? { page: head.page, x: head.title[0], y: head.title[1] } : null;
}

/** 続きの所を見せる合図（detail は設問の番号）。受けるのは AnswerCanvas */
export const JUMP_TO_REST = 'tensaku:jump-to-rest';
