/**
 * 指摘を開いている間は、記号（（ア）（イ）…）を動かさない。
 * 記号は答案の上から順なので、範囲を変えるたびに隣の指摘と入れ替わり、どちらを直しているのか分からなくなる。
 * 閉じたら、紙と同じ記号に戻る。指摘が増えた・減った時は、開いていてもその場で付け直す。
 */
import { useMemo } from 'react';
import { create } from 'zustand';
import { useCurrent, useStudio, type Studio } from '../store/studioStore';
import type { Score } from '../types/contract';

export interface Held { key: string; id: string; marks: Score['marks'] }

const sameIssues = (a: Score['marks'], b: Score['marks']) => {
  const ids = Object.keys(a);
  return ids.length === Object.keys(b).length && ids.every((id) => id in b);
};

/** 開いている指摘と、いまの記号から、据え置く記号を決める */
export function nextHeld(held: Held | null, key: string, id: string | null, marks: Score['marks'] | undefined): Held | null {
  if (!id || !marks) return null;
  return held && held.key === key && held.id === id && sameIssues(held.marks, marks) ? held : { key, id, marks };
}

export const withHeld = <T extends Score | null>(score: T, held: Held | null): T =>
  (score && held && held.marks !== score.marks ? { ...score, marks: held.marks } : score);

const useHeld = create<{ held: Held | null }>(() => ({ held: null }));
const watch = (s: Studio) => {
  const key = s.project && s.answerId ? `${s.project.id}/${s.answerId}` : '';
  const { held } = useHeld.getState();
  const next = nextHeld(held, key, s.selectedIssueId, s.envelopes[key]?.score?.marks);
  if (next !== held) useHeld.setState({ held: next });
};
useStudio.subscribe(watch);

/** useCurrent と同じ。ただし、記号は据え置いた物 */
export function useShown() {
  const now = useCurrent();
  const { env, key } = now;
  const open = useStudio((s) => s.selectedIssueId);
  const held = useHeld((s) => s.held);
  return useMemo(() => {
    const score = withHeld(now.score, nextHeld(held, key, open, now.score?.marks));
    return { ...now, score, env: env && score && score !== env.score ? { ...env, score } : env };
  }, [now.project, now.answerId, now.assignment, env, key, open, held]); // eslint-disable-line react-hooks/exhaustive-deps
}
