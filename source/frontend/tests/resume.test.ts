import { beforeEach, describe, expect, it } from 'vitest';
import { answerToResume, questionToResume, rememberSeen, seenPage } from '../src/store/resume';
import type { Field } from '../src/types/contract';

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
  it('最後に選んでいた設問へ戻る。そのページになければ、ページのいちばん上の設問', () => {
    const f = (question_id: string, page: number, y: number) => ({ question_id, page, role: 'answer', deleted: false, box: [0, y, 1, y + 0.1] }) as Field;
    const fields = [f('1', 1, 0.1), f('3', 2, 0.5), f('2', 2, 0.1)];
    const back = (page: number | null) => questionToResume('p', 'a01', page, fields, ['1', '2', '3']);
    expect([back(null), back(2)]).toEqual(['1', '2']);
    rememberSeen('p', 'a01', 2, '3');
    expect([back(2), back(1), back(9)]).toEqual(['3', '1', '3']);
  });
  it('控えが壊れていても開ける', () => {
    store.set('tensaku_studio_resume', '{');
    expect([seenPage('p', 'a01'), answerToResume('p', answers)]).toEqual([null, 'a02']);
  });
});
