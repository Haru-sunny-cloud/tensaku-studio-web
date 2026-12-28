/** 課題の入力（下書き）とサーバーへ送る形の行き来。画面に出さない値が、保存し直しても消えないこと */
import { describe, expect, it } from 'vitest';
import {
  changeMethodFrom, draftFrom, draftFromSheet, emptyDraft, fillFromSheet, mismatchesOf, openFor, nextPoints, partsOf, problemOf, sectionOf, toAssignmentInput, typedContent, type AssignmentDraft, type QuestionRow,
} from '../src/lib/assignmentDraft';
import type { Assignment, AssignmentInput } from '../src/types/contract';

type Q = AssignmentInput['questions'][number];
const question = (id: string, extra: Partial<Q> = {}): Q => ({
  id, title: `問${id}`, max_points: 10, method: '減点', question_type: '和訳', prompt: '', model_answer: '', deduction_cap: null,
  sections: [], items: [], ...extra,
});
const saved = (...questions: Q[]) => ({ course: '作り話', round: 1, questions }) as unknown as Assignment;
const edit = (draft: AssignmentDraft, change: (q: QuestionRow) => Partial<QuestionRow>, at = 0): AssignmentDraft => ({
  ...draft, questions: draft.questions.map((q, i) => (i === at ? { ...q, ...change(q) } : q)),
});

const SECTIONS = [{ id: 's1', name: '文構造', max_points: 4 }, { id: 's2', name: '和訳', max_points: 6 }];
const FULL = question('1', {
  question_type: '英作文', prompt: '作り話の問題文\n2行目 ', model_answer: ' 作り話の模範解答', deduction_cap: 8, sections: SECTIONS,
  items: [{ id: 'x-1', label: ' 時制 ', points: 2, section_id: 's2' }, { id: 'x-2', label: '', points: 9, section_id: 's1' }],
});

