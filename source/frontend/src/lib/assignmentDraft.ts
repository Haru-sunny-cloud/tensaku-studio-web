/** 課題を作る・直す画面の入力と、サーバーへ送る形との行き来 */
import type { Assignment, AssignmentInput, Method, Question, QuestionType, SheetReading } from '../types/contract';
import { methodLabel } from './labels';

export const MAX_QUESTIONS = 60;

export interface SectionRow {
  /** 画面の中だけの番号。区分の名前を直しても、項目との結び付きがずれないようにする */
  key: number;
  /** 保存済みの区分ID。新しい区分は空 */
  id: string;
  name: string;
  max: string;
}

export interface ItemRow {
  key: number;
  id: string;
  label: string;
  points: string;
  /** 結び付く区分の key */
  section: number | null;
  /** 保存してある内容と点。画面に出していない間は、これが残る */
  saved?: { label: string; points: number };
}

export interface QuestionRow {
  key: number;
  id: string;
  /** 保存済みの設問番号。新しい設問は null */
  saved: string | null;
  title: string;
  max: string;
  method: Method;
  /** 設問の形式・問題文・模範解答は画面に出さない。保存済みの値を、そのまま送り返すために持つ */
  type: QuestionType;
  prompt: string;
  model: string;
  cap: string;
  sections: SectionRow[];
  items: ItemRow[];
  /** 番号を手で打った設問。自動の続き番号で書き換えない */
  typed?: boolean;
  /** 画面で出さない自動の項目（加点・一致で基準がないときの「正答」）の ID。区分の key ごと（区分なしは 0） */
  auto: Record<number, string>;
}

export interface AssignmentDraft {
  course: string;
  round: string;
  questions: QuestionRow[];
}

/** 設問の「…」で足せる物 */
export type Part = 'sections' | 'cap' | 'items';

/** 基準の項目は加点・一致だけ、減点の上限は減点だけ。どれも任意 */
export const partsOf = (method: Method): Part[] => (method === '減点' ? ['sections', 'cap'] : ['sections', 'items']);

let rowKey = 0;
export const nextKey = () => ++rowKey;

/** 全角の数字も受ける。1以上の整数でなければ null */
export function positive(value: string): number | null {
  const v = value.normalize('NFKC').trim();
  return /^\d+$/.test(v) && Number(v) > 0 ? Number(v) : null;
}

/** 配点の欄で Enter（shift なら戻る）を押したときに移る先の設問。最初と最後では動かず、設問も足さない */
export function nextPoints(at: number, count: number, back: boolean): number | null {
  const to = at + (back ? -1 : 1);
  return to >= 0 && to < count ? to : null;
}

export const newQuestion = (id: string, max = '', method: Method = '減点', type: QuestionType = '和訳'): QuestionRow => ({
  key: nextKey(), id, saved: null, title: '', max, method, type, prompt: '', model: '', cap: '', sections: [], items: [], auto: {},
});

export const emptyDraft = (): AssignmentDraft => ({ course: '', round: '1', questions: [newQuestion('1')] });

/** まだ何も書いていない下書きか */
export const isUntouched = (d: AssignmentDraft) => !d.course.trim() && d.questions.length === 1
  && !d.questions[0].typed && !d.questions[0].max.trim() && !hasRules(d.questions[0]);

/** 用紙から読んだ物を下書きにする。小さい配点（4点まで）は記号や語句で答える設問がほとんどなので ○× にしておく */
export function draftFromSheet(sheet: SheetReading): AssignmentDraft {
  // 全体を正規化すると「②」や「～」まで変わるので、回の数字だけを直す
  const round = /[(（]\s*第\s*([0-9０-９]+)\s*回\s*[)）]?\s*$/.exec(sheet.title);
  return {
    course: sheet.title.slice(0, round ? round.index : undefined).trim(),
    round: round?.[1].normalize('NFKC') ?? '1',
    questions: sheet.questions.length
      ? sheet.questions.map((q) => ({
        ...newQuestion(q.id, q.points === null ? '' : `${q.points}`, q.points !== null && q.points <= 4 ? '一致' : '減点'), typed: true,
      }))
      : [newQuestion('1')],
  };
}

