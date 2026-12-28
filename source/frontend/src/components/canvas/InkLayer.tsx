/** 返却PDFと同じ赤入れを、同じ字体・同じ位置で原本に重ねる。押すと、その指摘・短評・点が開く */
import { cx } from '../../ui';
import type { AnswerEnvelope, Build } from '../../types/contract';
import { grabKey, pendingShift, relabel, type Freshness, type Ink, type InkText } from '../../lib/ink';

const FONT = {
  zen: '"Tensaku Zen Maru", "Hiragino Maru Gothic ProN", sans-serif',
  inter: '"Tensaku Inter", "Gen Interface JP", sans-serif',
  noto: '"Tensaku Noto", "Gen Interface JP", sans-serif',
};

export function InkLayer({ ink, page, build, env, fresh, selected, hideOverall, grabbed }: {
  ink: Ink; page: number; build: Build; env: AnswerEnvelope; fresh: Freshness; selected: string | null;
  /** 講評を書いている間は、書いている文を代わりに出す */
  hideOverall: boolean;
  /** いまつかんでいる赤入れと、つかんでからのずれ（pt） */
  grabbed: { key: string; dx: number; dy: number } | null;
}) {
  const sheet = ink.pages[page - 1];
  if (!sheet) return null;
  const { answer, score } = env;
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
    if (!s || s.items.some((i) => score!.ungraded_item_ids.includes(i.item_id))) return null;
    return `${s.subtotal}`;
  };
  const printed = new Map(sheet.texts.filter((t) => t.subtotal).map((t) => [t.subtotal!, t.text]));

  const shown = (t: InkText): { text: string; old?: boolean } | null => {
    if (t.marks) return placed(t.marks) ? { text: relabel(t.text, t.marks, build, env) } : null;
    if (t.issue) return exists(t.issue) ? { text: relabel(t.text, [t.issue], build, env), old: !fresh.written.has(t.issue) } : null;
    if (t.subtotal) {
      const now = subtotal(t.subtotal);
      return now === null ? null : { text: now };
    }
    if (t.verdict) return printed.get(t.verdict) === subtotal(t.verdict) ? { text: t.text } : null;
    if (t.total) return score?.ungraded_item_ids.length ? null : { text: `${score?.total ?? t.text}` };
    if (t.overall) return hideOverall ? null : { text: t.text };
    return { text: t.text };
  };

  return (
    <g className="paper-ink">
      {sheet.paths.map((p, i) => {
        if (p.marks && !placed(p.marks)) return null;
        if (p.verdict && printed.get(p.verdict) !== subtotal(p.verdict)) return null;
        return <path key={i} d={p.d} transform={moved(p.block ?? null)} fill={p.fill ?? 'none'} stroke={p.stroke ?? 'none'} strokeWidth={p.width} pointerEvents="none" />;
      })}
      {sheet.texts.map((t, i) => {
        const now = shown(t);
        if (!now) return null;
        const stroked = t.stroke !== null;
        return (
          <text key={i} x={t.x} y={t.y} transform={moved(grabKey(t))} fontFamily={FONT[t.font]} fontSize={t.size} className={now.old ? 'is-old' : undefined}
            // 1字ずつの送りまで返却PDFと合わせる。字を替えた時は幅も変わるので、合わせない
            textLength={now.text === t.text && t.text.length > 1 ? t.w : undefined} lengthAdjust="spacing"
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
            data-issue={issue} data-question={issue ? undefined : t.question} />
        );
      })}
    </g>
  );
}
