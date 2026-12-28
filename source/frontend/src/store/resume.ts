/**
 * 案件ごとの「どこまで見ていたか」。アプリを閉じても残し、続きから開く。
 * 置くのは案件・答案・ページの番号だけ。氏名や答案の中身は残さない（書いた物は、その都度サーバーに保存してある）。
 */
interface Seen { aid: string; pages: Record<string, number> }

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

export function rememberSeen(pid: string, aid: string, page: number) {
  const { [pid]: old, ...rest } = load();
  if (old?.aid === aid && old.pages?.[aid] === page) return;
  const entries = [...Object.entries(rest).slice(1 - KEEP), [pid, { aid, pages: { ...old?.pages, [aid]: page } }] as const];
  try {
    localStorage.setItem(KEY, JSON.stringify(Object.fromEntries(entries)));
  } catch {
    /* 覚えられなくても画面は動く */
  }
}

/** その答案で最後に見ていたページ。初めて開く答案は null */
export function seenPage(pid: string, aid: string): number | null {
  const page = load()[pid]?.pages?.[aid];
  return Number.isInteger(page) && page! >= 1 ? page! : null;
}

/** 続きから開く答案: 最後に開いていた物 → まだ書き出していない物 → 1つ目 */
export function answerToResume(pid: string, answers: { id: string; status: string }[]): string | null {
  const last = load()[pid]?.aid;
  return (answers.find((a) => a.id === last) ?? answers.find((a) => a.status !== 'exported') ?? answers[0])?.id ?? null;
}
