/** 設問と配点を直した時の、前の番号 → 新しい番号。画面の中だけにある物（書きかけ・開いている設問など）を引き継ぐのに使う */
import type { Assignment, AssignmentInput } from '../types/contract';
import type { PendingIssue } from '../store/studioStore';
import type { Ink } from './ink';

export interface NewNumbers {
  /** 設問の新しい番号。消した設問は null */
  question(id: string): string | null;
  item(id: string): string | null;
}

/** サーバーと同じ決まり: `was` があればその物、なければ同じ番号の物とみなす */
function follow(old: { id: string }[], now: { id: string; was?: string | null }[]): Map<string, string> {
  const ids = new Set(old.map((x) => x.id));
  const names = new Map(now.filter((x) => x.was && ids.has(x.was)).map((x) => [x.was!, x.id]));
  for (const x of now) if (!(x.was && ids.has(x.was)) && ids.has(x.id) && !names.has(x.id)) names.set(x.id, x.id);
  return names;
}

export function newNumbers(old: Assignment, body: AssignmentInput): NewNumbers {
  const questions = follow(old.questions, body.questions);
  const items = new Map(old.questions.flatMap((q) =>
    [...follow(q.items, body.questions.find((x) => x.id === questions.get(q.id))?.items ?? [])]));
  return { question: (id) => questions.get(id) ?? null, item: (id) => items.get(id) ?? null };
}

/** 書きかけの指摘を、新しい番号と区分に合わせる。項目がなくなっていたら、選び直してもらう。設問がなくなっていれば null */
export function renumberDraft(p: PendingIssue, to: NewNumbers, body: AssignmentInput): PendingIssue | null {
  const id = to.question(p.question_id);
  const question = body.questions.find((q) => q.id === id);
  if (!id || !question) return null;
  const item = p.item_id && to.item(p.item_id);
  const lost = !!p.item_id && !item;
  return {
    ...p,
    question_id: id,
    item_id: item || null,
    section_id: question.sections.some((s) => s.id === p.section_id) ? p.section_id : null,
    snap: { ...p.snap, question_id: p.snap.question_id && to.question(p.snap.question_id) },
    ...(lost ? { deduction: null, auto: false, chosen: false } : {}),
  };
}

/** 紙に出ている赤入れの名札を、新しい番号に付け替える。組み直すまでの数秒、番号を入れ替えた設問に、相手の点を重ねないため */
export function renumberInk(ink: Ink, to: NewNumbers): Ink {
  const name = <T extends string | undefined>(id: T) => (id === undefined ? id : to.question(id) ?? id) as T;
  const block = (b: string | undefined) => b && b.replace(/^(text|rest):(.*)$/s, (_, kind: string, id: string) => `${kind}:${name(id)}`);
  return {
    pages: ink.pages.map((page) => ({
      ...page,
      texts: page.texts.map((t) => ({ ...t, question: name(t.question), subtotal: name(t.subtotal), verdict: name(t.verdict), block: block(t.block) })),
      paths: page.paths.map((x) => ({ ...x, verdict: name(x.verdict), block: block(x.block) })),
    })),
    snapshot: {
      ...ink.snapshot,
      issues: Object.fromEntries(Object.entries(ink.snapshot.issues).map(([id, i]) => [id, { ...i, question_id: name(i.question_id), item_id: i.item_id && (to.item(i.item_id) ?? i.item_id) }])),
      comments: Object.fromEntries(Object.entries(ink.snapshot.comments).map(([id, body]) => [name(id), body])),
      nudges: ink.snapshot.nudges?.map((n) => (n.kind === 'mark' ? n : { ...n, id: name(n.id) })),
    },
  };
}
