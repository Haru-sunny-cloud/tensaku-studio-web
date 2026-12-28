/** 書く手が止まるたびに裏で組み、答案の紙の赤入れを新しくする。押すボタンはない */
import { useEffect } from 'react';
import { buildRequester, useCurrent, useStudio } from '../store/studioStore';

/** 最後の保存から、組み始めるまで */
const WAIT = 500;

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
  useEffect(() => { if (done) void loadInk(); }, [key, done, loadInk]);
}
