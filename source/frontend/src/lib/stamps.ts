/**
 * 小問番号の横に付く印（はなまる・Good! など）の案内。付けるかどうかを決めるのは組版の道具で、ここは何が付くかを先に伝えるだけ。
 * 決まり: 満点＝自分の言葉の一言があると、はなまる（1ページに1つ・配点の大きい問題）。
 * 部分点＝一言があると、直す所が1つなら「おしい！」、8割以上なら「Great!」、5割以上なら「Good!」。0点＝一言があると「Nice try!」（白紙には付かない）。
 */
import type { QuestionScore } from '../types/contract';
import { FULL_MARK } from './fullMarks';

/** blank: 白紙。何も付かない */
export function stampWord(score: QuestionScore, blank: boolean): string | null {
  const { subtotal: got, max_points: max } = score;
  if (got >= max) return 'はなまる';
  if (got <= 0) return blank ? null : 'Nice try!';
  // 同じ項目を2か所で指摘しても1つ。加点で途中の点の項目は、落とした数に入らない
  const lost = score.items.filter((i) => i.points < 0 || i.result === '得ていない').length;
  if (lost === 1) return 'おしい！';
  return got >= 0.8 * max ? 'Great!' : got >= 0.5 * max ? 'Good!' : null;
}

export function stampHint(score: QuestionScore | undefined, blank: boolean, body: string): string | null {
  const word = score ? stampWord(score, blank) : null;
  if (!word) return null;
  const own = body.trim();
  if (word === 'はなまる') {
    return own && own !== FULL_MARK ? 'はなまるが付きます（1ページに1つ、配点の大きい問題に）' : '自分の言葉でほめると、○がはなまるになります';
  }
  return own ? `「${word}」の印が付きます` : `一言書くと「${word}」の印が付きます`;
}
