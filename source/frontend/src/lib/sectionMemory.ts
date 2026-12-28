/**
 * 区分の初期値は「同じ枠で前に選んだ区分」。先頭の区分は勝手に入れない。
 * 枠は答案ごとに番号や並びがずれるので、課題・設問の中の「ページと位置」で同じ枠とみなす。
 */
import type { Answer, Field, Question } from '../types/contract';

const KEY = 'tensaku_studio_sections';

interface Slot { page: number; x: number; y: number; section: string }
type Memory = Record<string, Slot[]>;

/** スキャンのずれとして許す中心の差（ページの幅・高さに対する割合） */
const NEAR_X = 0.08;
const NEAR_Y = 0.03;

let cache: Memory | null = null;

function load(): Memory {
  if (cache) return cache;
  try {
    cache = JSON.parse(localStorage.getItem(KEY) ?? '{}') as Memory;
  } catch {
    cache = {};
  }
  return cache;
}

function store() {
  try {
    localStorage.setItem(KEY, JSON.stringify(load()));
  } catch {
    /* 保存できなくても、開いている間は覚えている */
  }
}

const center = (f: Field) => ({ page: f.page, x: (f.box[0] + f.box[2]) / 2, y: (f.box[1] + f.box[3]) / 2 });

function nearest(slots: Slot[], field: Field): number {
  const at = center(field);
  let best = -1;
  let distance = Infinity;
  slots.forEach((s, n) => {
    const dx = Math.abs(s.x - at.x);
    const dy = Math.abs(s.y - at.y);
    if (s.page !== at.page || dx > NEAR_X || dy > NEAR_Y || dx + dy >= distance) return;
    best = n;
    distance = dx + dy;
  });
  return best;
}

export function rememberSection(pid: string, assignmentId: string, questionId: string, field: Field, sectionId: string) {
  const memory = load();
  const key = `${pid}/${assignmentId}/${questionId}`;
  const slots = [...(memory[key] ?? [])];
  const slot: Slot = { ...center(field), section: sectionId };
  const at = nearest(slots, field);
  if (at < 0) slots.push(slot);
  else slots[at] = slot;
  memory[key] = slots;
  store();
}

/** 設問の番号が変わったら、覚えた区分も新しい番号へ移す。消した設問の分は捨てる */
export function renumberSections(pid: string, assignmentId: string, to: (questionId: string) => string | null) {
  const head = `${pid}/${assignmentId}/`;
  cache = Object.fromEntries(Object.entries(load()).flatMap(([key, slots]) => {
    if (!key.startsWith(head)) return [[key, slots]];
    const id = to(key.slice(head.length));
    return id ? [[head + id, slots]] : [];
  }));
  store();
}

/** 区分が1つならそれ。2つ以上なら、同じ枠で前に選んだ区分。なければ null（未選択） */
export function initialSection(pid: string, answer: Answer, question: Question, field: Field | undefined): string | null {
  if (question.sections.length <= 1) return question.sections[0]?.id ?? null;
  if (!field) return null;
  const known = (id: string | null) => !!id && question.sections.some((s) => s.id === id);
  const slots = load()[`${pid}/${answer.assignment_id}/${question.id}`] ?? [];
  const stored = slots[nearest(slots, field)]?.section ?? null;
  if (known(stored)) return stored;
  const same = answer.issues.filter((i) => i.question_id === question.id && i.target.field_id === field.id && known(i.section_id));
  return same[same.length - 1]?.section_id ?? null;
}

/** 点を付ける前に、区分を選ぶ必要があるか。設問が丸ごと白紙のときは、サーバーが決める */
export function needsSection(question: Question | undefined, answer: Answer | null | undefined,
  itemId: string | null, sectionId: string | null): boolean {
  if (!question || question.method !== '減点' || itemId || question.sections.length <= 1) return false;
  if (question.sections.some((s) => s.id === sectionId)) return false;
  const own = answer?.fields.filter((f) => f.role === 'answer' && !f.deleted && f.question_id === question.id) ?? [];
  return !(own.length > 0 && own.every((f) => f.content === '空欄'));
}
