/** 返却PDFと同じ赤入れを、同じ字体・同じ位置で原本に重ねる。押すと、その指摘・短評・点が開く */
import { cx } from '../../ui';
import type { AnswerEnvelope, Build } from '../../types/contract';
import { useCurrent } from '../../store/studioStore';
import { isBlank } from '../../lib/paperScore';
import { wordNow } from '../../lib/stamps';
import { grabKey, linkOf, pendingShift, relabel, type Freshness, type Ink, type InkText } from '../../lib/ink';

const FONT = {
  zen: '"Tensaku Zen Maru", "Hiragino Maru Gothic ProN", sans-serif',
  inter: '"Tensaku Inter", "Gen Interface JP", sans-serif',
  noto: '"Tensaku Noto", "Gen Interface JP", sans-serif',
};

export function InkLayer({ ink, page, build, env, fresh, selected, hideOverall, grabbed, building, unmarked, bodyOf }: {
  ink: Ink; page: number; build: Build; env: AnswerEnvelope; fresh: Freshness; selected: string | null;
  /** いま組み直している。古い文が、もうすぐ新しくなる */
  building: boolean;
  /** 講評を書いている間は、書いている文を代わりに出す */
  hideOverall: boolean;
  /** まだ採点していない減点の設問。返却PDFでは満点だが、画面では採点済みに見せない */
  unmarked: ReadonlySet<string>;
  /** 書きかけを含む、いまの短評 */
  bodyOf: (questionId: string) => string;
  /** いまつかんでいる赤入れと、つかんでからのずれ（pt） */
  grabbed: { key: string; dx: number; dy: number } | null;
}) {
  const sheet = ink.pages[page - 1];
  if (!sheet) return null;
  const { answer, score } = env;
  const { assignment } = useCurrent();
  const shift = pendingShift(ink, answer);
  const by = (key: string | null): [number, number] => {
    const [dx, dy] = shift(key);
    return key && grabbed?.key === key ? [dx + grabbed.dx, dy + grabbed.dy] : [dx, dy];
  };
  const moved = (key: string | null) => {
    const [dx, dy] = by(key);
    return dx || dy ? `translate(${dx} ${dy})` : undefined;
  };
  const exists = (id: string) => answer.issues.some((i) => i.id === id);
  const placed = (ids: string[]) => ids.every((id) => fresh.placed.has(id));

  /** 小計の今の字。まだ付いていなければ null */
  const subtotal = (q: string): string | null => {
    const s = score?.questions.find((x) => x.question_id === q);
    if (!s || unmarked.has(q) || s.items.some((i) => score!.ungraded_item_ids.includes(i.item_id))) return null;
    return `${s.subtotal}`;
  };
  const whole = !unmarked.size && !score?.ungraded_item_ids.length;
  const perfect = whole && score?.total === score?.max_points;
  const printed = new Map(sheet.texts.filter((t) => t.subtotal).map((t) => [t.subtotal!, t.text]));

  /** 印の言葉は、同じ点でも、ほかの小問の点や短評で変わる。次に組んだ時に消える言葉は、もう出さない */
  const says = (t: InkText) => {
    const q = assignment?.questions.find((x) => x.id === t.verdict);
    return t.text === wordNow(t.verdict!, score, unmarked, !!q && isBlank(q, answer), bodyOf(t.verdict!));
  };
  const silent = new Set(sheet.texts.filter((t) => t.verdict && !says(t)).map((t) => t.verdict!));

  const shown = (t: InkText): { text: string; old?: boolean } | null => {
    if (t.marks) return placed(t.marks) ? { text: relabel(t.text, t.marks, build, env) } : null;
    if (t.issue) return exists(t.issue) ? { text: relabel(t.text, [t.issue], build, env), old: !fresh.written.has(t.issue) } : null;
    if (t.subtotal) {
      const now = subtotal(t.subtotal);
      return now === null ? null : { text: now };
    }
    if (t.verdict) return printed.get(t.verdict) === subtotal(t.verdict) && !silent.has(t.verdict) ? { text: t.text } : null;
    if (t.praise) return perfect ? { text: t.text } : null;
    if (t.total) return !whole ? null : { text: `${score?.total ?? t.text}` };
    if (t.overall) return hideOverall ? null : { text: t.text };
    return { text: t.text };
  };

  return (
    <g className={cx('paper-ink', building && 'is-building')}>
      {sheet.paths.map((p, i) => {
        if (p.marks && !placed(p.marks)) return null;
        if (p.praise && !perfect) return null;
        if (p.verdict && (printed.get(p.verdict) !== subtotal(p.verdict) || (p.word && silent.has(p.verdict)))) return null;
        return <path key={i} d={p.d} transform={moved(p.block ?? null)} fill={p.fill ?? 'none'} stroke={p.stroke ?? 'none'} strokeWidth={p.width} pointerEvents="none" />;
      })}
      {sheet.texts.map((t, i) => {
        const now = shown(t);
        if (!now) return null;
        const stroked = t.stroke !== null;
        return (
          <text key={i} x={t.x} y={t.y} transform={moved(grabKey(t))} fontFamily={FONT[t.font]} fontSize={t.size} className={now.old ? 'is-old' : undefined}
            // 1字ずつの送りまで返却PDFと合わせる。字を替えた時は幅も変わるので、合わせない
            textLength={now.text === t.text && t.text.length > 1 ? t.w : undefined} lengthAdjust="spacingAndGlyphs"
            fill={stroked ? 'none' : t.color} stroke={stroked ? t.color : 'none'} strokeWidth={t.stroke ?? undefined} strokeLinejoin="round">
            {now.text}
          </text>
        );
      })}
      {/* 押す所は、字の形ではなく行ごと */}
      {sheet.texts.map((t, i) => {
        if (t.stroke !== null || !(t.question || t.marks) || !shown(t)) return null;
        const issue = t.issue ?? t.marks?.find((id) => id === selected) ?? t.marks?.[0];
        const key = grabKey(t);
        return (
          <rect key={i} transform={moved(key)} data-grab={key ?? undefined} x={t.x - 1} y={t.y - t.size} width={t.w + 2} height={t.size + 3} rx={2}
            className={cx('paper-mark', !!issue && issue === selected && 'is-on', !!key && 'is-movable', !!key && grabbed?.key === key && 'is-held')}
            data-issue={issue} data-question={issue ? undefined : t.question} data-link={linkOf(sheet, t) ?? undefined} />
        );
      })}
    </g>
  );
}
