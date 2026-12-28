import type { ComponentProps } from 'react';
import { cx } from './cx';

export interface ButtonProps extends ComponentProps<'button'> {
  /** primary（青）は、課題を作る画面の「添削を始める」だけに使う */
  variant?: 'default' | 'primary' | 'ghost';
  size?: 'default' | 'small';
}

export function Button({ variant = 'default', size = 'default', className, ...rest }: ButtonProps) {
  return (
    <button type="button" {...rest}
      className={cx('t3-btn', size === 'small' && 'is-small', variant !== 'default' && `is-${variant}`, className)} />
  );
}
