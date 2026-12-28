import { describe, expect, it } from 'vitest';
import { sameAssignment, sameNamed } from '../src/lib/sameCourse';
import { answerLabel, screenLabel } from '../src/lib/labels';
import type { Answer, Project, ProjectSummary } from '../src/types/contract';

const course = (id: string, name: string, updated_at = '2026-12-28T10:00:00', completed = false) => ({ id, name, updated_at, completed }) as ProjectSummary;

describe('同じ講座の2人目', () => {
  it('空白と全角半角の違いは、同じ講座とみる', () => {
    expect(sameNamed([course('a', '英語 基礎演習Ⅰ 第2回')], '英語　基礎演習I', '２').map((p) => p.id)).toEqual(['a']);
  });
  it('回が違えば、別の講座', () => {
    expect(sameNamed([course('a', '英語 第2回')], '英語', '12')).toEqual([]);
    expect(sameNamed([course('a', '英語 第2回')], '', '2')).toEqual([]);
  });
  it('もう分かれている時は、作業中で最近さわった方', () => {
    const list = [course('done', '英語 第2回', '2026-12-28T12:00:00', true), course('old', '英語 第2回', '2026-12-01T10:00:00'), course('new', '英語 第2回')];
    expect(sameNamed(list, '英語', '2').map((p) => p.id)).toEqual(['new', 'old', 'done']);
  });
  it('講座の中に同じ課題がなければ、足す道は出さない', () => {
    const project = { assignments: [{ id: 'x', course: '英語', round: 3 }] } as Project;
    expect(sameAssignment(project, '英語', '2')).toBeUndefined();
    expect(sameAssignment(project, '英語', '3')?.id).toBe('x');
  });
});

describe('同じ名前のファイルが並ぶ時の、画面の呼び名', () => {
  const a = (id: string, source_name: string, name = '') => ({ id, source_name, student: { name, course: '' } }) as Answer;
  it('氏名があれば氏名、なければ番号。書き出しの名前は変えない', () => {
    const all = [a('a01', '答案', '見本 花子'), a('a02', '答案')];
    expect(all.map((x) => screenLabel(x, all))).toEqual(['見本 花子', '答案 (2)']);
    expect(all.map((x) => answerLabel(x, all))).toEqual(['答案 (1)', '答案 (2)']);
  });
  it('名前が違うファイルは、氏名があってもファイルの名前のまま', () => {
    const all = [a('a01', '答案01', '見本 花子'), a('a02', '答案02')];
    expect(screenLabel(all[0], all)).toBe('答案01');
  });
});
