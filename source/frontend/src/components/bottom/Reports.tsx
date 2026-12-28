/** 確認・警告 / 指摘の一覧 / 得点内訳 / 答案転記 */
import { ArrowRight, CircleAlert } from 'lucide-react';
import { keyOf, useCurrent, useStudio } from '../../store/studioStore';
import { assignmentOf, deductionText, fieldName, markOf, pageOfIssue, pointsOf, questionName, sortIssues } from '../../lib/labels';
import { readableCheck } from '../../lib/buildError';
import { focusField, focusName, namedMissing } from '../../lib/focusCheck';
import type { AnswerEnvelope, Check, Project } from '../../types/contract';
import { Input, Notice, cx } from '../../ui';

const ROW = 'flex w-full cursor-pointer gap-2 rounded-lg p-2 text-left hover:bg-(--t3-row-hover)';
const MUTED = 'text-(--t3-muted-on-gray)';

/** 「直す」の印。赤は使わない */
const WarnIcon = () => <CircleAlert size={16} aria-hidden className="mr-1 inline-block shrink-0 align-[-.2em] text-(--t3-warn)" />;

interface ShownCheck { check: Check; label: string; message: string }

/** 警告の場所を「設問・記号・語句」にする。点の警告は、文の頭の内部番号から場所を引く */
function resolveCheck(check: Check, project: Project | null, env: AnswerEnvelope | undefined): ShownCheck {
  const assignment = assignmentOf(project, env?.answer);
  if (!env || !assignment) return { check, label: '', message: check.message };
  const where = { ...check.where };
  let message = check.message;

  if (!where.issue_id && !where.question_id) {
    const head = /^([^:：・]+)(?:[:：]\s*|・)/.exec(message);
    if (head) {
      const ref = head[1].trim();
      const issue = env.answer.issues.find((i) => i.extra_id === ref || i.item_id === ref);
      const question = assignment.questions.find((q) => q.id === (issue?.question_id ?? ref) || q.items.some((i) => i.id === ref));
      if (question) {
        where.question_id = question.id;
        where.issue_id = issue?.id ?? null;
        message = message.slice(head[0].length);
      }
    }
  }

  const issue = env.answer.issues.find((i) => i.id === where.issue_id);
  const questionId = issue?.question_id ?? where.question_id;
  const field = env.answer.fields.find((f) => f.id === (issue?.target.field_id ?? where.field_id));
  if (issue && field) where.page = field.page;
  const parts: string[] = [];
  if (questionId) parts.push(questionName(assignment.questions.find((q) => q.id === questionId), questionId));
  if (issue) {
    parts.push(markOf(env.score, issue) || '（記号なし）');
    parts.push(issue.target.text ? `“${issue.target.text}”` : issue.target.type === 'field' ? '答案全体' : '');
  } else if (field) parts.push(fieldName(field, null));
  if (field && !issue) parts.push(`${field.page}ページ`);
  return { check: { ...check, where }, label: parts.filter(Boolean).join(' '), message };
}

/** 書き出し前の確認の場所へ移動する */
export async function goToCheck(check: Check) {
  const s = useStudio.getState();
  const w = check.where;
  if (w.answer_id && w.answer_id !== s.answerId) await useStudio.getState().openAnswer(w.answer_id);
  const actions = useStudio.getState();
  const code = check.code;
  const name = focusName(check);
  if (w.issue_id) {
    // 枠を直している間は、指摘の編集欄が出ない
    if (actions.mode === 'adjust') actions.setMode('annotate');
    useStudio.getState().selectIssue(w.issue_id);
  } else if (w.question_id) actions.setActiveQuestion(w.question_id);
  if (w.page) actions.setPage(w.page);
  if (name === 'grader') {
    actions.setModal('settings');
  } else if (!w.issue_id && name && /^(overall|student)-/.test(name)) {
    actions.openNotes(true);
  } else if (code === 'NEEDS_TRANSCRIPTION' || name?.startsWith('transcript-')) {
    openTranscript(check, name);
  } else if (code === 'FIELD_REQUIRED' || code === 'LAYOUT_UNCONFIRMED') {
    actions.setMode('adjust');
    if (w.field_id) actions.selectField(w.field_id);
    if (w.page) actions.setPage(w.page);
  }
  focusField(name);
}

/** 生徒が書いた文は、設問の行を開いた中にある */
function openTranscript(check: Check, name: string | null) {
  const s = useStudio.getState();
  const answer = s.project && s.answerId ? s.envelopes[keyOf(s.project.id, s.answerId)]?.answer : undefined;
  const id = check.where.question_id ?? answer?.fields.find((f) => name === `transcript-${f.id}`)?.question_id;
  if (id) s.openQuestion(id);
}

/** 直す欄が右のカードの「講評・氏名」にある確認か */
const inNotes = ({ code, where }: Check) => code === 'STUDENT_NAME_REQUIRED' || code.startsWith('OVERALL')
  || (code === 'MISSING_GLYPH' && !where.issue_id && !where.question_id);

export async function jumpTo(check: Check) {
  const { answer_id, page } = check.where;
  if (answer_id && answer_id !== useStudio.getState().answerId) await useStudio.getState().openAnswer(answer_id);
  const s = useStudio.getState();
  const name = focusName(check);
  if (name === 'grader') s.setModal('settings');
  else if (name?.startsWith('transcript-') || check.code === 'NEEDS_TRANSCRIPTION') openTranscript(check, name);
  else if (inNotes(check)) s.openNotes(true);
  else if (name?.startsWith('comment-body-') && check.where.question_id) s.openQuestion(check.where.question_id);
  else {
    await goToCheck(check);
    return;
  }
  if (page) s.setPage(page);
  focusField(name);
}

export function useAllChecks(): Check[] {
  const { env, key } = useCurrent();
  const build = useStudio((s) => s.builds[key]);
  const own = env?.checks ?? [];
  const composed = build?.up_to_date ? build.last_success?.checks ?? [] : build?.current?.checks ?? [];
  const seen = new Set(own.map((c) => `${c.code}|${c.message}`));
  return [...own, ...composed.filter((c) => !seen.has(`${c.code}|${c.message}`))].map(readableCheck);
}
