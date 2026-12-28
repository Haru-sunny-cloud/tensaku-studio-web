import { describe, expect, it } from 'vitest';
import { stampHint } from '../src/lib/stamps';
import { FULL_MARK } from '../src/lib/fullMarks';
import type { ItemScore, QuestionScore } from '../src/types/contract';

const item = (points: number, result: ItemScore['result'] = '得た'): ItemScore => ({ item_id: `i${points}`, result, points, display: null, discretionary: false });
const score = (subtotal: number, ...items: ItemScore[]): QuestionScore =>
  ({ question_id: 'q', method: '減点', max_points: 10, subtotal, display: '', items });

describe('印の案内', () => {
  it('満点は、自分の言葉でほめた時だけはなまる', () => {
    expect(stampHint(score(10), false, '')).toContain('○がはなまるになります');
    expect(stampHint(score(10), false, FULL_MARK)).toContain('○がはなまるになります');
    expect(stampHint(score(10), false, '熟語をよく読めています。')).toContain('はなまるが付きます');
  });
  it('部分点は、落とした項目の数と点で言葉が変わる', () => {
    expect(stampHint(score(9, item(-1), item(0)), false, '')).toContain('おしい！');
    expect(stampHint(score(8, item(-1), item(-1)), false, '一言')).toContain('Great!');
    expect(stampHint(score(5, item(-3), item(-2)), false, '')).toContain('Good!');
    expect(stampHint(score(4, item(-3), item(-3)), false, '')).toBeNull();
  });
  it('加点は、得ていない項目だけを落とした数に入れる', () => {
    expect(stampHint(score(8, item(5), item(3)), false, '')).toContain('Great!');
    expect(stampHint(score(5, item(5), item(0, '得ていない')), false, '')).toContain('おしい！');
  });
  it('0点は、白紙でなければ付く。点がまだなら何も出さない', () => {
    expect(stampHint(score(0), false, '')).toContain('Nice try!');
    expect(stampHint(score(0), true, '')).toBeNull();
    expect(stampHint(undefined, false, '')).toBeNull();
  });
});
