/** 続きのページの「あなたの答案」。押すと文を打つ欄へ、打った文をなぞると指摘の下線をそこへ動かす */
import { useEffect, useRef, useState, type PointerEvent } from 'react';
import { useCurrent, useStudio } from '../../store/studioStore';
import { focusField } from '../../lib/focusCheck';
import { letterAt, traced, tracedIssue, type Letter, type Traced } from '../../lib/nextAnswer';
import type { NextPageAnswer } from '../../types/contract';
import { cx } from '../../ui';
import { pointIn } from './PageView';

/** これより動いたら、押したのでなく、なぞったとみる（画面の画素） */
const DRAG = 4;

export function NextAnswer({ place, buildId, name }: { place: NextPageAnswer; buildId: string; name: string }) {
  const { answer, key } = useCurrent();
  const upToDate = useStudio((s) => !!s.builds[key]?.up_to_date);
  const retargeting = useStudio((s) => !!s.retargetId);
  const [shown, setShown] = useState<{ traced: Traced; saved: boolean } | null>(null);
  const drag = useRef<{ x: number; y: number; from: Letter | null; moved: boolean } | null>(null);
  const skipClick = useRef(false);
  const runs = place.runs ?? [];
  // 直した線が紙に刷られたら、選んだ所の色を消す
  useEffect(() => { if (shown?.saved && upToDate) setShown(null); }, [shown?.saved, upToDate, buildId]);
  if (!place.answer || !answer) return null;
  const [x0, y0, x1, y1] = place.answer;
  const textOf = (fieldId: string, line: number) => answer.fields.find((f) => f.id === fieldId)?.rows[line]?.text ?? '';

  const paper = (e: PointerEvent) => pointIn(e.currentTarget.closest('.paper')!, e.clientX, e.clientY);
  const follow = (e: PointerEvent): Traced | null => {
    const d = drag.current;
    const to = d?.moved && d.from ? letterAt(runs, paper(e)) : null;
    return to ? traced(runs, textOf, d!.from!, to) : null;
  };
  const drop = async (e: PointerEvent) => {
    const d = drag.current;
    const t = follow(e);
    drag.current = null;
    if (!d?.moved) return;
    skipClick.current = true;
    const s = useStudio.getState();
    if (!t) {
      setShown(null);
      s.toast({ tone: 'info', message: '手書きのまま載っている答案は、元のページでなぞってください。' });
      return;
    }
    const issue = tracedIssue(answer, place.question_id, t, s.selectedIssueId, s.retargetId);
    if (!issue) {
      setShown(null);
      s.toast({ tone: 'info', message: 'どの下線を動かすか分かりません。', detail: '先に、このページの説明を押して、指摘を開いてください。' });
      return;
    }
    setShown({ traced: t, saved: false });
    setShown(await s.underlineText(issue.id, t.fieldId, t.spans) ? { traced: t, saved: true } : null);
  };

  return (
    <>
      <button type="button" aria-label="答案の文を打つ" title={runs.length ? '押すと文を打てます。なぞると下線を動かせます' : '答案の文を打つ'}
        className={cx('t3-mark-box', runs.length > 0 && 'is-text', retargeting && 'is-aiming')}
        style={{ left: `${x0 * 100}%`, top: `${y0 * 100}%`, width: `${(x1 - x0) * 100}%`, height: `${(y1 - y0) * 100}%` }}
        onPointerDown={(e) => {
          if (e.button !== 0) return;
          skipClick.current = false;
          drag.current = { x: e.clientX, y: e.clientY, from: letterAt(runs, paper(e)), moved: false };
          e.currentTarget.setPointerCapture(e.pointerId);
        }}
        onPointerMove={(e) => {
          const d = drag.current;
          if (!d) return;
          d.moved ||= Math.hypot(e.clientX - d.x, e.clientY - d.y) > DRAG;
          const t = follow(e);
          if (t) setShown({ traced: t, saved: false });
        }}
        onPointerUp={(e) => void drop(e)}
        onPointerCancel={() => { drag.current = null; setShown(null); }}
        onClick={() => {
          if (skipClick.current) { skipClick.current = false; return; }
          useStudio.getState().openQuestion(place.question_id);
          focusField(name);
        }} />
      {shown?.traced.bands.map((b, i) => (
        <span key={i} aria-hidden className="t3-traced" style={{ left: `${b.x0 * 100}%`, top: `${b.y0 * 100}%`, width: `${(b.x1 - b.x0) * 100}%`, height: `${(b.y1 - b.y0) * 100}%` }} />
      ))}
    </>
  );
}
