/** 満点の設問の短評に、決まった文をまとめて入れるときの、入れる設問の選び方 */
import type { Question, Score } from '../types/contract';

export const FULL_MARK = '正しく書けています。';

/**
 * 満点で、短評がまだ空の設問。採点の残る設問・書きかけの指摘がある設問・まだ「正しい」としていない減点の設問は、満点と決まっていないので入れない。
 * bodyOf は、書きかけを含むいまの短評。unsettled は、まだ保存していない指摘のある設問と、まだ採点していない減点の設問。
 */
export function fullMarkQuestions(
  questions: Question[], score: Score | null | undefined,
  bodyOf: (questionId: string) => string, unsettled: ReadonlySet<string> = new Set(),
): string[] {
  if (!score) return [];
  const ungraded = new Set(score.ungraded_item_ids);
  return questions.filter((q) => {
    const own = score.questions.find((s) => s.question_id === q.id);
    if (!own || own.subtotal !== own.max_points || bodyOf(q.id).trim() || unsettled.has(q.id)) return false;
    return !q.items.some((i) => ungraded.has(i.id));
  }).map((q) => q.id);
}
