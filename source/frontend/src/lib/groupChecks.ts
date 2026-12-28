/**
 * 「直す所」の並べ方と数え方。確かめていない枠は、答案ごとに1行にまとめて1件と数える。
 * 見せ方だけの物。書き出しを止めるかどうかは、まとめる前の確認で決める。
 */
import type { Check } from '../types/contract';

/** count は、1行にまとめた数。まとめていない行には付かない */
export type ShownCheck = Check & { count?: number };

const UNCONFIRMED = 'LAYOUT_UNCONFIRMED';

export function groupChecks(checks: Check[]): ShownCheck[] {
  const frames = new Map<string, Check[]>();
  for (const c of checks) {
    if (c.code !== UNCONFIRMED) continue;
    const id = c.where.answer_id ?? '';
    frames.set(id, [...(frames.get(id) ?? []), c]);
  }
  const placed = new Set<string>();
  return checks.flatMap((c): ShownCheck[] => {
    if (c.code !== UNCONFIRMED) return [c];
    const id = c.where.answer_id ?? '';
    if (placed.has(id)) return [];
    placed.add(id);
    const all = frames.get(id)!;
    // 押したときは、いちばん前のページの枠へ移る
    const first = all.reduce((a, b) => ((b.where.page ?? Infinity) < (a.where.page ?? Infinity) ? b : a));
    return [{ ...first, message: `枠を確かめてください・${all.length}か所`, fix: '', count: all.length }];
  });
}
