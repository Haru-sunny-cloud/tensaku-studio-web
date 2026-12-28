import type { ComponentProps, ReactNode } from 'react';
import { cx } from './cx';

/** 節の題（16/28/600） */
export function SectionTitle({ className, ...rest }: ComponentProps<'h3'>) {
  return <h3 {...rest} className={cx('t3-title', className)} />;
}

/** 設定・課題の箱。中に BoxRow を並べる */
export function Box({ className, ...rest }: ComponentProps<'div'>) {
  return <div {...rest} className={cx('t3-box', className)} />;
}

export interface BoxRowProps extends Omit<ComponentProps<'div'>, 'title'> {
  /** 題（14/500）。渡すと、左に題と説明、右に children を置く */
  title?: ReactNode;
  /** 題の4px下の説明（12/18） */
  description?: ReactNode;
  /** tight: 入力欄が並ぶ行。sub: 上の行に付く続きの行（境目の線なし） */
  kind?: 'default' | 'tight' | 'sub';
}

export function BoxRow({ title, description, kind = 'default', className, children, ...rest }: BoxRowProps) {
  return (
    <div {...rest} className={cx('t3-box-row', kind !== 'default' && `is-${kind}`, className)}>
      {title != null && (
        <div className="t3-box-main">
          <div className="t3-box-title">{title}</div>
          {description != null && <div className="t3-box-desc">{description}</div>}
        </div>
      )}
      {children}
    </div>
  );
}
