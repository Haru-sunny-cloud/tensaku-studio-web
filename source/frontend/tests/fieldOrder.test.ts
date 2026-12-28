import { expect, it } from 'vitest';
import { fieldsFromTop } from '../src/lib/fieldOrder';
import type { Field } from '../src/types/contract';

const field = (id: string, box: number[], page = 0) => ({ id, page, box }) as unknown as Field;

it('横に並ぶ欄は、上端がわずかに違っても左から並べる', () => {
  const fields = [field('次のページ', [0.1, 0.1, 0.5, 0.2], 1), field('右', [0.4, 0.6356, 0.7, 0.66]), field('左', [0.2, 0.6364, 0.3, 0.66]), field('下', [0.1, 0.7, 0.7, 0.73])];
  expect(fieldsFromTop(fields).map((f) => f.id)).toEqual(['左', '右', '下', '次のページ']);
});
