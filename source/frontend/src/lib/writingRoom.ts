/** 設問の解答欄と、その下の赤い文が入る所。設問を開いた時と、倍率を変えた時に、ここまで見せる */
import type { Field, Point } from '../types/contract';

/** 次の欄がずっと下でも、見せるのはここまで（紙の高さに対する割合。説明の数行分） */
const MOST = 0.12;
const GAP = 0.004;

export function writingRoom(fields: Field[], questionId: string | null): { page: number; x: number; y: number; y1: number } | null {
  const live = fields.filter((f) => !f.deleted);
  const own = live.filter((f) => f.role === 'answer' && f.question_id === questionId).sort((a, b) => a.page - b.page || a.box[1] - b.box[1]);
  if (!own.length) return null;
  const { page, box } = own[0];
  const here = live.filter((f) => f.page === page);
  const end = Math.max(...own.filter((f) => f.page === page).map((f) => f.box[3]));
  const below = here.filter((f) => f.question_id !== questionId && f.box[1] >= end - GAP).map((f) => f.box[1]);
  return { page, x: box[0], y: box[1], y1: Math.max(end, Math.min(1, end + MOST, ...below)) };
}

/** 紙のこの点は、どの設問の所か。設問の枠（解答欄・得点欄・番号）の上か、解答欄から次の設問までの空き */
export function questionAt(fields: Field[], page: number, [x, y]: Point): string | null {
  const here = fields.filter((f) => !f.deleted && f.page === page && f.question_id);
  const on = here.find((f) => x >= f.box[0] && x <= f.box[2] && y >= f.box[1] && y <= f.box[3]);
  if (on) return on.question_id;
  for (const id of new Set(here.map((f) => f.question_id!))) {
    const room = writingRoom(here, id);
    if (!room || y < room.y || y > room.y1) continue;
    const own = here.filter((f) => f.question_id === id);
    if (x >= Math.min(...own.map((f) => f.box[0])) && x <= Math.max(...own.map((f) => f.box[2]))) return id;
  }
  return null;
}
