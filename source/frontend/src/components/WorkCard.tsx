/** いま出すカード（枠・指摘・講評・点と設問）と、カードの場所がない時に解答解説の上に置く「合計」の行 */
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { useStudio } from '../store/studioStore';
import { FloatingCard } from '../ui';
import { FloatingScoreCard } from './FloatingScoreCard';
import { OverallCard } from './OverallCard';
import { FieldInspector } from './inspector/FieldInspector';
import { FindingForm } from './inspector/FindingForm';

/** 枠を直している間は枠、指摘を選んでいる間は指摘、講評欄を押したら講評、ほかは点と設問。rest が偽なら、ほかの時は何も出さない */
export function WorkCard({ rest = true }: { rest?: boolean }) {
  const adjusting = useStudio((s) => s.mode === 'adjust');
  const writing = useStudio((s) => !!s.pending || !!s.selectedIssueId);
  const notes = useStudio((s) => s.notesOpen);
  const snapping = useStudio((s) => s.isSnapping);
  /** 指摘のカードの高さ。続けて次をなぞった時、語が決まるまでの一瞬、点のカードに替えず同じ大きさで待つ */
  const box = useRef<HTMLDivElement>(null);
  const last = useRef<number | null>(null);
  useLayoutEffect(() => {
    if (writing) last.current = (box.current?.firstElementChild as HTMLElement | null)?.offsetHeight ?? null;
    else if (!snapping) last.current = null;
  });

  return (
    <div ref={box} style={{ display: 'contents', pointerEvents: 'auto' }}>
      {adjusting ? <FieldInspector />
        : writing ? <FindingForm />
        : snapping && last.current ? <FloatingCard aria-hidden style={{ height: last.current }} />
        : notes ? <OverallCard />
        : rest && <FloatingScoreCard />}
    </div>
  );
}

/** 解答解説の上の「合計」の1行。押すと設問の一覧が開く。指摘を開いても閉じても、そのまま（紙を動かさない） */
export function TotalStrip() {
  const [listOpen, setListOpen] = useState(false);
  // 紙の短評や「直す」から設問を開いた時は、一覧も開く
  const asked = useStudio((s) => s.cardQuestionId);
  useEffect(() => { if (asked) setListOpen(true); }, [asked]);
  return <div className="t3-total-strip"><FloatingScoreCard docked listOpen={listOpen} onToggleList={() => setListOpen((v) => !v)} /></div>;
}