/** 最後の数字を1つ進めた番号（1-(1) → 1-(2)、3-問1 → 3-問2）。数字で終わらなければ null */
export function followingId(id: string): string | null {
  const m = /^(.*?)([0-9０-９]+)([)）\]］】」』.．]*)$/.exec(id.trim());
  if (!m) return null;
  const [, head, digits, tail] = m;
  const next = `${Number(digits.normalize('NFKC')) + 1}`;
  const wide = /[０-９]/.test(digits)
    ? next.replace(/[0-9]/g, (d) => String.fromCharCode(d.charCodeAt(0) + 0xfee0))
    : next;
  return `${head}${wide}${tail}`;
}

/** 番号を打ち替えた設問より後の、まだ手で打っていない新しい設問に、続きの番号を入れる */
export function typeQuestionId(questions: QuestionRow[], at: number, id: string): QuestionRow[] {
  const next = [...questions];
  next[at] = { ...next[at], id, typed: true };
  for (let i = at + 1; i < next.length && !next[i].typed && next[i].saved === null; i++) {
    const following = followingId(next[i - 1].id);
    if (!following) break;
    next[i] = { ...next[i], id: following };
  }
  return next;
}

const majorOf = (id: string) => /^(.+?)[-－]/.exec(id.trim())?.[1] ?? null;

/** 採点のしかたを変える。同じ大問の、すぐ続く同じ配点・同じしかたの新しい設問にも入れる。上の設問は変えない */
export function changeMethodFrom(questions: QuestionRow[], at: number, method: Method): QuestionRow[] {
  const from = questions[at];
  const major = majorOf(from.id);
  const next = [...questions];
  next[at] = { ...from, method };
  for (let i = at + 1; major !== null && i < next.length; i++) {
    const q = next[i];
    if (q.saved !== null || majorOf(q.id) !== major || q.max !== from.max || q.method !== from.method || hasRules(q)) break;
    next[i] = { ...q, method };
  }
  return next;
}

/** いま使っていない、次の番号。最後の設問の続きにする */
export function nextQuestionId(questions: QuestionRow[]): string {
  const used = new Set(questions.map((q) => q.id.trim()));
  let following = followingId(questions[questions.length - 1]?.id ?? '');
  while (following && used.has(following)) following = followingId(following);
  if (following) return following;
  let n = questions.length + 1;
  while (used.has(`${n}`)) n++;
  return `${n}`;
}

/** 自分で足した基準の項目か。加点・○×で項目がないときに自動で付く「正答」（区分があれば、区分ごとに1つ）は違う */
export function hasTypedItems(q: Question): boolean {
  if (q.method === '減点' || !q.items.length) return q.items.length > 0;
  return !(q.sections.length
    ? q.items.length === q.sections.length && q.sections.every((s) =>
      q.items.some((i) => i.section_id === s.id && i.label === s.name && i.points === s.max_points))
    : q.items.length === 1 && q.items[0].label === '正答' && q.items[0].points === q.max_points);
}

/** 解答解説の上に出す「入力した…」の中身。ここにある物だけを名前に並べる。何もなければ空 */
export function typedContent(questions: Question[]): string[] {
  return [
    questions.some((q) => q.prompt?.trim()) && '問題',
    questions.some((q) => q.model_answer?.trim()) && '模範解答',
    questions.some(hasTypedItems) && '採点基準',
  ].filter((x) => x !== false);
}

