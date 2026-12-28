/**
 * 前の版が、このブラウザの中だけに覚えていた「正しい」（○）。今は答案のデータ（Answer.correct）に入れるので、起動した時に1度だけ移し、移せた分から消す。
 */
const KEY = 'tensaku_studio_correct';

/** 「案件/答案」→ 設問の番号 */
export function loadOldCorrect(): Record<string, string[]> {
  try {
    const v: unknown = JSON.parse(localStorage.getItem(KEY) ?? '{}');
    if (!v || typeof v !== 'object') return {};
    return Object.fromEntries(Object.entries(v).filter(([, ids]) => Array.isArray(ids) && ids.length)) as Record<string, string[]>;
  } catch {
    return {};
  }
}

export function dropOldCorrect(key: string) {
  const { [key]: _, ...rest } = loadOldCorrect();
  try {
    if (Object.keys(rest).length) localStorage.setItem(KEY, JSON.stringify(rest));
    else localStorage.removeItem(KEY);
  } catch {
    /* 残っても、次の起動で同じ ○ をもう1度送るだけ */
  }
}
