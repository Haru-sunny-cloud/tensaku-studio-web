/**
 * 「直す所」の並べ方と数え方。確かめていない枠と、まだ採点していない設問は、答案ごとに1行にまとめて1件と数える。
 * 見せ方だけの物。書き出しを止めるかどうかは、まとめる前の確認で決める。
 */
import type { Check } from '../types/contract';

/** count は、1行にまとめた数。まとめていない行には付かない */
export type ShownCheck = Check & { count?: number };

const GROUPED: Record<string, (all: Check[]) => ShownCheck> = {
  LAYOUT_UNCONFIRMED: (all) => {
    // 押したときは、いちばん前のページの枠へ移る
    const first = all.reduce((a, b) => ((b.where.page ?? Infinity) < (a.where.page ?? Infinity) ? b : a));
    return { ...first, message: `枠を確かめてください・${all.length}か所`, fix: '', count: all.length };
  },
  // 1つの設問に項目がいくつもあると、同じ文が続く。押したときは、最初の設問へ移る
  UNGRADED_ITEM: (all) => {
    const count = new Set(all.map((c) => c.where.question_id)).size;
    return count > 1 ? { ...all[0], message: `まだ採点していない設問があります・${count}問`, fix: '', count } : all[0];
  },
};

export function groupChecks(checks: Check[]): ShownCheck[] {
  const groups = new Map<string, Check[]>();
  const nameOf = (c: Check) => `${c.code}|${c.where.answer_id ?? ''}`;
  for (const c of checks) if (GROUPED[c.code]) groups.set(nameOf(c), [...(groups.get(nameOf(c)) ?? []), c]);
  return checks.flatMap((c) => {
    if (!GROUPED[c.code]) return [c];
    const all = groups.get(nameOf(c))!;
    return all[0] === c ? [GROUPED[c.code](all)] : [];
  });
}