export function draftFrom(a: Assignment): AssignmentDraft {
  return {
    course: a.course,
    round: `${a.round}`,
    questions: a.questions.map((q) => {
      const sections = q.sections.map((s) => ({ key: nextKey(), id: s.id, name: s.name, max: `${s.max_points}` }));
      const keyOfSection = new Map(sections.map((s) => [s.id, s.key]));
      const items = q.items.map((i) => ({
        key: nextKey(), id: i.id, label: i.label, points: `${i.points}`,
        section: i.section_id === null ? null : keyOfSection.get(i.section_id) ?? null,
        saved: { label: i.label, points: i.points },
      }));
      // 自分で足していない「正答」の項目は畳んでおく（配点を直したら、点も付いてくる）
      const auto: Record<number, string> = {};
      if (!hasTypedItems(q)) for (const i of items) auto[i.section ?? 0] = i.id;
      return {
        key: nextKey(), id: q.id, saved: q.id, title: q.title, max: `${q.max_points}`, method: q.method, type: q.question_type,
        prompt: q.prompt, model: q.model_answer, cap: q.deduction_cap === null ? '' : `${q.deduction_cap}`,
        sections, items: Object.keys(auto).length ? [] : items, auto,
      };
    }),
  };
}

/**
 * 減点の設問では、基準の項目を画面に出さない。直せない物で保存を止めないように、読めない所は保存済みの値に戻し、
 * それもない行（加点の間に足した書きかけ）は送らない。
 */
function hiddenItems(items: ItemRow[]): { row: ItemRow; label: string; points: number }[] {
  return items.flatMap((row) => {
    const label = row.label === row.saved?.label ? row.label : row.label.trim() || row.saved?.label;
    const points = positive(row.points) ?? row.saved?.points;
    return label === undefined || points === undefined ? [] : [{ row, label, points }];
  });
}

/** 「決まり」を足してある設問か */
export const hasRules = (q: QuestionRow) => !!(q.sections.length || q.items.length || q.cap.trim() || q.prompt || q.model);

/** 配点と区分・項目の点が合わない所。作る時点で、その場に出す */
export function mismatchesOf(q: QuestionRow): string[] {
  const max = positive(q.max);
  if (max === null) return [];
  const found: string[] = [];
  const points = q.sections.map((s) => positive(s.max));
  if (q.sections.length && points.every((p) => p !== null)) {
    const total = points.reduce<number>((a, p) => a + (p ?? 0), 0);
    if (total !== max) found.push(`区分の合計（${total}点）と設問の配点（${max}点）が合いません`);
  }
  const items = q.items.filter((i) => i.label.trim());
  if (q.method === '減点' || !items.length) return found;
  const sum = (list: ItemRow[]) => list.reduce((a, i) => a + (positive(i.points) ?? 0), 0);
  if (!q.sections.length) {
    if (sum(items) !== max) found.push(`${methodLabel[q.method]}の項目の合計（${sum(items)}点）と設問の配点（${max}点）が合いません`);
    return found;
  }
  q.sections.forEach((s, n) => {
    const own = items.filter((i) => (i.section ?? q.sections[0].key) === s.key);
    const name = s.name.trim() || `${n + 1}つ目`;
    const limit = positive(s.max);
    if (!own.length) found.push(`区分「${name}」に基準の項目がありません`);
    else if (limit !== null && sum(own) !== limit) found.push(`区分「${name}」の項目の合計（${sum(own)}点）と区分の配点（${limit}点）が合いません`);
  });
  return found;
}

