import type { ComponentProps } from 'react';
import { cx } from './cx';

export interface PointButtonProps extends Omit<ComponentProps<'button'>, 'children'> {
  /** 引く点。0 は「減点なし」 */
  points: number;
  /** ボタンの字（取れた点など）。省くと「−点」 */
  label?: string;
  selected?: boolean;
}

export function PointButton({ points, label, selected = false, className, ...rest }: PointButtonProps) {
  return (
    <button type="button" aria-pressed={selected} {...rest}
      className={cx('t3-point', points === 0 && !label && 'is-none', selected && 'is-on', className)}>
      {label ?? (points === 0 ? '減点なし' : `\u2212${points}`)}
    </button>
  );
}
