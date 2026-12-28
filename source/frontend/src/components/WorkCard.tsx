/** いま出すカード（枠・指摘・講評・点と設問）と、カードの場所がない時に解答解説の上に置く「合計」の行 */
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { openAssignment, useStudio } from '../store/studioStore';
import { composeAhead, pointAhead, useAhead, writeAhead } from '../lib/typeAhead';
import { AutoTextarea, FloatingCard } from '../ui';
import { FloatingScoreCard } from './FloatingScoreCard';
import { OverallCard } from './OverallCard';
import { FieldInspector } from './inspector/FieldInspector';
import { FindingForm } from './inspector/FindingForm';

/** なぞってから指摘の欄が出るまでに打った物。できた指摘へ、このまま入る */
function AheadCard({ height }: { height: number | null }) {
  const now = useAhead((s) => s.now);
  const point = pointAhead(now);
  // どの設問かはまだ分からない。○×・加点もある課題では、引く点か取れた点か決まらないので、数だけを出す
  const plain = useStudio((s) => !!openAssignment(s)?.questions.some((q) => q.method !== '減点'));
  return (
    <FloatingCard aria-label="指摘" data-ahead style={{ minHeight: height ?? undefined }}>
      <div style={{ padding: 12 }}>
        <div className="t3-num" style={{ height: 24, fontWeight: 500 }}>{point && (plain ? point : point === '0' ? '減点なし' : `−${point}`)}</div>
        <AutoTextarea aria-label="指摘の文" style={{ minHeight: 116 }} value={now?.text ?? ''} onChange={(e) => writeAhead(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && !now?.text && !e.nativeEvent.isComposing && e.keyCode !== 229) e.preventDefault(); }}
          onCompositionStart={() => composeAhead(true)} onCompositionEnd={() => composeAhead(false)} />
      </div>
    </FloatingCard>
  );
}

/** 枠を直している間は枠、指摘を選んでいる間は指摘、講評欄を押したら講評、ほかは点と設問。rest が偽なら、ほかの時は何も出さない */
export function WorkCard({ rest = true }: { rest?: boolean }) {
  const adjusting = useStudio((s) => s.mode === 'adjust');
  const writing = useStudio((s) => !!s.pending || !!s.selectedIssueId);
  const notes = useStudio((s) => s.notesOpen);
  const snapping = useStudio((s) => s.isSnapping);
  const ahead = useAhead((s) => !!s.now && (s.now.text !== null || pointAhead(s.now) !== null));
  /** 指摘のカードの高さ。続けて次をなぞった時、語が決まるまでの一瞬、点のカードに替えず同じ大きさで待つ */
  const box = useRef<HTMLDivElement>(null);
  const last = useRef<number | null>(null);
  useLayoutEffect(() => {
    if (writing && !ahead) last.current = (box.current?.firstElementChild as HTMLElement | null)?.offsetHeight ?? null;
    else if (!snapping && !ahead) last.current = null;
  });

  return (
    <div ref={box} style={{ display: 'contents', pointerEvents: 'auto' }}>
      {adjusting ? <FieldInspector />
        : ahead ? <AheadCard height={last.current} />
        : writing ? <FindingForm />
        : snapping && last.current ? <FloatingCard aria-hidden style={{ height: last.current }} />
        : notes ? <OverallCard />
        : rest && <FloatingScoreCard />}
    </div>
  );
}

/** 解答解説の上の「合計」の1行。押すと設問の一覧が開く。指摘を開いても閉じても、そのまま（紙を動かさない） */
export function TotalStrip() {
  const asked = useStudio((s) => s.cardQuestionId);
  const [listOpen, setListOpen] = useState(!!asked);
  // 紙の短評や「直す」から設問を開いた時は、一覧も開く。指摘を閉じただけなら、解答解説を押し下げない
  const asks = useStudio((s) => s.questionAsks);
  const seen = useRef(asks);
  useEffect(() => {
    if (seen.current !== asks) setListOpen(true);
    seen.current = asks;
  }, [asks]);
  // 指摘を書いて点が変わると、印の案内などの行が出たり消えたりする。書いている間は縮めず、下の解答解説を動かさない
  const writing = useStudio((s) => !!s.pending || !!s.selectedIssueId);
  const box = useRef<HTMLDivElement>(null);
  const kept = useRef({ of: '', height: 0 });
  const of = `${listOpen}/${asked}`;
  const height = writing && kept.current.of === of ? kept.current.height : undefined;
  useLayoutEffect(() => {
    if (height === undefined) kept.current = { of, height: box.current?.offsetHeight ?? 0 };
  });
  return <div ref={box} className="t3-total-strip" style={{ minHeight: height }}><FloatingScoreCard docked listOpen={listOpen} onToggleList={() => setListOpen((v) => !v)} /></div>;
}
