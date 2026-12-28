/** 乱数で操作の列を作る。同じ種からは同じ列 */
import type { Op, Pace } from './user';

export function random(seed: number) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const LETTERS = 'abnoxjkuhztpfe';

export function sequence(seed: number): Op[] {
  const r = random(seed);
  const pick = <T,>(all: readonly T[]) => all[Math.floor(r() * all.length)];
  const key = (what: string): Op => ({ do: 'key', what });
  const trace = (): Op => { const a = Math.floor(r() * 4); return { do: 'trace', at: [Math.floor(r() * 6), a, Math.min(3, a + Math.floor(r() * 2))] }; };
  const word = (n: number) => Array.from({ length: n }, () => key(pick([...LETTERS])));
  const digit = () => key(pick(['0', '1', '2', '3', '3', '7']));
  // 人のよくする続きと、でたらめを混ぜる
  const parts: [number, () => Op[]][] = [
    [6, () => [trace(), digit(), ...word(2)]],
    [1, () => [trace(), r() < 0.5 ? digit() : key('a'), key(' '), ...word(1)]],
    [3, () => [trace(), digit(), key('Enter'), ...word(1), key('Enter'), ...word(1)]],
    [2, () => [trace(), digit(), { do: 'insert', what: '例文' }, key('Enter'), { do: 'insert', what: '決まり' }, key('⌘e'), key('Enter'), ...word(1)]],
    [2, () => [trace(), digit(), { do: 'kana', what: 'しゅご' }, key('Enter'), ...word(1)]],
    [2, () => [trace(), ...word(2)]],
    [3, () => [trace()]],
    [2, () => [{ do: 'outside', at: [Math.floor(r() * 6), 0, 0] }]],
    [2, () => [{ do: 'outside', at: [Math.floor(r() * 6), 0, 0] }, digit(), pick([key('Enter'), { do: 'press', what: 'yes' } as Op, { do: 'press', what: 'no' } as Op, trace()]), digit()]],
    [2, () => [{ do: 'word', at: [Math.floor(r() * 6), Math.floor(r() * 4), 0] }]],
    [1, () => [{ do: 'blank', at: [Math.floor(r() * 6), 0, 0] }]],
    [6, () => [digit()]],
    [5, () => word(1)],
    [4, () => [key('Escape')]],
    [2, () => [key('⌘Enter')]],
    [4, () => [key('Enter')]],
    [2, () => [key('n'), key('Enter'), ...word(2)]],
    [3, () => [key(pick(['n', '⇧n', 'j', 'k']))]],
    [4, () => [key(pick(['o', 'x']))]],
    [2, () => [key(pick(['⌥↓', '⌥↑']))]],
    [3, () => [key(pick(['⌘z', '⌘z', '⇧⌘z']))]],
    [1, () => [key('Tab')]],
    [1, () => [key(pick(['ArrowUp', 'ArrowDown']))]],
    [2, () => [key('Backspace')]],
    [1, () => [{ do: 'insert', what: 'まとめ' }]],
    [5, () => [{ do: 'press', what: pick(['row:1', 'row:3', 'total', 'paper:2', 'paper:5', 'circle:1', 'circle:2', 'last:2', 'last:3', 'circle:6', 'comment', 'text', 'close', 'point:0', 'point:2', 'yes', 'no', 'overall']) }]],
  ];
  const total = parts.reduce((n, [w]) => n + w, 0);
  const out: Op[] = [];
  const want = 3 + Math.floor(r() * 9);
  while (out.length < want) {
    let at = r() * total;
    out.push(...parts.find(([w]) => (at -= w) < 0)![1]());
  }
  return out;
}

/** 打つ速さ（0〜400ミリ秒）・離すまでの長さ（次を押した後まで残ることもある）・返事の遅れ（0〜1.5秒） */
export function timing(seed: number) {
  const r = random(seed ^ 0x5bd1e995);
  const most = [30, 120, 250, 400][Math.floor(r() * 4)];
  const slow = [20, 300, 1500][Math.floor(r() * 3)];
  const paces: Pace[] = Array.from({ length: 60 }, () => ({ gap: Math.floor(r() * most), hold: 20 + Math.floor(r() * 180) }));
  return { pace: (i: number) => paces[i % 60], late: () => Math.floor(r() * slow) };
}
export const say = (ops: Op[]) => ops.map((o) => (o.do === 'key' ? (o.what === ' ' ? '空白' : o.what) : o.do === 'insert' ? `«${o.what}»` : o.do === 'kana' ? `〈${o.what}〉` : o.do === 'press' ? `[${o.what}]` : `${{ trace: 'なぞる', outside: '枠外', word: '語', blank: '余白' }[o.do]}${o.at![0] + 1}${o.do === 'trace' || o.do === 'word' ? `-${o.at![1]}${o.at![2]}` : ''}`)).join(' ');
/** say の形から操作へ戻す */
export const read = (s: string): Op[] => s.split(' ').filter(Boolean).map((w) => {
  let m;
  if ((m = /^なぞる(\d)-(\d)(\d)$/.exec(w))) return { do: 'trace', at: [+m[1] - 1, +m[2], +m[3]] };
  if ((m = /^語(\d)-(\d)(\d)$/.exec(w))) return { do: 'word', at: [+m[1] - 1, +m[2], +m[3]] };
  if ((m = /^枠外(\d)$/.exec(w))) return { do: 'outside', at: [+m[1] - 1, 0, 0] };
  if ((m = /^余白(\d)$/.exec(w))) return { do: 'blank', at: [+m[1] - 1, 0, 0] };
  if ((m = /^\[(.*)\]$/.exec(w))) return { do: 'press', what: m[1] };
  if ((m = /^«(.*)»$/.exec(w))) return { do: 'insert', what: m[1] };
  if ((m = /^〈(.*)〉$/.exec(w))) return { do: 'kana', what: m[1] };
  return { do: 'key', what: w === '空白' ? ' ' : w };
});
