import { describe, expect, it } from 'vitest';
import { stampHint, wordNow } from '../src/lib/stamps';
import { FULL_MARK } from '../src/lib/fullMarks';
import type { ItemScore, QuestionScore, Score } from '../src/types/contract';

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

describe('紙に出してよい言葉', () => {
  const of = (...got: number[]) => ({ ungraded_item_ids: ['x'], questions: got.map((n, i) => ({ ...score(n, item(n - 10)), question_id: `1-(${i + 1})` })) }) as unknown as Score;
  const now = (s: Score, id = '1-(1)', body = '', unmarked: string[] = []) => wordNow(id, s, new Set(unmarked), false, body);
  it('Excellent! は、大問の全部の小問を採点して満点の時だけ。最初の小問に付く', () => {
    expect(now(of(10, 10))).toBe('Excellent!');
    expect(now(of(10, 10), '1-(2)')).toBeNull();
    expect(now(of(10, 9))).toBeNull();
    expect(now(of(10, 10), '1-(1)', '', ['1-(2)'])).toBeNull();
    expect(now(of(10))).toBeNull();
    const open = of(10, 10);
    open.questions[1].items = [{ ...item(0), item_id: 'x' }];
    expect(now(open)).toBeNull();
  });
  it('部分点と0点の言葉は、短評がある時だけ', () => {
    expect([now(of(9)), now(of(9), '1-(1)', '一言'), now(of(0), '1-(1)', '一言')]).toEqual([null, 'おしい！', 'Nice try!']);
  });
});
