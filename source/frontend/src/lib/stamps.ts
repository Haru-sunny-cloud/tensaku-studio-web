/**
 * 小問番号の横に付く印（はなまる・Good! など）の案内。付けるかどうかを決めるのは組版の道具で、ここは何が付くかを先に伝えるだけ。
 * 決まり: 満点＝自分の言葉の一言があると、はなまる（1ページに1つ・配点の大きい問題）。
 * 大問の全部の小問が満点なら、その最初の小問に「Excellent!」（一言は要らない）。
 * 部分点＝一言があると、直す所が1つなら「おしい！」、8割以上なら「Great!」、5割以上なら「Good!」。0点＝一言があると「Nice try!」（白紙には付かない）。
 */
import type { Field, Question, QuestionScore, Score } from '../types/contract';
import { FULL_MARK } from './fullMarks';
import type { Ink } from './ink';

const isOwn = (body: string) => !!body.trim() && body.trim() !== FULL_MARK;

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

/** 同じページに、はなまるを先に取る設問がある（配点の大きい方。同じなら前の設問）。bodyOf は、書きかけを含むいまの短評 */
export function losesFlower(q: Question, questions: Question[], fields: Field[], scores: QuestionScore[], bodyOf: (id: string) => string): boolean {
  const pageOf = (id: string) => fields.find((f) => f.role === 'number' && !f.deleted && f.question_id === id)?.page;
  const page = pageOf(q.id);
  const at = questions.indexOf(q);
  return page !== undefined && questions.some((x, i) => {
    const s = scores.find((v) => v.question_id === x.id);
    return i !== at && pageOf(x.id) === page && !!s && s.subtotal === s.max_points && isOwn(bodyOf(x.id))
      && (i < at ? x.max_points >= q.max_points : x.max_points > q.max_points);
  });
}

const partOf = (id: string) => id.split('-')[0];

/**
 * いま組めばその設問に刷られる言葉。付かなければ null。紙に出ている前の組版の言葉が、もう違う時に隠すために使う。
 * まだ採点していない設問は、組版では満点になるが、点が決まるまでは満点とみなさない（後で消える「Excellent!」を出さない）。
 */
export function wordNow(id: string, score: Score | null | undefined, unmarked: ReadonlySet<string>, blank: boolean, body: string): string | null {
  const scores = score?.questions ?? [];
  const own = scores.find((s) => s.question_id === id);
  if (!own) return null;
  const open = (s: QuestionScore) => unmarked.has(s.question_id) || s.items.some((i) => score!.ungraded_item_ids.includes(i.item_id));
  if (own.subtotal < own.max_points) return body.trim() ? stampWord(own, blank) : null;
  const part = scores.filter((s) => partOf(s.question_id) === partOf(id));
  return part.length >= 2 && part[0] === own && part.every((s) => s.subtotal === s.max_points && !open(s)) ? 'Excellent!' : null;
}

/** 組み終えた紙に、その言葉の印が刷られているか。置く場所がないと、組版の道具が印を外す */
export const isStamped = (ink: Ink, questionId: string, word: string): boolean =>
  ink.pages.some((p) => p.texts.some((t) => t.verdict === questionId && t.text === word));

export function stampHint(score: QuestionScore | undefined, blank: boolean, body: string): string | null {
  const word = score ? stampWord(score, blank) : null;
  if (!word) return null;
  const own = body.trim();
  if (word === 'はなまる') {
    return isOwn(body) ? 'はなまるが付きます（1ページに1つ、配点の大きい問題に）' : '自分の言葉でほめると、○がはなまるになります';
  }
  return own ? `「${word}」の印が付きます` : `一言書くと「${word}」の印が付きます`;
}
