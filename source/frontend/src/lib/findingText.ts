/**
 * 指摘の1つの欄 ⇔ 紙の3か所（記号の横の1行・四角・その下）。
 * 四角で囲む行には、見えない印 BOX を付けておく。行のどこにあっても、その行を囲む。
 */
import { composeOnAnswer } from './onAnswer';
import type { IssueKind, IssueText } from '../types/contract';

/** 幅のない字（WORD JOINER）。紙には出さない */
export const BOX = '\u2060';

const bare = (s: string) => s.replaceAll(BOX, '');
const tidy = (lines: string[]) => bare(lines.join('\n')).trim();

/** 保存してある文を、1つの欄に出す形にする。うっかりは1文だけが刷られる */
export function joinFinding(kind: IssueKind, t: IssueText): string {
  const head = t.on_answer_auto ? composeOnAnswer(t.error_kind, t.corrected) : t.on_answer;
  if (kind === 'うっかり') return head;
  const box = t.rule.trim() ? t.rule.split('\n').map((l) => BOX + l).join('\n') : '';
  return [head, box, t.why].filter((s) => s.trim()).join('\n');
}

/** 囲む行の範囲（続いている分だけ）。なければ null */
export function boxRange(lines: string[]): [number, number] | null {
  const from = lines.findIndex((l) => l.includes(BOX) && bare(l).trim());
  if (from < 0) return null;
  let to = from;
  while (lines[to + 1]?.includes(BOX) && bare(lines[to + 1]).trim()) to += 1;
  return [from, to];
}

/** 欄に書いた物を、紙の3か所へ分ける */
export function splitFinding(kind: IssueKind, raw: string): Partial<IssueText> {
  const own = { error_kind: '', corrected: '', on_answer_auto: false };
  if (kind === 'うっかり') return { ...own, on_answer: bare(raw).replace(/\s*\n\s*/g, '').trim() };
  const lines = raw.replace(/\r/g, '').split('\n');
  const box = boxRange(lines);
  if (box) {
    const above = lines.slice(0, box[0]).map((l) => bare(l).trim()).filter(Boolean);
    return { ...own, on_answer: above.join(''), rule: tidy(lines.slice(box[0], box[1] + 1)), why: tidy(lines.slice(box[1] + 1)) };
  }
  // 減点なしは記号の横に「減点なし」と出るので、文は全部その下へ
  if (kind === '減点なし') return { ...own, on_answer: '', rule: '', why: tidy(lines) };
  const first = lines.findIndex((l) => bare(l).trim());
  return { ...own, on_answer: first < 0 ? '' : bare(lines[first]).trim(), rule: '', why: first < 0 ? '' : tidy(lines.slice(first + 1)) };
}

/** 選んでいる範囲の、頭の位置と、行の始まりと終わり。行末の改行しか選ばれていない行は数えない（⌥⇧↑ で選ぶと、前の行の改行が入る） */
export function pickedLines(raw: string, start: number, end: number): { start: number; from: number; to: number } {
  const lineAt = (pos: number) => raw.slice(0, pos).split('\n').length - 1;
  const empty = (at: number) => raw[at] === '\n' || raw[at] === BOX;
  let [a, b] = [start, end];
  while (a < b && empty(a)) a += 1;
  if (a === b) [a, b] = [start, start];      // 字は1つも選んでいない
  while (b > a && empty(b - 1)) b -= 1;
  return { start: a, from: lineAt(a), to: lineAt(b) };
}

/** 選んでいる行を囲む・囲むのをやめる。囲めるのは1か所なので、ほかの印は外す */
export function toggleBox(raw: string, begin: number, end: number): { text: string; caret: number } {
  const lines = raw.split('\n');
  const { start, from, to } = pickedLines(raw, begin, end);
  const boxed = lines.slice(from, to + 1).every((l) => l.includes(BOX));
  const col = bare(raw.slice(raw.lastIndexOf('\n', start - 1) + 1, start)).length;
  const next = lines.map((l, i) => (!boxed && i >= from && i <= to ? BOX : '') + bare(l));
  const before = next.slice(0, from).reduce((n, l) => n + l.length + 1, 0);
  return { text: next.join('\n'), caret: before + col + (boxed ? 0 : 1) };
}
