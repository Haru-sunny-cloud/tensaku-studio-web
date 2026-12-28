/** 枠の外をなぞった所で「問◯の答案として指摘しますか？」と1回だけ聞く */
import { useEffect, useRef } from 'react';
import { useCurrent, useStudio } from '../../store/studioStore';
import { questionName } from '../../lib/labels';
import { useAhead, withAhead } from '../../lib/typeAhead';
import { Button, Select } from '../../ui';

const WIDTH = 300;

export function OutsidePrompt({ width, height }: { width: number; height: number }) {
  const { assignment } = useCurrent();
  const trace = useStudio((s) => s.outside);
  const setQuestion = useStudio((s) => s.setOutsideQuestion);
  const confirm = useStudio((s) => s.pointOutside);
  const dismiss = useStudio((s) => s.dismissOutside);
  const yes = useRef<HTMLButtonElement>(null);
  // 先に文を打っていたら、その欄から手を離させない
  useEffect(() => { if (!document.activeElement?.closest('[data-ahead]') || !useAhead.getState().now?.wrote) yes.current?.focus({ preventScroll: true }); }, [trace?.rect]);
  if (!trace || !assignment) return null;

  const [x0, y0, x1, y1] = trace.rect;
  const left = Math.max(4, Math.min(width - WIDTH - 4, ((x0 + x1) / 2) * width - WIDTH / 2));
  // 紙の下の端では、なぞった所の上に出す
  const above = y1 > 0.82;

  return (
    <>
      <div aria-hidden className="t3-outside pointer-events-none absolute"
        style={{ left: x0 * width - 2, top: y0 * height - 2, width: (x1 - x0) * width + 4, height: (y1 - y0) * height + 4 }} />
      {/* 選ぶ欄のメニューは body の下に出る。押したことが紙の余白まで伝わると、この問いかけが閉じてしまう */}
      <div role="group" aria-label="枠の外の指摘" className="t3-prompt t3-glass absolute z-10" onPointerDown={(e) => e.stopPropagation()}
        style={{ left, width: Math.min(WIDTH, width - 8), ...(above ? { bottom: height - y0 * height + 8 } : { top: y1 * height + 8 }) }}>
        <div className="flex flex-wrap items-center gap-2 font-medium">
          <Select aria-label="どの設問の答案か" className="max-w-32" value={trace.question_id} onChange={setQuestion}
            options={assignment.questions.map((q) => ({ value: q.id, label: questionName(q, q.id) }))} />
          の答案として指摘しますか？
        </div>
        <div className="mt-3 flex justify-end gap-2">
          <Button size="small" variant="ghost" onClick={dismiss}>やめる</Button>
          <Button ref={yes} size="small" onClick={() => withAhead(confirm, true)}>指摘する</Button>
        </div>
      </div>
    </>
  );
}
