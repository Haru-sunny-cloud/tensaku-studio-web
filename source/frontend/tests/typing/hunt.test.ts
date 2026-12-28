/** ゆっくり押した時と、速く押した時で、結果が同じか。乱数の列で広く探す（ふだんは走らせない。HUNT=列の数） */
import { expect, it, vi } from 'vitest';
import './clock';

vi.mock('../../src/api/client', async (original) => {
  const real = await original<typeof import('../../src/api/client')>();
  const { server } = await import('./server');
  const own = server.api() as Record<string, unknown>;
  return { ...real, api: new Proxy({} as Record<string, unknown>, { get: (_t, k: string) => own[k] ?? (async () => ({})) }) };
});
vi.mock('../../src/api/events', () => ({ probeServer: vi.fn(async () => true), whenServerUp: vi.fn(async () => undefined) }));

import { play, type Op, type Pace } from './user';
import { read, say, sequence, timing } from './sequences';

const env = (globalThis as unknown as { process: { env: Record<string, string | undefined> } }).process.env;
const many = Number(env.HUNT ?? 0);
const from = Number(env.FROM ?? 1);
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

let undone = 0;
async function differ(ops: Op[], seed: number, paces?: Pace[]): Promise<null | { slow: Awaited<ReturnType<typeof play>>; fast: Awaited<ReturnType<typeof play>> }> {
  const skipped = new Set<number>();
  const slow = await play(ops, undefined, undefined, skipped);
  const t = timing(seed);
  const fast = await play(ops, paces ? (i) => paces[i] : t.pace, t.late, skipped);
  if (env.TWICE) { const again = await play(ops, undefined, undefined, new Set()); if (!same(again.out, slow.out)) console.log('毎回ちがう', say(ops), JSON.stringify(slow.out), JSON.stringify(again.out)); }
  if (same(slow.out, fast.out)) return null;
  // 「元に戻す」が1度に戻す量は、打った文をまとめて送る間（0.3秒）で変わる。戻す操作を除いて同じなら、よしとする
  const rest = ops.filter((o) => !/⌘z/.test(o.what ?? ''));
  if (rest.length < ops.length) {
    if (!(await differ(rest, seed, ops.map((_, i) => (paces ? paces[i] : t.pace(i))).filter((_, i) => !/⌘z/.test(ops[i].what ?? ''))))) { undone++; return null; }
  }
  return { slow, fast };
}

it.skipIf(!many)('乱数の列', { timeout: 36e5 }, async () => {
  const found: string[] = [];
  for (let seed = from; seed < from + many; seed++) {
    let ops = sequence(seed);
    const t = timing(seed);
    let paces = ops.map((_, i) => t.pace(i));
    let last = await differ(ops, seed, paces);
    if (!last) continue;
    // 短くする
    if (env.SHRINK !== '0') for (let again = true; again;) {
      again = false;
      for (let i = ops.length - 1; i >= 0; i--) {
        const less = ops.filter((_, n) => n !== i);
        const lp = paces.filter((_, n) => n !== i);
        const d = await differ(less, seed, lp);
        if (d) { ops = less; paces = lp; last = d; again = true; }
      }
    }
    const diff = (a: object, b: object) => Object.keys(a).filter((k) => !same(a[k as never], b[k as never])).map((k) => `   ${k}: ゆっくり ${JSON.stringify(a[k as never])}\n   ${' '.repeat(k.length)}  速く     ${JSON.stringify(b[k as never])}`).join('\n');
    found.push(`#${seed} ${say(ops)}   間 ${paces.map((p) => `${p.gap}/${p.hold}`).join(' ')}\n${diff(last.slow.out, last.fast.out)}`);
    console.log(found.at(-1));
    if (env.SHOW) for (const r of [last.slow, last.fast]) console.log(r.steps.map((s) => { const [op, x] = s as [Op, Record<string, unknown>]; return `${say([op])} → 設問${x.question} カード${x.card} 指摘${x.finding} 欄${JSON.stringify(x.field)} 外${x.outside}`; }).join('\n'), r.toasts);
    if (found.length >= Number(env.MOST ?? 15)) { console.log(`${seed - from + 1} 列で止めた`); break; }
  }
  console.log(`元に戻す量だけの違い ${undone}`);
  expect(found.length).toBe(0);
});

/** OPS に書いた1列を、画面の移り変わりと一緒に見る。PACE は「間/離すまで」の並び、LATE は返事の遅れ */
it.skipIf(!env.OPS)('1つの列', { timeout: 60000 }, async () => {
  const ops = read(env.OPS!);
  const paces = (env.PACE ?? '').split(' ').filter(Boolean).map((p) => ({ gap: +p.split('/')[0], hold: +p.split('/')[1] }));
  const show = (r: Awaited<ReturnType<typeof play>>) => r.steps.map((s) => { const [op, x] = s as [Op, Record<string, unknown>]; return `${say([op])} → 設問${x.question} カード${x.card} 指摘${x.finding} 欄${JSON.stringify(x.field)} 外${x.outside} 一覧${x.list}`; }).join('\n') + `\n = ${JSON.stringify(r.out)} ${r.toasts}`;
  console.log('ゆっくり\n' + show(await play(ops)));
  if (paces.length) console.log('速く\n' + show(await play(ops, (i) => paces[i] ?? paces.at(-1)!, env.SEED ? timing(+env.SEED).late : () => Number(env.LATE ?? 20))));
});
