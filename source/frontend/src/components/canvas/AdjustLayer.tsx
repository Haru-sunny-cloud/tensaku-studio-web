/** 枠調整モード: 枠の移動・伸縮・追加 */
import { useState, type PointerEvent as ReactPointerEvent, type RefObject } from 'react';
import { useStudio } from '../../store/studioStore';
import { clamp, rectFrom } from '../../lib/geometry';
import { fieldName } from '../../lib/labels';
import type { Answer, Assignment, Box, Field, Point } from '../../types/contract';
import { pointIn } from './PageView';

type Side = 'left' | 'top' | 'right' | 'bottom';

interface Drag { id: string; sides: Side[]; from: Point; origin: Box; box: Box }

const HANDLES: { sides: Side[]; at: (b: Box) => Point; cursor: string }[] = [
  { sides: ['left', 'top'], at: (b) => [b[0], b[1]], cursor: 'nwse-resize' },
  { sides: ['top'], at: (b) => [(b[0] + b[2]) / 2, b[1]], cursor: 'ns-resize' },
  { sides: ['right', 'top'], at: (b) => [b[2], b[1]], cursor: 'nesw-resize' },
  { sides: ['right'], at: (b) => [b[2], (b[1] + b[3]) / 2], cursor: 'ew-resize' },
  { sides: ['right', 'bottom'], at: (b) => [b[2], b[3]], cursor: 'nwse-resize' },
  { sides: ['bottom'], at: (b) => [(b[0] + b[2]) / 2, b[3]], cursor: 'ns-resize' },
  { sides: ['left', 'bottom'], at: (b) => [b[0], b[3]], cursor: 'nesw-resize' },
  { sides: ['left'], at: (b) => [b[0], (b[1] + b[3]) / 2], cursor: 'ew-resize' },
];

function reshape(origin: Box, sides: Side[], dx: number, dy: number): Box {
  if (!sides.length) {
    const x = clamp(origin[0] + dx, 0, 1 - (origin[2] - origin[0]));
    const y = clamp(origin[1] + dy, 0, 1 - (origin[3] - origin[1]));
    return [x, y, x + origin[2] - origin[0], y + origin[3] - origin[1]];
  }
  let [x0, y0, x1, y1] = origin;
  if (sides.includes('left')) x0 = clamp(x0 + dx, 0, x1 - 0.01);
  if (sides.includes('right')) x1 = clamp(x1 + dx, x0 + 0.01, 1);
  if (sides.includes('top')) y0 = clamp(y0 + dy, 0, y1 - 0.006);
  if (sides.includes('bottom')) y1 = clamp(y1 + dy, y0 + 0.006, 1);
  return [x0, y0, x1, y1];
}

export function AdjustLayer({ answer, assignment, fields, page, svg }: {
  answer: Answer; assignment: Assignment | null; fields: Field[]; page: number; svg: RefObject<SVGSVGElement | null>;
}) {
  const selected = useStudio((s) => s.selectedFieldId);
  const creating = useStudio((s) => s.creatingField);
  const selectField = useStudio((s) => s.selectField);
  const setCreating = useStudio((s) => s.setCreatingField);
  const editLayout = useStudio((s) => s.editLayout);
  const [drag, setDrag] = useState<Drag | null>(null);
  const [drawing, setDrawing] = useState<{ start: Point; end: Point } | null>(null);
  const W = answer.page_width_pt;
  const H = answer.page_height_pt;

  const at = (e: ReactPointerEvent): Point => pointIn(svg.current as SVGSVGElement, e.clientX, e.clientY);

  const startDrag = (e: ReactPointerEvent<SVGElement>, field: Field, sides: Side[]) => {
    e.stopPropagation();
    e.preventDefault();
    e.currentTarget.setPointerCapture(e.pointerId);
    selectField(field.id);
    setDrag({ id: field.id, sides, from: at(e), origin: field.box, box: field.box });
  };
  const moveDrag = (e: ReactPointerEvent) => {
    if (!drag) return;
    const p = at(e);
    setDrag({ ...drag, box: reshape(drag.origin, drag.sides, p[0] - drag.from[0], p[1] - drag.from[1]) });
  };
  const endDrag = () => {
    if (!drag) return;
    const d = drag;
    const moved = d.box.some((v, i) => Math.abs(v - d.origin[i]) > 0.0015);
    if (!moved) {
      setDrag(null);
      return;
    }
    void editLayout([{
      id: d.id,
      action: d.sides.length ? 'resize' : 'move',
      snap: true,
      box: d.box,
      ...(d.sides.length ? { handles: d.sides } : {}),
    }]).finally(() => setDrag(null));
  };

  return (
    <g>
      {creating && (
        <rect x={0} y={0} width={W} height={H} fill="transparent" style={{ cursor: 'crosshair' }}
          onPointerDown={(e) => {
            e.stopPropagation();
            e.currentTarget.setPointerCapture(e.pointerId);
            const p = at(e);
            setDrawing({ start: p, end: p });
          }}
          onPointerMove={(e) => drawing && setDrawing({ ...drawing, end: at(e) })}
          onPointerUp={() => {
            if (!drawing) return;
            const box = rectFrom(drawing.start, drawing.end);
            setDrawing(null);
            if (box[2] - box[0] < 0.015 || box[3] - box[1] < 0.008) return;
            void editLayout([{
              id: null,
              action: 'create',
              snap: true,
              role: creating.role,
              question_id: creating.question_id,
              page,
              box,
              ...(creating.role === 'answer' ? { content: '文' as const, script: 'en' as const } : {}),
            }]);
            setCreating(null);
          }} />
      )}
      {fields.map((f) => {
        const box = drag?.id === f.id ? drag.box : f.box;
        const isSelected = selected === f.id;
        return (
          <g key={f.id} className={creating ? 'pointer-events-none' : undefined}>
            <rect x={box[0] * W} y={box[1] * H} width={(box[2] - box[0]) * W} height={(box[3] - box[1]) * H}
              className={`paper-field-box ${f.confirmed ? '' : 'is-unconfirmed'} ${isSelected ? 'is-selected' : ''}`}
              onPointerDown={(e) => startDrag(e, f, [])} onPointerMove={moveDrag} onPointerUp={endDrag} />
            <text x={box[0] * W + 2} y={box[1] * H - 2} className="paper-field-label">
              {fieldName(f, assignment)}{f.confirmed ? '' : '（未確認）'}
            </text>
          </g>
        );
      })}
      {!creating && fields.filter((f) => f.id === selected).map((f) => {
        const box = drag?.id === f.id ? drag.box : f.box;
        return HANDLES.map((h) => {
          const [x, y] = h.at(box);
          return (
            <rect key={`${f.id}-${h.sides.join()}`} x={x * W - 3.5} y={y * H - 3.5} width={7} height={7} rx={1.5}
              className="paper-field-handle" style={{ cursor: h.cursor }}
              onPointerDown={(e) => startDrag(e, f, h.sides)} onPointerMove={moveDrag} onPointerUp={endDrag} />
          );
        });
      })}
      {drawing && (() => {
        const [x0, y0, x1, y1] = rectFrom(drawing.start, drawing.end);
        return <rect x={x0 * W} y={y0 * H} width={(x1 - x0) * W} height={(y1 - y0) * H} className="drag-rect" />;
      })()}
    </g>
  );
}
