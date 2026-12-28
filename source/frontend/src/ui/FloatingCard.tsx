import { useRef, type ComponentProps, type ReactNode } from 'react';
import { cx } from './cx';
import { useSteadyScroll } from './steadyScroll';

export interface FloatingCardProps extends ComponentProps<'aside'> {
  /** 下に固定する行（保存の状態と「…」） */
  footer?: ReactNode;
  /** 上に固定する行（合計・題）。長い一覧を送っても隠れない */
  head?: ReactNode;
  /** いつも見えている行（講評など）。長い一覧を送っても隠れない */
  pinned?: ReactNode;
  /** 送る中身の下に固定する段。中身の行の位置は、これが出ても変わらない */
  below?: ReactNode;
}

/** 紙の右上に浮くカード。PdfToolbar と同じ position: relative の親に入れる */
export function FloatingCard({ footer, head, pinned, below, className, children, ...rest }: FloatingCardProps) {
  const list = useRef<HTMLDivElement>(null);
  useSteadyScroll(list);
  return (
    <aside {...rest} className={cx('t3-card t3-glass', className)}>
      {head != null && <div className="t3-card-head">{head}</div>}
      <div ref={list} className="t3-card-list t3-scroll">{children}</div>
      {pinned != null && <div className="t3-card-pinned">{pinned}</div>}
      {below != null && <div className="t3-card-below t3-scroll">{below}</div>}
      {footer != null && <div className="t3-card-footer">{footer}</div>}
    </aside>
  );
}

export function CardSection({ heading, className, children, ...rest }: ComponentProps<'div'> & { heading?: ReactNode }) {
  return (
    <div {...rest} className={cx('t3-card-section', className)}>
      {heading != null && <div className="t3-card-heading">{heading}</div>}
      {children}
    </div>
  );
}

export interface CardRowProps extends Omit<ComponentProps<'button'>, 'value' | 'children'> {
  label: ReactNode;
  /** 右端の弱い字（例: 6 / 7） */
  value?: ReactNode;
  on?: boolean;
}

export function CardRow({ label, value, on, className, ...rest }: CardRowProps) {
  return (
    <button type="button" aria-pressed={on} {...rest} className={cx('t3-card-row', on && 'is-on', className)}>
      <span className="t3-card-row-label">{label}</span>
      {value != null && <span className="t3-card-row-value">{value}</span>}
    </button>
  );
}

/** 合計の行。押せない。note は点の後ろの一言（まだ 2問） */
export function CardTotal({ label = '合計', score, max, note }: { label?: ReactNode; score: number; max: number; note?: string }) {
  const part = max > 0 ? Math.min(1, Math.max(0, score / max)) : 0;
  return (
    <div className="t3-card-row">
      <span className="t3-card-row-label">{label}</span>
      <span className="t3-card-track" aria-hidden><span style={{ width: `${part * 100}%` }} /></span>
      <span className="t3-card-total">{score}<span> / {max}{note && `・${note}`}</span></span>
    </div>
  );
}
