/** 別紙の題。設問の名前がそのまま入っている物は、人が書いた題とみなさない */
import { expect, it } from 'vitest';
import { isOwnTitle } from '../src/lib/labels';
import type { Question } from '../src/types/contract';

it('設問の名前は題とみなさず、書いた題だけを題とする', () => {
  const q = { id: '1-(1)', title: '問1-(1)' } as Question;
  expect(['', ' ', '1-(1)', '問1-(1)'].map((t) => isOwnTitle(t, q))).toEqual([false, false, false, false]);
  expect(isOwnTitle('not … any longer', q)).toBe(true);
});
