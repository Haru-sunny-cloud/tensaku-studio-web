/** なぞった跡から選ぶ語。位置は作り物 */
import { describe, expect, it } from 'vitest';
import { pickWords } from '../src/lib/pick';
import type { Field, LineUnits, Point } from '../src/types/contract';

const [W, H] = [1000, 1400];
const row = (top: number, bottom: number) => ({ top: [top, 0], bottom: [bottom, 0], text: null });
const field = (origin: 'rule' | 'ink') => ({ id: 'f', role: 'answer', box: [0.1, 0.2, 0.9, 0.32], rows: [row(0.2, 0.24), row(0.24, 0.28), row(0.28, 0.32)], rows_origin: origin }) as unknown as Field;
const words: [number, number][] = [[0.1, 0.2], [0.22, 0.32], [0.34, 0.44]];
const lines = [0, 1, 2].map((line) => ({ field_id: 'f', line, script: 'en', units: words, atoms: words })) as unknown as LineUnits[];
const drag = (from: Point, to: Point, origin: 'rule' | 'ink' = 'rule') =>
  pickWords({ path: [from, [(from[0] + to[0]) / 2, (from[1] + to[1]) / 2], to], alt: false }, lines, [field(origin)], W, H)?.units.map((u) => [u.line, u.x0]);

describe('なぞった語', () => {
  it('隣の語を数ピクセルかすっただけなら入れない', () => {
    expect(drag([0.196, 0.265], [0.324, 0.265])).toEqual([[1, 0.22]]);
    expect(drag([0.18, 0.265], [0.36, 0.265])).toEqual([[1, 0.1], [1, 0.22], [1, 0.34]]);
  });
  it('字のすぐ下をなぞっても、次の行にならない', () => {
    expect(drag([0.22, 0.283], [0.32, 0.283])).toEqual([[1, 0.22]]);
    expect(drag([0.22, 0.286], [0.32, 0.286], 'ink')).toEqual([[1, 0.22]]);
  });
  it('字の上をなぞっても、前の行にならない', () => {
    expect(drag([0.22, 0.252], [0.32, 0.252])).toEqual([[1, 0.22]]);
  });
  it('2行にまたがってなぞれる', () => {
    expect(drag([0.34, 0.265], [0.2, 0.305])).toEqual([[1, 0.34], [2, 0.1]]);
  });
});
