/** 欄全体への指摘（下線を引かない）。右の欄のボタンと、紙の左の余白と、「範囲を変える」の途中が使う */
import { useStudio, type PendingIssue } from './studioStore';
import { fieldsFromTop } from '../lib/fieldOrder';
import type { Answer, Field, Target } from '../types/contract';

const whole = (fieldId: string): Target => ({ field_id: fieldId, type: 'field', mark: 'bracket', spans: [], text: '', text_source: null });

/** その設問の答案全体へ、新しい指摘を付ける。もうあれば、それを開く */
export function openWhole(answer: Answer, key: string, questionId: string) {
  const s = useStudio.getState();
  const own = fieldsFromTop(answer.fields.filter((f) => f.role === 'answer' && !f.deleted && f.question_id === questionId));
  const isOwn = (t: Target) => t.type === 'field' && own.some((f) => f.id === t.field_id);
  const kept = answer.issues.find((i) => isOwn(i.target));
  const draft = s.unsavedDrafts[key]?.find((d) => isOwn(d.target));
  if (kept) s.selectIssue(kept.id);
  else if (draft) s.openDraft(draft.id);
  else if (own.length) s.startWholeField(own[0].id);
}

/** 「範囲を変える」の先が別の設問の欄なら、前の設問の区分と点は使えない（保存した後は、そのまま運ぶ） */
export const movedTo = (p: PendingIssue, questionId: string | null): PendingIssue =>
  (questionId && questionId !== p.question_id && !p.saving
    ? { ...p, question_id: questionId, item_id: null, section_id: null, deduction: null, chosen: false } : p);

/** 開いている指摘を、欄全体への指摘に替える */
export function turnWhole(field: Field) {
  const s = useStudio.getState();
  s.setRetarget(null);
  if (s.pending) useStudio.setState({ pending: { ...movedTo(s.pending, field.question_id), target: whole(field.id) } });
  else void s.patchSelected({ target: whole(field.id) });
}
