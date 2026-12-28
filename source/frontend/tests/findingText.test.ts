import { describe, expect, it } from 'vitest';
import { BOX, joinFinding, splitFinding, toggleBox } from '../src/lib/findingText';
import type { IssueText } from '../src/types/contract';

const text = (p: Partial<IssueText>): IssueText => ({ error_kind: '', corrected: '', on_answer: '', on_answer_auto: false, rule: '', why: '', ...p });

describe('指摘の1つの欄', () => {
  it('3か所の文は、往復しても変わらない', () => {
    for (const [kind, t] of [
      ['通常', text({ on_answer: '主語の誤りです。', rule: 'everyone：だれでも', why: '狭くなります。\n次は確かめましょう。' })],
      ['通常', text({ on_answer: '主語の誤りです。', why: '狭くなります。' })],
      ['通常', text({ rule: 'a\nb', why: 'c' })],
      ['減点なし', text({ why: '意味は通ります。\n「家庭」の方が合います。' })],
      ['うっかり', text({ on_answer: 'つづりの誤りです。' })],
    ] as const) expect({ ...t, ...splitFinding(kind, joinFinding(kind, t)) }).toEqual(t);
  });
  it('1行目は記号の横、囲んだ行は四角、残りはその下', () => {
    expect(splitFinding('通常', `一\n${BOX}二\n三\n四`)).toMatchObject({ on_answer: '一', rule: '二', why: '三\n四' });
    expect(splitFinding('通常', '一\n二')).toMatchObject({ on_answer: '一', rule: '', why: '二' });
  });
  it('印が行の途中へ動いても、囲んだまま。印は文に残らない', () => {
    expect(splitFinding('通常', `一\n二${BOX}の頭\n三${BOX}`)).toMatchObject({ on_answer: '一', rule: '二の頭\n三', why: '' });
  });
  it('空の行だけの印は無視する', () => {
    expect(splitFinding('通常', `一\n${BOX}\n二`)).toMatchObject({ rule: '', why: '二' });
  });
  it('前からの自動の文も、刷られる形で出す', () => {
    expect(joinFinding('通常', text({ on_answer_auto: true, corrected: 'went', why: '理由' }))).toBe('“went” と直しましょう。\n理由');
  });
  it('カーソルの行を囲む・やめる。囲むのは1か所だけ', () => {
    const on = toggleBox('一\n二番\n三', 3, 3);
    expect(on).toEqual({ text: `一\n${BOX}二番\n三`, caret: 4 });
    expect(toggleBox(on.text, on.caret, on.caret)).toEqual({ text: '一\n二番\n三', caret: 3 });
    expect(toggleBox(on.text, on.text.length, on.text.length).text).toBe(`一\n二番\n${BOX}三`);
  });
  it('行末の改行しか選ばれていない行は、囲まない', () => {
    // ⌥⇧↑ で段落を選ぶと、前の行の改行が入る
    expect(toggleBox('一\n二番\n三', 1, 4).text).toBe(`一\n${BOX}二番\n三`);
    expect(toggleBox('一\n二番\n三', 2, 5).text).toBe(`一\n${BOX}二番\n三`);
    expect(toggleBox('一\n\n二番', 1, 5).text).toBe(`一\n\n${BOX}二番`);
    expect(toggleBox('一\n二番\n三', 0, 4).text).toBe(`${BOX}一\n${BOX}二番\n三`);
    // 囲んだ後に同じように選べば、やめられる
    expect(toggleBox(`一\n${BOX}二番\n三`, 1, 5).text).toBe('一\n二番\n三');
  });
});
