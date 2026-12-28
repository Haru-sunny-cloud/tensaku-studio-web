import type { ComponentProps } from 'react';
import { cx } from './cx';

export type InputProps = ComponentProps<'input'>;

export function Input({ className, ...rest }: InputProps) {
  return <input autoComplete="off" {...rest} className={cx('t3-field', className)} />;
}
