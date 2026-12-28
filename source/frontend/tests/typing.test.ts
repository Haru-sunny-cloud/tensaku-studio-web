/**
 * なぞる・打つ・押すを続けた時、速さと返事の遅れによらず、1打1秒で押した時と同じ結果になること。
 * 列は、乱数で探して見つけた違い（tests/typing/hunt.test.ts）を縮めた物。HUNT=1000 npx vitest run tests/typing/hunt.test.ts で広く探せる
 */
import { describe, expect, it, vi } from 'vitest';
import './typing/clock';

vi.mock('../src/api/client', async (original) => {
  const real = await original<typeof import('../src/api/client')>();
  const { server } = await import('./typing/server');
  const own = server.api() as Record<string, unknown>;
  return { ...real, api: new Proxy({} as Record<string, unknown>, { get: (_t, k: string) => own[k] ?? (async () => ({})) }) };
});
vi.mock('../src/api/events', () => ({ probeServer: vi.fn(async () => true), whenServerUp: vi.fn(async () => undefined) }));

import { play, type Pace } from './typing/user';
import { read, sequence } from './typing/sequences';

const PACES: [string, Pace, number][] = [
  ['重なり打ち・返事はすぐ', { gap: 10, hold: 90 }, 5],
  ['速く・返事は遅い', { gap: 60, hold: 40 }, 900],
  ['ふつう・返事はまちまち', { gap: 180, hold: 120 }, 300],
];
async function same(ops: ReturnType<typeof read>) {
  const skipped = new Set<number>();
  const slow = await play(ops, undefined, undefined, skipped);
  for (const [name, pace, late] of PACES) {
    const fast = await play(ops, () => pace, () => late, skipped);
    expect(fast.out, name).toEqual(slow.out);
  }
  return slow;
}

// パソコンが重い時は、1つに5秒を超えることがある
vi.setConfig({ testTimeout: 60_000 });

describe('決まり', () => {
  const a1 = async (ops: string) => (await same(read(ops))).out.answers.a1;
  it('なぞって、点、文', async () => {
    expect(await a1('なぞる1-01 3 n o t Enter o k')).toEqual(['問1[0.12-0.44] 通常 −3  "not\\nok"']);
    expect(await a1('なぞる1-01 3 Enter «例文» Enter 〈きまり〉')).toEqual(['問1[0.12-0.44] 通常 −3  "例文\\nきまり"']);
  });
  it('枠の外の問いかけに答えずに次をなぞったら、打った数字は次の指摘に入らない', async () => {
    expect(await a1('枠外1 1 なぞる6-00 2')).toEqual(['問6[0.12-0.26] 通常 −2  ""']);
  });
  it('点が先に付いている設問でも、なぞった後の最初の数字は点', async () => {
    expect(await a1('n x なぞる2-00 0 c')).toEqual(['判定 2-a 得ていない ', '問2[0.12-0.26] 通常 −4 2-a "c"']);
    expect(await a1('n x なぞる2-00 c')).toEqual(['判定 2-a 得ていない ', '書きかけ 問2[0.12-0.26] 通常 4 "c"']);
  });
  it('書いている間の近道キーの字は、文', async () => {
    expect(await a1('なぞる1-00 h u o x')).toEqual(['書きかけ 問1[0.12-0.26] 通常 null "huox"']);
  });
  it('行き先のない字は、入れず、働かせず、知らせる', async () => {
    const { out, toasts } = await same(read('a n o Enter 3'));
    expect([out.answers.a1, out.question, out.field]).toEqual([[], '1', null]);
    expect(toasts).toEqual([]);      // 6秒で消える
    expect((await a1('a Escape o'))).toEqual(['○ 問1']);
  });
  it('次の答案へ移るキーの後は、次の答案に効く', async () => {
    const { answers } = (await same(read('o ⌥↓ o'))).out;
    expect([answers.a1, answers.a2]).toEqual([['○ 問1'], ['○ 問1']]);
  });
});

describe('見つけた違い', () => {
  it.each([
    'n Enter o', 'o Enter', 'なぞる2-01 [close] Enter なぞる1-11 a', 'なぞる5-22 なぞる2-12 t', 'なぞる5-23 なぞる5-33', '枠外5 [total] ⇧n 1', '枠外1 3 Enter Enter a',
    '枠外4 Enter [paper:2] 枠外4', 'なぞる2-33 3 7 Enter a', 'なぞる3-33 1 なぞる3-22 0', 'なぞる3-22 3 [close] 0', 'なぞる3-22 3 [last:3]', 'なぞる4-01 j Backspace',
    'なぞる4-01 Enter [last:3]', '枠外3 0 [yes] [total]', '枠外5 [total] Enter', '枠外5 余白4 b なぞる6-22 Escape', '枠外6 Escape n x 2 x 枠外3', 'なぞる4-22 2 p', '⌘z 語3-30 k',
    'なぞる4-01 0 t j なぞる5-33 Enter なぞる4-11 Enter b', '枠外2 o ⌥↓ Escape', '枠外1 n Backspace', 'なぞる3-22 3 空白 b', 'なぞる3-22 a 空白 b', 'なぞる6-01 [paper:5] f なぞる5-11', 'o f k Escape なぞる4-33', '枠外1 2 [yes] 3 ⌥↓',
    'なぞる1-01 2 a なぞる6-00 j k 3', 'なぞる1-01 2 ⌥↓ なぞる6-00 3 b',
  ])('%s', async (ops) => { await same(read(ops)); });
  it('乱数の列', { timeout: 20000 }, async () => {
    for (let seed = 1; seed <= 6; seed++) {
      const ops = sequence(seed).filter((o) => !/⌘z/.test(o.what ?? ''));      // 元に戻す量は、文をまとめて送る間で変わる
      await same(ops);
    }
  });
});
