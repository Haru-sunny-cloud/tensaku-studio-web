/**
 * 「直す」を押した後に、直す欄へカーソルを入れる。
 * 欄は data-focus="名前" で目印を付け、ここで確認（Check）から名前を決める。
 */
import { keyOf, useStudio } from '../store/studioStore';
import { holdOn } from './inOrder';
import { blankTexts } from './missingText';
import { joinOverall } from './overallText';
import type { Check, FocusKey } from '../types/contract';

const TEXT_CODES = ['MISSING_GLYPH', 'ISSUE_TEXT_MISSING'];

/** サーバーが指す欄 → 画面の欄の名前 */
const BY_KEY: Record<FocusKey, string> = {
  // 講評は1つの欄なので、どの部分の確認でも同じ欄へ移る
  'overall.reply': 'overall-text', 'overall.good': 'overall-text', 'overall.weak': 'overall-text',
  'overall.improve': 'overall-text', 'overall.next': 'overall-text',
  student_name: 'student-name', grader_name: 'grader', student_comment: 'student-message',
  'issue.corrected': 'issue-text', 'issue.on_answer': 'issue-text', 'issue.why': 'issue-text',
};

/** 「刷れない字があります: ～ U+200B」の字を取り出す */
const badChars = (message: string) => (/刷れない字があります[:：]\s*(.+)$/.exec(message)?.[1] ?? '')
  .split(/\s+/).filter(Boolean)
  .map((c) => (/^U\+[0-9A-F]+$/.test(c) ? String.fromCodePoint(parseInt(c.slice(2), 16)) : c));

/** いまの答案（下書きを含む）で、この確認を直す欄の名前。欄が無い確認は null */
export function focusName(check: Check): string | null {
  const { code, where, message } = check;
  // 指摘の欄は、下の「いま空いている欄」を先に見る
  if (where.focus_key && !where.focus_key.startsWith('issue.')) return BY_KEY[where.focus_key];
  // 枠を直して消す物。文に「講評欄」とあっても、講評の欄へは移らない
  if (code === 'FIELD_REQUIRED' || code === 'LAYOUT_UNCONFIRMED') return null;
  if (code === 'GRADER_REQUIRED') return 'grader';
  if (code === 'STUDENT_NAME_REQUIRED') return 'student-name';

  const s = useStudio.getState();
  if (!s.project || !s.answerId) return null;
  const key = keyOf(s.project.id, s.answerId);
  const answer = s.envelopes[key]?.answer;
  if (!answer) return null;
  const bad = badChars(message);
  const has = (text: string) => bad.some((c) => text.includes(c));

  if (code === 'NEEDS_TRANSCRIPTION' || (code === 'MISSING_GLYPH' && !where.issue_id && where.field_id)) {
    const field = answer.fields.find((f) => (where.field_id ? f.id === where.field_id
      : f.role === 'answer' && !f.deleted && f.question_id === where.question_id));
    return field ? `transcript-${field.id}` : null;
  }

  if (where.issue_id) {
    const issue = answer.issues.find((i) => i.id === where.issue_id);
    if (!issue) return null;
    if (!TEXT_CODES.includes(code)) return where.focus_key ? BY_KEY[where.focus_key] : null;
    return 'issue-text';
  }

  if (where.question_id) {
    if (!TEXT_CODES.includes(code) || /問題文/.test(message)) return null;
    return `comment-body-${where.question_id}`;
  }

  // 設問に結ばれない物: 講評・氏名・一言・添削者の姓
  const overall = s.overallDrafts[key] ?? answer.overall;
  const info = s.answerDrafts[key];
  const student = info?.student ?? answer.student;
  if (code.startsWith('OVERALL')) return 'overall-text';
  if (bad.length) {
    if (has(joinOverall(overall))) return 'overall-text';
    if (has(student.name)) return 'student-name';
    if (has(s.settings?.grader_surname ?? '')) return 'grader';
    if (has(info?.student_message ?? answer.student_message)) return 'student-message';
  }
  if (/添削者|姓/.test(message) && !/氏名|名前/.test(message)) return 'grader';
  if (/氏名/.test(message)) return 'student-name';
  if (/生徒からの一言/.test(message)) return 'student-message';
  if (/講評/.test(message)) return 'overall-text';
  return null;
}

/** 「説明が書かれていない指摘があります」を、実際に空いている欄の名前にする */
export function namedMissing(check: Check): Check {
  const { answer_id, issue_id } = check.where;
  const s = useStudio.getState();
  const aid = answer_id ?? s.answerId;
  if (check.code !== 'ISSUE_TEXT_MISSING' || !issue_id || !s.project || !aid) return check;
  const key = keyOf(s.project.id, aid);
  const issue = s.envelopes[key]?.answer.issues.find((i) => i.id === issue_id);
  if (!issue) return check;
  const labels = [...new Set(blankTexts(issue.kind, s.issueDrafts[`${key}/${issue.id}`] ?? issue.text).map((m) => m.label))];
  if (!labels.length) return check;
  return {
    ...check,
    message: check.message.replace(/(説明|直した形|文)が書かれていない指摘があります/, `${labels.join('・')}が書かれていない指摘があります`),
  };
}

/** 画面が出そろうのを少し待って、その欄にカーソルを入れる */
export function focusField(name: string | null) {
  if (!name) return;
  let tries = 0;
  const release = holdOn();      // 移る間に打った字は、その欄に入れる
  const attempt = () => {
    const el = document.querySelector<HTMLElement>(`[data-focus="${CSS.escape(name)}"]`);
    if (!el) {
      if (++tries < 40) window.setTimeout(attempt, 50);
      else release();
      return;
    }
    for (let d = el.closest('details'); d; d = d.parentElement?.closest('details') ?? null) d.open = true;
    el.focus({ preventScroll: true });
    el.scrollIntoView({ block: 'nearest' });
    release();
  };
  // 閉じるダイアログが元の場所へフォーカスを戻すので、その後にする
  window.setTimeout(attempt, 60);
}
