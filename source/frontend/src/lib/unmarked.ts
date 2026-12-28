/**
 * まだ採点していない減点の設問。指摘がなければ満点になるので、点だけでは、確かめた満点と見分けられない。
 * ○・指摘・判定・短評がある設問と、白紙の設問は、採点した物とみなす。サーバーの `unmarked_questions()` と同じ決まりで、書き出しはサーバーが止める。
 */
import { hasContent, keyOf, useCurrent, useStudio, type Studio } from '../store/studioStore';
import { isBlank } from './paperScore';
import type { Answer, Question } from '../types/contract';

/** touched: まだ保存していない指摘・短評のある設問 */
export function unmarkedQuestions(questions: Question[], answer: Answer, touched: ReadonlySet<string> = new Set()): Set<string> {
  const judged = new Set(answer.judgements.map((j) => j.item_id));
  const marked = new Set([...answer.correct, ...touched, ...answer.issues.map((i) => i.question_id),
    ...answer.comments.filter((c) => c.body.trim()).map((c) => c.question_id)]);
  return new Set(questions.filter((q) => q.method === '減点' && !marked.has(q.id) && !q.items.some((i) => judged.has(i.id)) && !isBlank(q, answer)).map((q) => q.id));
}

type Kept = Pick<Studio, 'correctDrafts' | 'commentDrafts' | 'unsavedDrafts'>;

/** 「正しい」とした設問か。押した物は、サーバーの返事を待たずに見せる */
export const isCorrect = (s: Pick<Kept, 'correctDrafts'>, key: string, answer: Answer, questionId: string): boolean =>
  s.correctDrafts[`${key}/${questionId}`] ?? answer.correct.includes(questionId);

/** 保存前の ○・指摘・短評も含めて、いまの答案で数える。点のない書きかけは、返却PDFに入らないので「まだ」のまま */
export function unmarkedOf(s: Kept, projectId: string, answer: Answer, questions: Question[]): Set<string> {
  const key = keyOf(projectId, answer.id);
  const correct = questions.map((q) => q.id).filter((id) => isCorrect(s, key, answer, id));
  return unmarkedQuestions(questions, { ...answer, correct }, new Set([
    ...questions.map((q) => q.id).filter((id) => s.commentDrafts[`${key}/${id}`]?.body.trim()),
    ...(s.unsavedDrafts[key] ?? []).filter((d) => hasContent(d) && d.deduction !== null).map((d) => d.question_id),
  ]));
}

export function useUnmarked(): Set<string> {
  const { answer, assignment, project } = useCurrent();
  const correctDrafts = useStudio((s) => s.correctDrafts);
  const commentDrafts = useStudio((s) => s.commentDrafts);
  const unsavedDrafts = useStudio((s) => s.unsavedDrafts);
  if (!answer || !assignment || !project) return new Set();
  return unmarkedOf({ correctDrafts, commentDrafts, unsavedDrafts }, project.id, answer, assignment.questions);
}
