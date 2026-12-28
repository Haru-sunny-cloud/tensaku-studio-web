/** 解答欄を読む順（ページ → 上から → 左から）に並べる。真ん中の高さがほぼ同じ欄は1段とみなす。サーバーの `fields_from_top` と同じ決まり */
import type { Field } from '../types/contract';

const middle = (f: Field) => (f.box[1] + f.box[3]) / 2;
const height = (f: Field) => f.box[3] - f.box[1];

export function fieldsFromTop(fields: Field[]): Field[] {
  const steps: Field[][] = [];
  for (const f of [...fields].sort((a, b) => a.page - b.page || middle(a) - middle(b) || a.box[0] - b.box[0])) {
    const first = steps[steps.length - 1]?.[0];
    if (first?.page === f.page && middle(f) - middle(first) < Math.min(height(f), height(first)) / 2) steps[steps.length - 1].push(f);
    else steps.push([f]);
  }
  return steps.flatMap((step) => step.sort((a, b) => a.box[0] - b.box[0]));
}
