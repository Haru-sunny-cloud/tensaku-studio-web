import { describe, expect, it } from 'vitest';
import { letterAt, traced, tracedIssue } from '../src/lib/nextAnswer';
import type { Answer, NextPageRun } from '../src/types/contract';

const run = (line: number, start: number, n: number, y: number, field_id = 'f'): NextPageRun =>
  ({ field_id, line, start, y0: y, y1: y + 0.02, edges: Array.from({ length: n + 1 }, (_, i) => 0.1 + i * 0.02) });
const JA = ['他人の言うことに賛成するか', '受け入れるのが普通だった'];
const EN = ['There are differences.'];
const ja = (_: string, line: number) => JA[line];

describe('続きのページの打った文をなぞる', () => {
  const runs = [run(0, 0, 8, 0.1), run(0, 8, 5, 0.13), run(1, 0, 12, 0.13)];
  runs[2].edges = runs[2].edges.map((e) => e + 0.1);
  it('押した所の字が分かる', () => {
    expect(letterAt(runs, [0.151, 0.11])).toEqual({ run: 0, at: 2 });
    expect(letterAt(runs, [0.9, 0.11])).toEqual({ run: 0, at: 7 });
  });
  it('刷った行の折り返しをまたいでも、1つの範囲になる', () => {
    const t = traced(runs, ja, { run: 0, at: 3 }, { run: 1, at: 3 })!;
    expect(t.spans).toEqual([{ line: 0, chars: [3, 12] }]);
    expect(JA[0].slice(3, 12)).toBe('言うことに賛成する');
    expect(t.bands).toHaveLength(2);
  });
  it('右から左へなぞっても同じ。元の行をまたげば、行ごとの範囲になる', () => {
    expect(traced(runs, ja, { run: 2, at: 1 }, { run: 1, at: 0 })!.spans).toEqual([{ line: 0, chars: [8, 13] }, { line: 1, chars: [0, 2] }]);
  });
  it('英文は語の途中で切らず、句点は入れない', () => {
    const r = [run(0, 0, EN[0].length, 0.1)];
    expect(traced(r, () => EN[0], { run: 0, at: 7 }, { run: 0, at: 14 })!.spans).toEqual([{ line: 0, chars: [6, 21] }]);
  });

  const issue = (id: string, chars: [number, number] | null) => ({ id, question_id: 'q', target: { type: 'spans', mark: 'underline', field_id: 'f', spans: [{ line: 0, chars }] } });
  const answer = { issues: [issue('a', [0, 3]), issue('b', [3, 11])] } as unknown as Answer;
  const t = traced(runs, ja, { run: 0, at: 2 }, { run: 1, at: 3 })!;
  it('いちばん重なる下線の指摘を直す。開いている指摘に少しでも重なれば、そちら', () => {
    expect(tracedIssue(answer, 'q', t, null, null)?.id).toBe('b');
    expect(tracedIssue(answer, 'q', t, 'a', null)?.id).toBe('a');
    expect(tracedIssue(answer, 'q', t, null, 'a')?.id).toBe('a');
  });
  it('重なる下線がなく、どの指摘か決まらなければ、選ばない', () => {
    const far = traced(runs, ja, { run: 2, at: 1 }, { run: 2, at: 3 })!;
    expect(tracedIssue(answer, 'q', far, null, null)).toBeNull();
    expect(tracedIssue(answer, 'q', far, 'b', null)?.id).toBe('b');
  });
});
