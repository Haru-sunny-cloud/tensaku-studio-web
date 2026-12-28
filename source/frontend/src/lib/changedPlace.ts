/** 元に戻す・やり直すで、どの設問が変わったか。変わった所へ動いて見せるために使う */
import type { Answer, Question } from '../types/contract';

/** その設問の紙を見せる合図。同じ設問でも紙が動くよう、出来事として知らせる（受けるのは AnswerCanvas） */
export const JUMP_TO_QUESTION = 'tensaku:jump-to-question';

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** 番号で突き合わせて、足された・消えた・変わった物 */
function changed<T>(before: T[], after: T[], idOf: (x: T) => string): T[] {
  const [old, now] = [new Map(before.map((x) => [idOf(x), x])), new Map(after.map((x) => [idOf(x), x]))];
  return [...before.filter((x) => !same(x, now.get(idOf(x)))), ...after.filter((x) => !old.has(idOf(x)))];
}

/** 変わった設問（設問の順）。notes は、講評・氏名・一言が変わったか */
export function changedPlace(before: Answer, after: Answer, questions: Question[]): { questions: string[]; notes: boolean } {
  const issues = new Map([...before.issues, ...after.issues].map((i) => [i.id, i.question_id]));
  const hit = new Set<string | null | undefined>([
    ...changed(before.issues, after.issues, (i) => i.id).map((i) => i.question_id),
    ...changed(before.judgements, after.judgements, (j) => j.item_id).map((j) => questions.find((q) => q.items.some((i) => i.id === j.item_id))?.id),
    ...changed(before.comments, after.comments, (c) => c.question_id).map((c) => c.question_id),
    ...changed(before.correct, after.correct, (id) => id),
    ...changed(before.nudges, after.nudges, (n) => `${n.kind}:${n.id}`).map((n) => (n.kind === 'mark' ? issues.get(n.id) : n.id)),
    ...changed(before.fields, after.fields, (f) => f.id).map((f) => f.question_id),
  ]);
  return {
    questions: questions.map((q) => q.id).filter((id) => hit.has(id)),
    notes: !same([before.overall, before.student, before.student_message], [after.overall, after.student, after.student_message]),
  };
}
