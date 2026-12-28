/**
 * いま開いている場所（案件・答案・ページの番号だけ）の控え。再読み込みで同じ所へ戻るために使う。
 * sessionStorage に置くので、窓を閉じて開き直したときはホームから始まる。氏名や答案の中身は残さない。
 */
export interface Place {
  pid: string;
  aid: string;
  page: number;
}

interface Spot { project: { id: string } | null; answerId: string | null; page: number }
interface Store { getState(): Spot; subscribe(listener: (s: Spot) => void): unknown }

const KEY = 'tensaku_studio_place';
const pageNumber = (v: unknown): v is number => Number.isInteger(v) && (v as number) >= 1;

export function loadPlace(): Place | null {
  try {
    const v = JSON.parse(sessionStorage.getItem(KEY) ?? 'null') as Partial<Place> | null;
    if (!v || typeof v.pid !== 'string' || typeof v.aid !== 'string') return null;
    return {
      pid: v.pid,
      aid: v.aid,
      page: pageNumber(v.page) ? v.page : 1,
    };
  } catch {
    return null;
  }
}

let watched: Store | null = null;
let written: string | null = null;

function write(s: Spot) {
  const pid = s.project?.id;
  const place: Place | null = pid && s.answerId ? { pid, aid: s.answerId, page: s.page } : null;
  const next = place && JSON.stringify(place);
  if (next === written) return;
  written = next;
  try {
    if (next) sessionStorage.setItem(KEY, next);
    else sessionStorage.removeItem(KEY);
  } catch {
    /* 控えられなくても画面は動く */
  }
}

/** 場所が変わるたびに控える。前の場所へ戻し終えてから始める（戻す途中の場所で上書きしないため） */
export function watchPlace(store: Store) {
  if (watched) return;
  watched = store;
  written = sessionText();
  write(store.getState());
  store.subscribe(write);
}

function sessionText(): string | null {
  try {
    return sessionStorage.getItem(KEY);
  } catch {
    return null;
  }
}
