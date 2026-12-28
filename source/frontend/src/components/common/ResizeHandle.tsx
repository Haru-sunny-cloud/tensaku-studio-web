/** パネルの境目。見えるのは1pxの線、つかめるのは8px。引いて大きさを変え、2回押すと初めの大きさに戻る */
import { useRef, useState, type KeyboardEvent, type PointerEvent } from 'react';
import { between } from '../../lib/panels';
import { cx } from '../../ui';

export function ResizeHandle({ axis, value, direction, min, max, reset, onChange, label }: {
  axis: 'x' | 'y';
  /** いま画面に出ている大きさ */
  value: number;
  /** 右・下へ引いたとき、大きくなるなら 1、小さくなるなら -1 */
  direction: 1 | -1;
  min: number; max: number; reset: number;
  onChange: (v: number) => void; label: string;
}) {
  const start = useRef<{ at: number; value: number } | null>(null);
  const [dragging, setDragging] = useState(false);
  const x = axis === 'x';
  const at = (e: PointerEvent) => (x ? e.clientX : e.clientY);

  const down = (e: PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    e.preventDefault();
    e.currentTarget.setPointerCapture(e.pointerId);
    start.current = { at: at(e), value };
    setDragging(true);
  };
  const move = (e: PointerEvent<HTMLDivElement>) => {
    if (!start.current) return;
    const next = between(Math.round(start.current.value + (at(e) - start.current.at) * direction), min, max);
    if (next !== value) onChange(next);
  };
  const end = () => {
    start.current = null;
    setDragging(false);
  };
  const key = (e: KeyboardEvent) => {
    const [less, more] = x ? ['ArrowLeft', 'ArrowRight'] : ['ArrowUp', 'ArrowDown'];
    const step = e.key === less ? -16 : e.key === more ? 16 : 0;
    if (!step) return;
    e.preventDefault();
    // 枠の微調整など、画面全体の矢印キーには渡さない
    e.stopPropagation();
    onChange(between(value + step * direction, min, max));
  };

  return (
    <div className={cx('relative z-20 shrink-0 bg-(--t3-line)', x ? 'w-px' : 'h-px')}>
      <div role="separator" tabIndex={0} aria-label={label} aria-orientation={x ? 'vertical' : 'horizontal'}
        aria-valuenow={value} aria-valuemin={min} aria-valuemax={max}
        title={`${label}（引いて変える・2回押すと元の大きさ）`}
        className={cx('t3-resize', x ? 'is-x' : 'is-y', dragging && 'is-dragging')}
        onPointerDown={down} onPointerMove={move} onPointerUp={end} onPointerCancel={end} onLostPointerCapture={end}
        onDoubleClick={() => onChange(reset)} onKeyDown={key} />
    </div>
  );
}
