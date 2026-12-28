import type {
  Answer, AnswerStatus, Assignment, Field, FieldRole, Issue, Method, Project, Question, Score,
} from '../types/contract';

const serial = (id: string) => id.replace(/^a/, '');

type Named = Pick<Answer, 'id' | 'source_name'>;

const fileKey = (name: string) => name.normalize('NFC').toLowerCase();

/**
 * 画面の呼び名は、入れたファイルの名前。案件の中に同じ名前があるときだけ、並び順で (1)(2) を付ける。
 * 書き出すファイルの名前と一致させるため、サーバーの file_names と同じ数え方をする。
 */
export function answerLabel(a: Named, all: Named[]): string {
  const total = new Map<string, number>();
  for (const x of all) total.set(x.source_name, (total.get(x.source_name) ?? 0) + 1);
  const seen = new Map<string, number>();
  const used = new Set<string>();
  for (const x of all) {
    let name = x.source_name.replace(/[/\\:\x00-\x1f]/g, '');
    if (total.get(x.source_name)! > 1) {
      seen.set(x.source_name, (seen.get(x.source_name) ?? 0) + 1);
      name += ` (${seen.get(x.source_name)})`;
    }
    const base = name;
    for (let n = 2; used.has(fileKey(name)); n++) name = `${base} (${n})`;
    used.add(fileKey(name));
    if (x.id === a.id) return name || `答案${serial(a.id)}`;
  }
  return a.source_name || `答案${serial(a.id)}`;
}

/** 画面だけの呼び名。同じ名前のファイルが並ぶ課題では、氏名が入っていれば氏名で見分ける。書き出すファイルの名前には使わない */
export function screenLabel(a: Named & Pick<Answer, 'student'>, all: Named[]): string {
  const twin = all.some((x) => x.id !== a.id && x.source_name === a.source_name);
  return (twin && a.student.name.trim()) || answerLabel(a, all);
}

export const statusLabel: Record<AnswerStatus, { icon: string; text: string }> = {
  not_started: { icon: '○', text: '未着手' },
  editing: { icon: '●', text: '作業中' },
  exported: { icon: '✓', text: '書き出し済み' },
};

export const roleLabel: Record<FieldRole, string> = {
  answer: '解答欄',
  score: '得点欄',
  total: '総得点欄',
  grader: '添削者欄',
  overall: '講評欄',
  message: '一言欄',
  number: '小問番号',
  name: '記名欄',
  note: '注意書き',
};

/** 採点の方法の、画面での呼び名。保存する値（一致）は変えない */
export const methodLabel: Record<Method, string> = { 加点: '加点', 減点: '減点', 一致: '○×' };

export function assignmentOf(project: Project | null, answer: Answer | null | undefined): Assignment | null {
  if (!project || !answer) return null;
  return project.assignments.find((a) => a.id === answer.assignment_id) ?? null;
}

/** この数までなら「足された枠だけ」を確かめてもらう */
const FEW_FIELDS = 5;

/** ほかは確かめてあって、足された（または位置が変わった）数個の枠だけが未確認のときの、その枠 */
export function addedFields(answer: Answer): Field[] {
  if (answer.layout_status !== 'review') return [];
  const active = answer.fields.filter((f) => !f.deleted);
  const open = active.filter((f) => !f.confirmed);
  return open.length <= FEW_FIELDS && open.length < active.length ? open : [];
}

/** この指摘で引ける点の上限（サーバーの決まりと同じ: 項目の配点 → 区分の配点 → 設問の配点） */
export function deductionLimit(q: Question, itemId: string | null, sectionId: string | null): number {
  const item = q.items.find((i) => i.id === itemId);
  if (item) return item.points;
  return q.sections.find((s) => s.id === sectionId)?.max_points ?? q.max_points;
}

/** 人が書いた題か。題のない短評には、設問の名前が入っている */
export const isOwnTitle = (title: string, q: Question) =>
  !!title.trim() && ![q.title, q.id].some((n) => n.trim().replace(/^問/, '') === title.trim().replace(/^問/, ''));
export const questionName = (q: Question | undefined, id: string) => q?.title || `問${id}`;

export function fieldName(field: Field, assignment: Assignment | null): string {
  const q = assignment?.questions.find((x) => x.id === field.question_id);
  const role = roleLabel[field.role];
  return field.question_id ? `${questionName(q, field.question_id)} ${role}` : role;
}

/** Score の辞書を指摘から引く（記号・点の表示はサーバーの値だけを使う） */
export function lookupByIssue(map: Record<string, string> | undefined, issue: Issue): string {
  if (!map) return '';
  const keys = [issue.id, issue.item_id, issue.extra_id];
  for (const k of keys) {
    if (!k) continue;
    const v = map[k] ?? map[`${issue.question_id}/${k}`];
    if (v !== undefined) return v;
  }
  return '';
}

export const markOf = (score: Score | null | undefined, issue: Issue) => lookupByIssue(score?.marks, issue);
export const pointsOf = (score: Score | null | undefined, issue: Issue) => lookupByIssue(score?.issue_points, issue);

export const deductionText = (issue: { kind: string; deduction: number }) =>
  issue.deduction > 0 ? `−${issue.deduction}` : issue.kind === '減点なし' ? '減点なし' : '0';

/** 読む順（設問 → 欄 → 行 → 横位置） */
export function sortIssues(issues: Issue[], assignment: Assignment | null): Issue[] {
  const order = new Map((assignment?.questions ?? []).map((q, i) => [q.id, i]));
  return [...issues].sort((a, b) => {
    const qa = order.get(a.question_id) ?? 999;
    const qb = order.get(b.question_id) ?? 999;
    if (qa !== qb) return qa - qb;
    if (a.target.field_id !== b.target.field_id) return a.target.field_id.localeCompare(b.target.field_id);
    const sa = a.target.spans[0];
    const sb = b.target.spans[0];
    return (sa?.line ?? -1) - (sb?.line ?? -1) || (sa?.x0 ?? 0) - (sb?.x0 ?? 0);
  });
}

export function pageOfIssue(answer: Answer, issue: Issue): number | null {
  return answer.fields.find((f) => f.id === issue.target.field_id)?.page ?? null;
}

export function uuid(): string {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) return crypto.randomUUID();
  return 'xxxxxxxx-xxxx-4xxx-8xxx-xxxxxxxxxxxx'.replace(/x/g, () => Math.floor(Math.random() * 16).toString(16));
}
