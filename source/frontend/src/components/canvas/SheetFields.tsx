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
                left: INSET.left * k, right: INSET.right * k, top: INSET.top * k, fontSize: SIZE * k, lineHeight: `${LINE * k}px`,
              }}>{text}</span>
            )}
            {overall && !text && <span className="t3-sheet-hint">押して講評を書く</span>}
          </button>
        );
      })}
    </>
  );
}
