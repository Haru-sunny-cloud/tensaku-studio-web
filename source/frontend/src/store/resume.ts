import type { Field } from '../types/contract';

/**
 * 案件ごとの「どこまで見ていたか」。アプリを閉じても残し、続きから開く。
 * 置くのは案件・答案・ページ・設問の番号だけ。氏名や答案の中身は残さない（書いた物は、その都度サーバーに保存してある）。
 */
interface Seen { aid: string; pages: Record<string, number>; questions?: Record<string, string> }

const KEY = 'tensaku_studio_resume';
const KEEP = 200;

function load(): Record<string, Seen> {
  try {
    const v: unknown = JSON.parse(localStorage.getItem(KEY) ?? '{}');
    return v && typeof v === 'object' ? (v as Record<string, Seen>) : {};
  } catch {
    return {};
  }
}

export function rememberSeen(pid: string, aid: string, page: number, question: string | null = null) {
  const { [pid]: old, ...rest } = load();
  if (old?.aid === aid && old.pages?.[aid] === page && (!question || old.questions?.[aid] === question)) return;
  const entries = [...Object.entries(rest).slice(1 - KEEP), [pid, { aid, pages: { ...old?.pages, [aid]: page }, questions: { ...old?.questions, ...(question && { [aid]: question }) } }] as const];
  try {
    localStorage.setItem(KEY, JSON.stringify(Object.fromEntries(entries)));
  } catch {
    /* 覚えられなくても画面は動く */
  }
}

/** 設問の番号が変わったら、最後に見ていた設問も新しい番号にする */
export function renumberSeen(pid: string, aids: string[], to: (questionId: string) => string | null) {
  const all = load();
  const seen = all[pid];
  if (!seen?.questions) return;
  const questions = Object.fromEntries(Object.entries(seen.questions).flatMap(([aid, id]) => {
    const next = aids.includes(aid) ? to(id) : id;
    return next ? [[aid, next]] : [];
  }));
  try {
    localStorage.setItem(KEY, JSON.stringify({ ...all, [pid]: { ...seen, questions } }));
  } catch {
    /* 覚えられなくても画面は動く */
  }
}

/** その答案で最後に見ていたページ。初めて開く答案は null */
export function seenPage(pid: string, aid: string): number | null {
  const page = load()[pid]?.pages?.[aid];
  return Number.isInteger(page) && page! >= 1 ? page! : null;
}

/** 続きから開く設問: 最後に選んでいた物。そのページになければ、ページのいちばん上の物 → 1つ目 */
export function questionToResume(pid: string, aid: string, page: number | null, fields: Field[], ids: string[]): string | null {
  const last = load()[pid]?.questions?.[aid];
  const here = fields.filter((f) => f.role === 'answer' && !f.deleted && f.page === page && ids.includes(f.question_id ?? ''))
    .sort((a, b) => a.box[1] - b.box[1]).map((f) => f.question_id);
  return (here.length ? here.find((id) => id === last) ?? here[0] : ids.find((id) => id === last)) ?? ids[0] ?? null;
}

/** 続きから開く答案: 最後に開いていた物 → まだ書き出していない物 → 1つ目 */
export function answerToResume(pid: string, answers: { id: string; status: string }[]): string | null {
  const last = load()[pid]?.aid;
  return (answers.find((a) => a.id === last) ?? answers.find((a) => a.status !== 'exported') ?? answers[0])?.id ?? null;
}