export function problemOf(draft: AssignmentDraft): string | null {
  if (!draft.course.trim()) return '講座の名前を入れてください。';
  if (positive(draft.round) === null) return '第何回かを数字で入れてください。';
  if (!draft.questions.length) return '設問を1つ以上入れてください。';
  if (draft.questions.length > MAX_QUESTIONS) return `設問は${MAX_QUESTIONS}問までです。`;
  const ids = draft.questions.map((q) => q.id.trim());
  if (ids.some((i) => !i)) return '設問の番号を入れてください。';
  if (ids.some((i) => i.includes('/') || i.includes('-追') || i.includes('-無'))) return '設問の番号に「/」「-追」「-無」は使えません。';
  if (new Set(ids).size !== ids.length) return '設問の番号が重なっています。';
  for (const q of draft.questions) {
    const name = `問${q.id.trim()}`;
    const max = positive(q.max);
    if (max === null) return `${name}の配点を入れてください。`;
    if (q.sections.some((s) => !s.name.trim())) return `${name}の区分の名前を入れてください。`;
    if (new Set(q.sections.map((s) => s.name.trim())).size !== q.sections.length) return `${name}の区分の名前が重なっています。`;
    if (q.sections.some((s) => positive(s.max) === null)) return `${name}の区分の配点を入れてください。`;
    if (q.method === '減点' && q.cap.trim()) {
      const cap = positive(q.cap);
      if (cap === null || cap > max) return `${name}の減点の上限は、1点から配点（${max}点）までにしてください。`;
    }
    if (q.method !== '減点' && q.items.some((i) => i.label.trim() && positive(i.points) === null)) return `${name}の基準の点を入れてください。`;
  }
  return null;
}

export function toAssignmentInput(draft: AssignmentDraft): AssignmentInput {
  // 項目の ID は、課題の中で設問の番号とも重ならないようにする（サーバーの決まり）
  const numbers = new Set<string>(draft.questions.map((q) => q.id.trim()));
  const used = new Set<string>(numbers);
  for (const q of draft.questions) {
    for (const i of q.items) if (i.id) used.add(i.id);
    for (const id of Object.values(q.auto)) used.add(id);
  }
  const fresh = (base: string) => {
    let n = 1;
    while (used.has(`${base}-${n}`)) n++;
    used.add(`${base}-${n}`);
    return `${base}-${n}`;
  };
  // 項目の ID は画面に出ないので、打った設問の番号と重なったら、項目のほうを替える
  const idOf = (saved: string | undefined, base: string) => (saved && !numbers.has(saved) ? saved : fresh(base));

  return {
    course: draft.course.trim(),
    round: positive(draft.round) ?? 1,
    questions: draft.questions.map((q) => {
      const id = q.id.trim();
      const max = positive(q.max) ?? 0;
      const sectionIds = new Set(q.sections.map((s) => s.id).filter(Boolean));
      let serial = 1;
      const idOfKey = new Map<number, string>();
      const sections = q.sections.map((s) => {
        let sid = s.id;
        if (!sid) {
          while (sectionIds.has(`区分${serial}`)) serial++;
          sid = `区分${serial}`;
          sectionIds.add(sid);
        }
        idOfKey.set(s.key, sid);
        return { id: sid, name: s.name.trim(), max_points: positive(s.max) ?? 0 };
      });
      const sectionOf = (key: number | null) => (sections.length ? (key !== null && idOfKey.get(key)) || sections[0].id : null);

      const rows = q.method === '減点' ? hiddenItems(q.items)
        : q.items.filter((i) => i.label.trim()).map((row) => ({ row, label: row.label.trim(), points: positive(row.points) ?? 1 }));
      let items = rows.map(({ row, label, points }) => ({ id: idOf(row.id, id), label, points, section_id: sectionOf(row.section) }));
      if (!items.length && q.method !== '減点') {
        items = sections.length
          ? q.sections.map((s, n) => ({ id: idOf(q.auto[s.key], id), label: sections[n].name, points: sections[n].max_points, section_id: sections[n].id }))
          : [{ id: idOf(q.auto[0], id), label: '正答', points: max, section_id: null }];
      }
      return {
        id,
        title: q.saved === id && q.title ? q.title : `問${id}`,
        max_points: max,
        method: q.method,
        question_type: q.type,
        prompt: q.prompt,
        model_answer: q.model,
        deduction_cap: q.method === '減点' ? positive(q.cap) : null,
        sections,
        items,
      };
    }),
  };
}
