import { beforeEach, describe, expect, it } from 'vitest';
import { answerToResume, rememberSeen, seenPage } from '../src/store/resume';

const store = new Map<string, string>();
beforeEach(() => {
  store.clear();
  (globalThis as { localStorage?: unknown }).localStorage = { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v) };
});

describe('続きから', () => {
  const answers = [{ id: 'a01', status: 'exported' }, { id: 'a02', status: 'editing' }, { id: 'a03', status: 'not_started' }];
  it('最後に開いていた答案と、そのページへ戻る', () => {
    rememberSeen('p', 'a03', 4);
    rememberSeen('p', 'a01', 2);
    expect(answerToResume('p', answers)).toBe('a01');
    expect([seenPage('p', 'a01'), seenPage('p', 'a03'), seenPage('p', 'a02')]).toEqual([2, 4, null]);
  });
  it('初めて・消えた答案の時は、書き出していない物から', () => {
    expect(answerToResume('p', answers)).toBe('a02');
    rememberSeen('p', 'a09', 1);
    expect(answerToResume('p', answers)).toBe('a02');
    expect(answerToResume('p', [])).toBeNull();
  });
  it('控えが壊れていても開ける', () => {
    store.set('tensaku_studio_resume', '{');
    expect([seenPage('p', 'a01'), answerToResume('p', answers)]).toEqual([null, 'a02']);
  });
});
