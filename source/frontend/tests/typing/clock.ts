/** 偽の時計。ほかの読み込みより先に置く。React の仕事（setImmediate）は本物のまま動かす */
interface Timer { id: number; at: number; run: () => void }
let now = 1000;
let next = 1;
let timers: Timer[] = [];
const real = { setImmediate: globalThis.setImmediate };

const set = (run: (...a: unknown[]) => void, ms = 0, ...args: unknown[]) => {
  const id = next++;
  timers.push({ id, at: now + Math.max(0, Number(ms) || 0), run: () => run(...args) });
  return id;
};
const clear = (id: unknown) => { timers = timers.filter((t) => t.id !== id); };
const frame = (run: (t: number) => void) => set(() => run(now), 16);

Object.assign(globalThis, { setTimeout: set, clearTimeout: clear, requestAnimationFrame: frame, cancelAnimationFrame: clear, setInterval: () => 0, clearInterval: () => {} });
globalThis.performance.now = () => now;
// 組版の依頼は Date で間を測る。本物のままだと、パソコンが重い時だけ結果が変わる
Date.now = () => 1_700_000_000_000 + now;

/** 描き直しと、返事の続きを済ませる */
export async function settle() {
  for (let i = 0; i < 6; i++) await new Promise<void>((done) => { real.setImmediate(() => done()); });
}
/** 時計を進める。間の仕事は、時刻の順に1つずつ済ませる */
export async function pass(ms: number) {
  const until = now + ms;
  await settle();
  for (;;) {
    const due = timers.filter((t) => t.at <= until).sort((a, b) => a.at - b.at || a.id - b.id)[0];
    if (!due) break;
    timers = timers.filter((t) => t !== due);
    now = Math.max(now, due.at);
    due.run();
    await settle();
  }
  now = until;
}
export const clearTimers = () => { timers = []; };
