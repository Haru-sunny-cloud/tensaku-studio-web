import { useEffect } from 'react';
import { writingCount } from '../api/client';
import { isBusy } from './inOrder';
import { useStudio } from '../store/studioStore';

/** 書きかけの窓（課題を作る・設問と配点を直す）。閉じると、打った物が消える */
const forms = new Set<object>();

/** on の間は、画面を閉じる・読み込み直す前に尋ねる */
export function useAskOnLeave(on: boolean) {
  useEffect(() => {
    if (!on) return;
    const me = {};
    forms.add(me);
    return () => { forms.delete(me); };
  }, [on]);
}

/** いま画面を閉じると、消える物があるか */
export function losesOnLeave(): boolean {
  const s = useStudio.getState();
  return s.inflight > 0 || s.saveState === 'error' || s.storage === 'full' || s.storage === 'failed' || !!s.busy || writingCount() > 0 || isBusy() || forms.size > 0
    || [s.unsavedDrafts, s.issueDrafts, s.commentDrafts, s.overallDrafts, s.answerDrafts, s.transcriptDrafts].some((d) => Object.keys(d).length > 0);
}

/** 閉じる前に、消える物があれば尋ねる。ほかのタブへ移っただけでも、打ったばかりの文は先に送る（そのまま閉じられることがある） */
export function watchLeaving(): () => void {
  const before = (e: BeforeUnloadEvent) => {
    if (!losesOnLeave()) return;
    e.preventDefault();
    void useStudio.getState().flushDrafts();       // 尋ねている間に保存する
  };
  const hidden = () => { if (document.visibilityState === 'hidden') void useStudio.getState().flushDrafts(); };
  window.addEventListener('beforeunload', before);
  document.addEventListener('visibilitychange', hidden);
  return () => {
    window.removeEventListener('beforeunload', before);
    document.removeEventListener('visibilitychange', hidden);
  };
}
