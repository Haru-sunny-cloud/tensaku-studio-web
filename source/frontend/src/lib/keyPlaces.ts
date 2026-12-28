/**
 * 設問ごとに、解答解説で最後に見ていた場所。課題と設問の番号・ページ・位置・倍率だけを残す（答案の中身や氏名は入れない）。
 * 同じ課題なら、別の答案でも、開き直しても同じ所を出す。
 */
export interface KeyPlace {
  page: number;
  /** 見ている線の、紙の幅・高さに対する割合 */
  x: number;
  y: number;
  /** いちばん上を見ていた */
  atTop: boolean;
  mode: 'fitWidth' | 'fitPage' | 'custom';
  scale: number;
}

const KEY = 'tensaku_studio_key_places';
/** 古い物から捨てる */
const MAX = 500;
const WAIT = 250;

export const keyPlaceId = (pid: string, assignmentId: string, questionId: string) => `${pid}/${assignmentId}/${questionId}`;

/** まだ書いていない分 */
const waiting = new Map<string, KeyPlace>();
let timer = 0;

function load(): Record<string, unknown> {
  try {
    const v: unknown = JSON.parse(localStorage.getItem(KEY) ?? 'null');
    return v && typeof v === 'object' && !Array.isArray(v) ? (v as Record<string, unknown>) : {};
  } catch {
    return {};
  }
}

const number = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);

function valid(v: unknown): KeyPlace | null {
  const p = v as Partial<KeyPlace> | null | undefined;
  if (!p || !Number.isInteger(p.page) || p.page! < 1 || !number(p.x) || !number(p.y) || !number(p.scale)) return null;
  if (p.mode !== 'fitWidth' && p.mode !== 'fitPage' && p.mode !== 'custom') return null;
  return { page: p.page!, x: p.x, y: p.y, atTop: p.atTop === true, mode: p.mode, scale: Math.min(4, Math.max(0.3, p.scale)) };
}

/** 差し替えてページが減り、もうない場所なら null */
export function readKeyPlace(id: string, pageCount: number): KeyPlace | null {
  const p = waiting.get(id) ?? valid(load()[id]);
  return p && p.page <= pageCount ? p : null;
}

export function noteKeyPlace(id: string, place: KeyPlace) {
  waiting.set(id, place);
  window.clearTimeout(timer);
  timer = window.setTimeout(flushKeyPlaces, WAIT);
}

export function flushKeyPlaces() {
  window.clearTimeout(timer);
  if (!waiting.size) return;
  const all = new Map(Object.entries(load()));
  for (const [id, place] of waiting) {
    all.delete(id);
    all.set(id, place);
  }
  try {
    localStorage.setItem(KEY, JSON.stringify(Object.fromEntries([...all].slice(-MAX))));
    waiting.clear();
  } catch {
    /* 保存できなくても、開いている間は覚えている */
  }
}

if (typeof window !== 'undefined') window.addEventListener('pagehide', flushKeyPlaces);