describe('課題の下書き', () => {
  it('「…」で足せるのは、減点は区分と減点の上限、加点・一致は区分と基準の項目', () => {
    expect(partsOf('減点')).toEqual(['sections', 'cap']);
    expect(partsOf('加点')).toEqual(['sections', 'items']);
    expect(partsOf('一致')).toEqual(['sections', 'items']);
  });

  it('番号と配点だけで通る。加点・一致は「正答」の項目が自動で付く', () => {
    const draft = edit({ ...emptyDraft(), course: '作り話' }, () => ({ max: '10' }));
    expect(problemOf(draft)).toBeNull();
    expect(toAssignmentInput(draft).questions[0]).toEqual(question('1'));
    for (const method of ['加点', '一致'] as const) {
      expect(toAssignmentInput(edit(draft, () => ({ method }))).questions[0].items)
        .toEqual([{ id: '1-1', label: '正答', points: 10, section_id: null }]);
    }
  });

  it('画面に出さない値は、開いて保存し直しても1字も変わらない', () => {
    expect(toAssignmentInput(draftFrom(saved(FULL))).questions).toEqual([FULL]);
  });

  it('配点だけを直しても、隠した項目は変わらず、直しようのない知らせも出ない', () => {
    const draft = edit(draftFrom(saved({ ...FULL, sections: [], deduction_cap: null, items: [{ id: 'x-1', label: '時制', points: 9, section_id: null }] })), () => ({ max: '5' }));
    expect(problemOf(draft)).toBeNull();
    expect(mismatchesOf(draft.questions[0])).toEqual([]);
    expect(toAssignmentInput(draft).questions[0].items).toEqual([{ id: 'x-1', label: '時制', points: 9, section_id: null }]);
  });

  it('隠した項目の区分を消したら、残る区分か、区分なしに付け替える', () => {
    const without = (left: number) => edit(draftFrom(saved(FULL)), (q) => {
      const sections = q.sections.slice(0, left);
      return { sections, items: q.items.map((i) => (sections.some((s) => s.key === i.section) ? i : { ...i, section: null })) };
    });
    expect(toAssignmentInput(without(1)).questions[0].items.map((i) => [i.id, i.section_id])).toEqual([['x-1', 's1'], ['x-2', 's1']]);
    expect(toAssignmentInput(without(0)).questions[0].items.map((i) => [i.id, i.section_id])).toEqual([['x-1', null], ['x-2', null]]);
  });

  it('減点→加点→減点と替えても項目は残る。加点の間に崩した行は保存済みの値に戻り、書きかけの行は送らない', () => {
    const items = [{ id: 'x-1', label: '時制', points: 4, section_id: null }, { id: 'x-2', label: '語順', points: 6, section_id: null }];
    const draft = draftFrom(saved(question('1', { items })));
    const plus = edit(draft, () => ({ method: '加点' }));
    expect(toAssignmentInput(plus).questions[0].items).toEqual(items);
    const broken = edit(plus, (q) => ({
      items: [{ ...q.items[0], points: '' }, { ...q.items[1], label: ' ' }, { key: -1, id: '', label: '書きかけ', points: '', section: null }],
    }));
    expect(problemOf(broken)).toBe('問1の基準の点を入れてください。');
    const back = edit(broken, () => ({ method: '減点' }));
    expect(problemOf(back)).toBeNull();
    expect(toAssignmentInput(back).questions[0].items).toEqual(items);
  });

  it('打った設問の番号が、画面に出ない項目のIDと重なったら、項目のIDのほうを替える', () => {
    const draft = draftFrom(saved(question('1', { items: [{ id: '1-1', label: '時制', points: 2, section_id: null }] }), question('2')));
    const input = toAssignmentInput(edit(draft, () => ({ id: '1-1' }), 1));
    const ids = input.questions.flatMap((q) => [q.id, ...q.items.map((i) => i.id)]);
    expect(new Set(ids).size).toBe(ids.length);
    expect(input.questions[0].items[0]).toMatchObject({ label: '時制', points: 2 });
  });

  it('配点の Enter は次の設問へ、shift なら前へ。端では動かず、設問も足さない', () => {
    expect([0, 1, 2].map((at) => nextPoints(at, 3, false))).toEqual([1, 2, null]);
    expect([0, 1, 2].map((at) => nextPoints(at, 3, true))).toEqual([null, 0, 1]);
    expect(nextPoints(0, 1, false)).toBeNull();
  });

  it('「入力した…」に出すのは、自分で打った物だけ。減点の上限と、自動の「正答」では出さない', () => {
    const of = (...q: Q[]) => typedContent(saved(...q).questions);
    const auto = (method: Q['method'], sections: Q['sections'] = []) => toAssignmentInput({
      ...draftFrom(saved(question('1', { method, sections }))),
    }).questions[0];
    expect(of(question('1', { deduction_cap: 5, prompt: ' \n' }))).toEqual([]);
    for (const method of ['加点', '一致'] as const) {
      expect(auto(method).items).toHaveLength(1);
      expect(of(auto(method))).toEqual([]);
      expect(auto(method, SECTIONS).items).toHaveLength(2);
      expect(of(auto(method, SECTIONS))).toEqual([]);
    }
    expect(of(question('1', { method: '加点', items: [{ id: '1-1', label: '時制', points: 10, section_id: null }] }))).toEqual(['採点基準']);
    expect(of(question('1', { model_answer: '作り話' }), question('2', { prompt: '作り話' }))).toEqual(['問題', '模範解答']);
    expect(of(FULL)).toEqual(['問題', '模範解答', '採点基準']);
  });

  it('指摘の一覧に、自動で付いた「正答」は出さない。自分で打った項目と区分は出す', () => {
    const at = (q: Q) => sectionOf(saved(q).questions[0], { item_id: '1-1', section_id: null });
    expect(at(question('1', { method: '加点', items: [{ id: '1-1', label: '正答', points: 10, section_id: null }] }))).toBe('');
    expect(at(question('1', { method: '加点', items: [{ id: '1-1', label: '時制', points: 10, section_id: null }] }))).toBe('時制');
    expect(at(question('1', { method: '加点', sections: SECTIONS, items: [{ id: '1-1', label: '時制', points: 6, section_id: 's2' }] }))).toBe('和訳');
  });

  it('点が合わない知らせでは、「一致」を「○×」と書く', () => {
    const q = question('1', { method: '一致', items: [{ id: '1-1', label: '記号', points: 3, section_id: null }] });
    expect(mismatchesOf(draftFrom(saved(q)).questions[0])).toEqual(['項目の合計が3点（配点10点）']);
  });
});

