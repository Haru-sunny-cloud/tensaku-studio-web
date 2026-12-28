/** ○×・加点の設問を、紙の得点欄の所で付けるための計算（状態は持たない） */
import type { Answer, Box, Field, ItemResult, Question, RubricItem, Score } from '../types/contract';

/* ---- まだの設問 ---- */

/** まだ付けていない項目がある設問の数 */
export function ungradedQuestions(score: Score | null | undefined, questions: Question[]): number {
  const open = new Set(score?.ungraded_item_ids);
  return questions.filter((q) => q.items.some((i) => open.has(i.id))).length;
}

/** 合計の後ろに添える一言。全部付けてあれば空 */
export function ungradedNote(score: Score | null | undefined, questions: Question[]): string {
  const n = ungradedQuestions(score, questions);
  return n ? `まだ ${n}問` : '';
}

/** 設問の点。まだ付けていない項目があれば、0点ではなく「まだ」 */
export function questionPoints(score: Score | null | undefined, q: Question): string {
  if (score && q.items.some((i) => score.ungraded_item_ids.includes(i.id))) return 'まだ';
  return `${score?.questions.find((x) => x.question_id === q.id)?.subtotal ?? '–'} / ${q.max_points}`;
}

/* ---- 項目の、いまの点 ---- */

export interface JudgementDraft { result: ItemResult | null; points: number | null }

export interface ItemState {
  /** 取った点。まだなら null */
  earned: number | null;
  /** 点を決めている物。finding は、指摘のほうで直す。blank は、点を付けるとサーバーが空欄の印を外す */
  by: 'judgement' | 'finding' | 'blank' | null;
  issueId?: string;
}

export const isBlank = (q: Question, answer: Answer) => {
  const own = answer.fields.filter((f) => f.role === 'answer' && !f.deleted && f.question_id === q.id);
  return own.length > 0 && own.every((f) => f.content === '空欄');
};

/**
 * その項目を、指摘で失った点。項目が1つだけの加点の設問では、指摘ごとの失点を足す（配点を超えたら、いちばん大きい1つだけ）。
 * サーバーの `_split()` と同じ決まり。
 */
export function findingLoss(q: Question, item: RubricItem, answer: Answer): number {
  const lost = answer.issues.filter((i) => i.item_id === item.id).map((i) => i.deduction);
  const sum = lost.reduce((a, b) => a + b, 0);
  return q.method === '加点' && q.items.length === 1 && sum <= item.points ? sum : Math.min(item.points, Math.max(0, ...lost));
}

/** サーバーと同じ順（指摘 → 白紙 → 判定）で決める。draft は、返事を待っている判定 */
export function itemState(q: Question, item: RubricItem, answer: Answer, draft?: JudgementDraft): ItemState {
  const issue = answer.issues.filter((i) => i.item_id === item.id).sort((a, b) => b.deduction - a.deduction)[0];
  if (issue) return { earned: item.points - findingLoss(q, item, answer), by: 'finding', issueId: issue.id };
  // 設問を丸ごと白紙にした指摘は、ほかの項目の点も決めている
  const own = answer.issues.filter((i) => i.question_id === q.id);
  if (own.length === 1 && own[0].category === '白紙' && own[0].deduction >= q.max_points) return { earned: 0, by: 'finding', issueId: own[0].id };
  if (!draft && isBlank(q, answer)) return { earned: 0, by: 'blank' };
  const j = draft ?? answer.judgements.find((x) => x.item_id === item.id);
  if (!j?.result) return { earned: null, by: null };
  const earned = j.result === '得た' ? item.points : j.result === '裁量' ? Math.min(j.points ?? 0, item.points) : 0;
  return { earned, by: 'judgement' };
}

/** 取った点を、サーバーの判定に直す */
export function toJudgement(item: RubricItem, earned: number | null): JudgementDraft {
  if (earned === null) return { result: null, points: null };
  if (earned >= item.points) return { result: '得た', points: null };
  return earned <= 0 ? { result: '得ていない', points: null } : { result: '裁量', points: earned };
}

/** × や途中の点を付けた項目で失った点。まだ・満点なら null */
export function judgedLoss(item: RubricItem | undefined, j: JudgementDraft | undefined): number | null {
  if (!item || !j?.result || j.result === '得た') return null;
  const lost = j.result === '裁量' ? item.points - (j.points ?? 0) : item.points;
  return lost > 0 ? lost : null;
}

