/** 書く手が止まるたびに裏で組み、答案の紙の赤入れを新しくする。押すボタンはない */
import { useEffect } from 'react';
import { useLate } from './late';
import { buildRequester, useCurrent, useStudio, type Studio } from '../store/studioStore';

/** 最後の保存から、組み始めるまで */
const WAIT = 500;

/** いま紙の赤入れを組み直していて、もう見せてよい長さになっているか */
export function useBuilding(): boolean {
  const { key } = useCurrent();
  const status = useStudio((s) => s.builds[key]?.current?.status);
  return useLate(status === 'queued' || status === 'running');
}

/** 出ている紙（赤入れか、続きのページ）が、いまの内容より古いか。組み終わっても、絵が替わるまでは古い */
export const isPaperOld = ({ builds, inks, builtRevisions, pagesLoading }: Pick<Studio, 'builds' | 'inks' | 'builtRevisions' | 'pagesLoading'>,
  key: string, revision: number | undefined): boolean => {
  const build = builds[key];
  if (!build?.last_success || build.current?.status === 'failed') return false;
  const asked = builtRevisions[key];
  return !build.up_to_date || inks[key]?.id !== build.last_success.id || pagesLoading > 0
    || (asked !== undefined && revision !== undefined && asked !== revision);
};

export function usePaperOld(): boolean {
  const { answer, key } = useCurrent();
  return useStudio((s) => isPaperOld(s, key, answer?.revision));
}

export function useLiveBuild() {
  const { answer, key } = useCurrent();
  const state = useStudio((s) => s.builds[key]);
  const inflight = useStudio((s) => s.inflight > 0);
  const reconnects = useStudio((s) => s.reconnects);
  const { requestBuild, refreshBuild, loadInk } = useStudio.getState();
  const revision = answer?.revision;
  const ready = !!answer && answer.layout_status !== 'detecting' && answer.fields.some((f) => f.role === 'answer' && !f.deleted);

  useEffect(() => { if (key) void refreshBuild(); }, [key, refreshBuild]);
  useEffect(() => {
    if (!key || !ready || inflight) return;
    buildRequester.schedule(key, () => void requestBuild(), WAIT);
    return () => buildRequester.cancel(key);
  }, [key, ready, revision, inflight, reconnects, requestBuild]);

  // できたことは通知でも届く。通知が切れている時のための見直し
  const running = state?.current?.status === 'queued' || state?.current?.status === 'running';
  useEffect(() => {
    if (!running) return;
    const t = window.setInterval(() => void refreshBuild(), 1500);
    return () => window.clearInterval(t);
  }, [running, refreshBuild]);

  const done = state?.last_success?.id;
  const inked = useStudio((s) => s.inks[key]?.id);
  useEffect(() => {
    if (!done || inked === done) return;
    void loadInk();
    const t = window.setInterval(() => void loadInk(), 3000);     // 受け取れなかった時は、また取る
    return () => window.clearInterval(t);
  }, [key, done, inked, loadInk]);
}
