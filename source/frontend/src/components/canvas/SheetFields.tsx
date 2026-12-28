/** 答案の講評欄・氏名欄・一言欄。押すと、右のカードに書く所が開く。書いている講評は、その場で紙に出る */
import type { Answer } from '../../types/contract';
import { useCurrent, useStudio } from '../../store/studioStore';
import { focusField } from '../../lib/focusCheck';
import { joinOverall } from '../../lib/overallText';
import { cx } from '../../ui';

/** 講評の字と、欄の中の余白（pt）。返却PDFと同じ（engine の 講評の箱・講評の行送り） */
const SIZE = 9;
const LINE = 12.6;
const INSET = { left: 4, top: 15, right: 4 };
/** 自動で見つけた講評の枠は、組む時に少し広がる（紙に対する割合。backend の SHEET_MARGIN と同じ）。同じ所で折り返すために足す */
export const WIDER = { left: 0.003, top: 0.0028, right: 0.0045 };
/** 枠の線の太さ（px）。中の字は、線の内側から数えて置かれる */
const LINE_WIDTH = 1;

const OPENS: Partial<Record<Answer['fields'][number]['role'], [name: string, label: string]>> = {
  overall: ['overall-text', '講評を書く'], name: ['student-name', '氏名を入れる'], message: ['student-message', '生徒からの一言を写す'],
};

export function SheetFields({ page, width, live }: { page: number; width: number; live: boolean }) {
  const { answer, key } = useCurrent();
  const draft = useStudio((s) => s.overallDrafts[key]);
  if (!answer) return null;
  const k = width / answer.page_width_pt;
  const text = joinOverall(draft ?? answer.overall);
  return (
    <>
      {answer.fields.filter((f) => !f.deleted && f.page === page && OPENS[f.role]).map((f) => {
        const [name, label] = OPENS[f.role]!;
        const overall = f.role === 'overall';
        const wider = f.origin === 'auto' ? WIDER : { left: 0, top: 0, right: 0 };
        return (
          <button key={f.id} type="button" title={label} aria-label={label}
            className={cx('t3-sheet-field t3-on-paper', overall && !text && 'is-empty')}
            style={{
              left: `${f.box[0] * 100}%`, top: `${f.box[1] * 100}%`,
              width: `${(f.box[2] - f.box[0]) * 100}%`, height: `${(f.box[3] - f.box[1]) * 100}%`,
            }}
            onClick={() => { useStudio.getState().openNotes(true); focusField(name); }}>
            {overall && live && text && (
              <span className="t3-sheet-overall" style={{
                left: (INSET.left - wider.left * answer.page_width_pt) * k - LINE_WIDTH, right: (INSET.right - wider.right * answer.page_width_pt) * k - LINE_WIDTH,
                top: (INSET.top - wider.top * answer.page_height_pt) * k - LINE_WIDTH, fontSize: SIZE * k, lineHeight: `${LINE * k}px`,
              }}>{text}</span>
            )}
            {overall && !text && <span className="t3-sheet-hint">押して講評を書く</span>}
          </button>
        );
      })}
    </>
  );
}