/** キーで付けた後に移る設問。後ろから探し、なければ頭へ戻る。どれも付いていれば null（動かない） */
export function nextOpen(questions: Question[], from: string, isOpen: (q: Question) => boolean): Question | null {
  const at = questions.findIndex((q) => q.id === from);
  const rest = [...questions.slice(at + 1), ...questions.slice(0, Math.max(0, at))];
  return rest.find((q) => q.method !== '減点' && isOpen(q)) ?? null;
}

/* ---- 置き場所 ---- */

/** marks: ○ と ×。points: 0〜満点を並べる。short: 0・途中・満点。list: 項目が2つ以上で、押すと一覧が開く */
export type ControlKind = 'marks' | 'points' | 'short' | 'list';
interface Size { width: number; height: number }

const CELL = 24;
/** 枠の線と、上の「まだ」の行 */
const HEAD = 16;
export const CONTROL_SIZE: Record<ControlKind, Size> = {
  marks: { width: 80, height: CELL + 2 },
  points: { width: CELL * 3 + 2, height: HEAD + CELL * 2 + 2 },
  short: { width: 90, height: CELL + 2 },
  list: { width: 64, height: CELL + 2 },
};
/** ボタンで全部並べる点 */
const FEW = 5;
/** 紙がこれより狭い時は、紙と一緒に小さくする */
const FULL_SIZE_FROM = 440;

export interface Placed { question: Question; page: number; kind: ControlKind; left: number; top: number; scale: number }

const byPlace = (a: Field, b: Field) => a.page - b.page || a.box[1] - b.box[1] || a.box[0] - b.box[0];
const hits = (a: Box, b: Box) => Math.min(a[2], b[2]) - Math.max(a[0], b[0]) > 1 && Math.min(a[3], b[3]) - Math.max(a[1], b[1]) > 1;

/** 得点欄の真ん中。得点欄がなければ、1つ目の解答欄の右の端（右が空いていれば、そのすぐ外）。width・height は紙の大きさ（px） */
export function placeControls(questions: Question[], fields: Field[], width: number, height: number): Placed[] {
  const live = fields.filter((f) => !f.deleted).sort(byPlace);
  const px = (f: Field): Box => [f.box[0] * width, f.box[1] * height, f.box[2] * width, f.box[3] * height];
  const scale = Math.min(1, width / FULL_SIZE_FROM);
  const spots = questions.flatMap((question) => {
    if (question.method === '減点' || !question.items.length) return [];
    const own = live.filter((f) => f.question_id === question.id);
    const field = own.find((f) => f.role === 'score') ?? own.find((f) => f.role === 'answer');
    return field ? [{ question, field, box: px(field) }] : [];
  });
  const middle = (b: Box) => (b[1] + b[3]) / 2;
  const put: { page: number; box: Box }[] = [];

  return spots.map(({ question, field, box }) => {
    const tight = spots.some((s) => s.field !== field && s.field.page === field.page
      && Math.abs(s.box[0] - box[0]) < CONTROL_SIZE.points.width && Math.abs(middle(s.box) - middle(box)) < CONTROL_SIZE.points.height * scale);
    const kind: ControlKind = question.items.length > 1 ? 'list' : question.method === '一致' ? 'marks'
      : question.items[0].points <= FEW && !tight ? 'points' : 'short';
    const w = CONTROL_SIZE[kind].width * scale;
    const h = CONTROL_SIZE[kind].height * scale;
    const top = Math.max(2, Math.min(height - h - 2, middle(box) - h / 2));
    const at = (left: number): Box => {
      const x = Math.max(2, Math.min(width - w - 2, left));
      return [x, top, x + w, top + h];
    };
    const here = live.filter((f) => f.page === field.page);
    const free = (b: Box, of: Field[]) => !of.some((f) => hits(b, px(f))) && !put.some((p) => p.page === field.page && hits(b, p.box));
    const answers = here.filter((f) => f.role === 'answer');
    let best: Box;
    if (field.role === 'score') {
      const center = at((box[0] + box[2] - w) / 2);
      // 生徒の字に掛かるなら、得点欄の左の端から右へ出す
      const aside = at(box[0]);
      best = !free(center, answers) && free(aside, answers) ? aside : center;
    } else {
      const outside = at(box[2] + 4);
      best = free(outside, here) ? outside : at(box[2] - w - 2);
    }
    put.push({ page: field.page, box: best });
    return { question, page: field.page, kind, left: best[0], top: best[1], scale };
  });
}
