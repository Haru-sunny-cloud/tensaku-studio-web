/**
 * 紙の上の添削物のうち、いま動かしている物。下線と、記号・点を、保存も組版も待たずに出す。
 * 説明・小計・講評と、組み終わった指摘は InkLayer が返却PDFと同じ形で出す。
 * 赤（--paper-red）はここ（返却物に刷られる物）だけで使う。
 * 座標系は PDF のポイント（viewBox = ページの大きさ）。
 */
import type { Answer, Field, Target } from '../../types/contract';
import { spanTopY, underlineY } from '../../lib/geometry';

export interface PaperMark {
  id: string;
  field: Field;
  target: Target;
  mark: string;
  points: string;
  selected: boolean;
  pending: boolean;
  needsCheck: boolean;
  /** 返却PDFと同じ赤入れ（InkLayer）が出ている。ここでは、押す所と、選んだ時の色だけを出す */
  inked?: boolean;
  /** まだ保存していない指摘の印 */
  draft?: '書きかけ' | '未保存';
}

function geometry(m: PaperMark, W: number, H: number) {
  const { field, target } = m;
  const box = field.box;
  if (target.type === 'field' || target.spans.length === 0) {
    const [x0, y0, x1, y1] = [box[0] * W, box[1] * H, box[2] * W, box[3] * H];
    const c = Math.min(12, (x1 - x0) / 4, (y1 - y0) / 2);
    return {
      paths: [`M ${x0 + 2} ${y0 + 2 + c} V ${y0 + 2} H ${x0 + 2 + c}`, `M ${x1 - 2} ${y1 - 2 - c} V ${y1 - 2} H ${x1 - 2 - c}`],
      bands: [{ x: x0, y: y0, w: x1 - x0, h: y1 - y0 }],
      end: { x: x1 - 4, y: y1 - 4 },
    };
  }
  const spans = [...target.spans].sort((a, b) => a.line - b.line);
  const paths: string[] = [];
  const bands: { x: number; y: number; w: number; h: number }[] = [];
  spans.forEach((s, i) => {
    const ax = s.x0 * W;
    const bx = s.x1 * W;
    const ay = underlineY(field, s, s.x0) * H;
    const by = underlineY(field, s, s.x1) * H;
    const top = spanTopY(field, s, s.x0) * H;
    bands.push({ x: ax - 1, y: top, w: bx - ax + 2, h: Math.max(8, ay - top + 2) });
    if (target.mark === 'bracket') {
      if (i === 0) paths.push(`M ${ax - 1} ${top + 9} V ${top + 2} H ${ax + 6}`);
      if (i === spans.length - 1) paths.push(`M ${bx + 1} ${by - 7} V ${by} H ${bx - 6}`);
      return;
    }
    let d = `M ${ax} ${ay} L ${bx} ${by}`;
    if (i === 0) d = `M ${ax} ${ay - 4} L ${d.slice(2)}`;
    if (i === spans.length - 1) d += ` L ${bx} ${by - 4}`;
    paths.push(d);
    if (i < spans.length - 1) paths.push(`M ${bx + 1.5} ${by - 3.5} L ${bx + 6} ${by} L ${bx + 1.5} ${by + 3.5}`);
  });
  const last = spans[spans.length - 1];
  return {
    paths,
    bands,
    end: { x: last.x1 * W, y: underlineY(field, last, last.x1) * H },
  };
}

export function MarkLayer({ marks, answer, onSelect }: {
  marks: PaperMark[]; answer: Answer; onSelect: (id: string) => void;
}) {
  const W = answer.page_width_pt;
  const H = answer.page_height_pt;
  /** 同じ語に付いた指摘は、記号を右へ並べる */
  const used = new Map<string, number>();
  return (
    <g>
      {marks.map((m) => {
        const g = geometry(m, W, H);
        const label = `${m.mark || '（・）'}${m.points ? ` ${m.points}` : ''}`;
        const labelAtEnd = g.end.x > W - (m.draft ? 90 : 60);
        const spot = `${Math.round(g.end.x)}/${Math.round(g.end.y)}`;
        const shift = m.inked ? 0 : used.get(spot) ?? 0;
        if (!m.inked) used.set(spot, shift + label.length * 9 + 4);
        return (
          <g key={m.id} className="paper-mark" data-issue={m.id}>
            {m.selected && g.bands.map((b, i) => (
              <rect key={i} x={b.x} y={b.y} width={b.w} height={b.h} rx={2} className="paper-selection" />
            ))}
            {g.paths.map((d, i) => (
              <g key={i}>
                {!m.inked && <path d={d} className={m.draft ? 'paper-line draft-line' : m.pending ? 'paper-line draw-line' : 'paper-line'}
                  pathLength={m.draft ? undefined : 1} />}
                <path d={d} className="paper-hit" role="button" aria-label={`指摘 ${label}`}
                  onPointerDown={(e) => { e.stopPropagation(); onSelect(m.id); }} />
              </g>
            ))}
            {(!m.inked || m.needsCheck) && <text x={labelAtEnd ? g.end.x - shift : g.end.x + 1 + shift} y={g.end.y + 10} textAnchor={labelAtEnd ? 'end' : 'start'}
              className="paper-text paper-label" onPointerDown={(e) => { e.stopPropagation(); onSelect(m.id); }}>
              {m.inked ? '' : label}{m.needsCheck ? ' ⚑' : ''}{m.draft ? ` ${m.draft}` : ''}
            </text>}
          </g>
        );
      })}
    </g>
  );
}
