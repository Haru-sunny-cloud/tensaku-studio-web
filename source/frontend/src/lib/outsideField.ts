/** 枠の外（印刷された英文のカッコなど）をなぞったときに、どの設問の、どんな枠を作るか */
import type { Box, Field } from '../types/contract';

const overlap = (a0: number, a1: number, b0: number, b1: number) => Math.min(a1, b1) - Math.max(a0, b0);

/** いちばん近い解答欄の設問。印刷の英文は、その設問の欄の上にあることが多いので、下の欄を少し近く見る */
export function nearestQuestion(fields: Field[], page: number, rect: Box): string | null {
  const [x, y] = [(rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2];
  const distance = (f: Field) => {
    const dx = Math.max(f.box[0] - x, 0, x - f.box[2]);
    const below = f.box[1] - y;
    const above = y - f.box[3];
    const dy = below > 0 ? below : above > 0 ? above * 1.5 : 0;
    return Math.abs(f.page - page) * 10 + Math.hypot(dx, dy);
  };
  const own = fields.filter((f) => f.role === 'answer' && !f.deleted && f.question_id);
  return own.sort((a, b) => distance(a) - distance(b))[0]?.question_id ?? null;
}

/** なぞった行を、本文の幅いっぱいまで広げた枠。ほかの解答欄には重ねない */
export function boxAround(fields: Field[], page: number, rect: Box): Box {
  const own = fields.filter((f) => f.role === 'answer' && !f.deleted && f.page === page);
  const grow = Math.max(0.006, (0.022 - (rect[3] - rect[1])) / 2);
  let y0 = Math.max(0, rect[1] - grow);
  let y1 = Math.min(1, rect[3] + grow);
  const left = Math.min(rect[0] - 0.012, ...own.map((f) => f.box[0]));
  const right = Math.max(rect[2] + 0.012, ...own.map((f) => f.box[2]));
  const x0 = Math.max(0, left);
  const x1 = Math.min(1, right);
  const middle = (rect[1] + rect[3]) / 2;
  for (const f of own) {
    if (overlap(x0, x1, f.box[0], f.box[2]) <= 0 || overlap(y0, y1, f.box[1], f.box[3]) <= 0) continue;
    if ((f.box[1] + f.box[3]) / 2 > middle) y1 = Math.min(y1, Math.max(f.box[1], middle + 0.006));
    else y0 = Math.max(y0, Math.min(f.box[3], middle - 0.006));
  }
  return [x0, y0, x1, y1];
}