describe('答案の用紙から読んだ下書き', () => {
  const sheet = { title: '英語基礎演習② 不定詞～関係詞（第２回）', questions: [{ id: '1-(1)', points: 3 }, { id: '4-問1', points: 12 }, { id: '5', points: null }] };
  it('講座名の字は変えず、回と設問を入れる', () => {
    const d = draftFromSheet(sheet);
    expect([d.course, d.round]).toEqual(['英語基礎演習② 不定詞～関係詞', '2']);
    expect(d.questions.map((q) => [q.id, q.max, q.method])).toEqual([['1-(1)', '3', '一致'], ['4-問1', '12', '減点'], ['5', '', '減点']]);
  });
  const brief = (d: AssignmentDraft) => [d.course, d.round, ...d.questions.map((q) => `${q.id}/${q.max}/${q.method}`)];
  it('何も書いていなければ、全部を埋める。埋めた後は、別の用紙でも変えない', () => {
    expect(openFor(emptyDraft())).toEqual({ course: true, round: true, questions: true });
    const d = fillFromSheet(emptyDraft(), sheet);
    expect(brief(d)).toEqual(brief(draftFromSheet(sheet)));
    expect(openFor(d)).toEqual({ course: false, round: false, questions: false });
    expect(brief(fillFromSheet(d, { title: '別（第9回）', questions: [{ id: '9', points: 9 }] }))).toEqual(brief(d));
  });
  it('待つ間に打った講座名と回は残し、設問は埋める', () => {
    const d = fillFromSheet({ ...emptyDraft(), course: '打った名前', round: '1', roundSet: true }, sheet);
    expect(brief(d)).toEqual(['打った名前', '1', '1-(1)/3/一致', '4-問1/12/減点', '5//減点']);
  });
  it('待つ間に打った1問目の配点は残し、行も入れ替えない（打っている欄が消えないように）', () => {
    const typed = edit(emptyDraft(), () => ({ max: '7' }));
    const d = fillFromSheet(typed, sheet);
    expect(d.questions.map((q) => q.max)).toEqual(['7', '12', '']);
    expect(d.questions[0].key).toBe(typed.questions[0].key);
  });
  it('番号や設問の数を決めていたら、設問には触れない', () => {
    const named = edit(emptyDraft(), () => ({ id: '3', typed: true }));
    expect(fillFromSheet(named, sheet).questions).toEqual(named.questions);
    const two = { ...emptyDraft(), questions: [...emptyDraft().questions, ...emptyDraft().questions] };
    expect(fillFromSheet(two, sheet).questions).toEqual(two.questions);
  });
});

it('採点のしかたは、同じ大問の続きだけに入る', () => {
  const ids = ['2-(5)', '3-(1)', '3-(2)', '3-(3)', '4-問1'];
  const d = draftFromSheet({ title: '', questions: ids.map((id) => ({ id, points: 4 })) });
  expect(changeMethodFrom(d.questions, 1, '加点').map((q) => q.method)).toEqual(['一致', '加点', '加点', '加点', '一致']);
  expect(changeMethodFrom(d.questions, 3, '減点').map((q) => q.method)).toEqual(['一致', '一致', '一致', '減点', '一致']);
});
