import type { ComponentProps } from 'react';
import { cx } from './cx';

export interface SwitchProps extends Omit<ComponentProps<'button'>, 'onChange'> {
  checked: boolean;
  onChange: (checked: boolean) => void;
  /** 読み上げ用の名前 */
  label: string;
}

export function Switch({ checked, onChange, label, className, ...rest }: SwitchProps) {
  return (
    <button type="button" role="switch" aria-checked={checked} aria-label={label} {...rest}
      className={cx('t3-switch', className)} onClick={() => onChange(!checked)} />
  );
}
