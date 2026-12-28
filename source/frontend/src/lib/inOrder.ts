/**
 * 人の操作を、した順に1つずつ済ませる。
 * 返事を待つ操作（語を合わせる・答案を開く・元に戻す・欄へ移る）の間にした物は、それが済むまで待たせる。
 * 待たせた物は、済んだ後の画面で、ゆっくり押した時と同じに働く。
 */
const releases = new Set<() => void>();
let waiting: (() => void)[] = [];
let draining = false;
let onGiveUp = () => {};

/** 返事がこれだけ来なければ、待たせた物は捨てて、先へ進む */
const LIMIT = 10_000;

export const isBusy = () => releases.size > 0 || waiting.length > 0;
/** 待たせている操作の数 */
export const waitingCount = () => waiting.length;
export const whenGivenUp = (run: () => void) => { onGiveUp = run; };

function drain() {
  if (draining) return;
  draining = true;
  try {
    while (!releases.size && waiting.length) waiting.shift()!();
  } finally {
    draining = false;
    // 1つが失敗しても、後の物は済ませる
    if (!releases.size && waiting.length) queueMicrotask(drain);
  }
}

/** ここから、次の操作を待たせる。返す関数を呼ぶと、先へ進む */
export function holdOn(): () => void {
  const release = () => {
    if (!releases.delete(release)) return;
    window.clearTimeout(timer);
    drain();
  };
  const timer = window.setTimeout(() => {
    if (waiting.length) onGiveUp();
    waiting = [];
    release();
  }, LIMIT);
  releases.add(release);
  return release;
}

/** つながらない間は、返事を待たせない（返事は、つながるまで来ない） */
export function letGo() {
  [...releases].forEach((release) => release());
}

/** この仕事が終わるまで、次の操作を待たせる */
export function holdWhile<T>(work: Promise<T>): Promise<T> {
  const release = holdOn();
  void work.then(release, release);
  return work;
}

/** 前の操作が済んでから行う。待つ物がなければ（待たせた物を済ませている途中なら、その続きとして）いま行う */
export function inOrder(run: () => void) {
  if (draining ? releases.size : isBusy()) waiting.push(run);
  else run();
}
