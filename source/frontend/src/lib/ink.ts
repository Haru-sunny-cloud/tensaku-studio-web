/**
 * 答案の紙に重ねる赤入れ。返却PDF から位置ごと取り出した物なので、開き直さなくても仕上がりがそのまま見える。
 * 直したばかりの所は次の組版（数秒）まで古いので、何が古いかをここで決める。
 */
import type { Answer, AnswerEnvelope, Build, Issue, IssueText, Nudge, OverallComment } from '../types/contract';
import { markOf, pointsOf } from './labels';

export interface InkText {
  x: number; y: number; w: number; size: number; font: 'zen' | 'inter' | 'noto';
  text: string; color: string; stroke: number | null;
  /** 記号と点。同じ語に付いた指摘が全部入る */
  marks?: string[];
  /** 説明・短評の行。指摘の文なら issue も付く */
  question?: string; issue?: string | null;
  subtotal?: string; verdict?: string; total?: boolean; overall?: boolean;
  /** つかんで動かせる説明のかたまり（text:設問・rest:設問） */
  block?: string;
}
export interface InkPath { d: string; stroke: string | null; width: number; fill: string | null; marks?: string[]; verdict?: string; block?: string }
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

/** drafts は、まだ送っていない書きかけの文（指摘の番号 → 文） */
export function freshness(ink: Ink, answer: Answer, drafts: (id: string) => IssueText | undefined): Freshness {
  const placed = new Set<string>();
  const written = new Set<string>();
  for (const issue of answer.issues) {
    const old = ink.snapshot.issues[issue.id];
    if (!old || !same(old.target, issue.target)) continue;
    placed.add(issue.id);
    if (old.kind === issue.kind && same(old.text, drafts(issue.id) ?? issue.text)) written.add(issue.id);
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
  if (issues.length === 1 && /[−-]\d+$/.test(out)) {
    const issue = env.answer.issues.find((i) => i.id === issues[0]);
    const points = issue && pointsOf(env.score, issue);
    if (points && /^−\d+$/.test(points)) out = out.replace(/[−-]\d+$/, points);
  }
  return out;
}
