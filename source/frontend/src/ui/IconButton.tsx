import type { ComponentProps } from 'react';
import { cx } from './cx';

export interface IconButtonProps extends ComponentProps<'button'> {
  /** 読み上げと、乗せた時の説明に使う */
  label: string;
  /** 乗せた時の説明だけに足すキー（例: ⌘0） */
  shortcut?: string;
  on?: boolean;
}

/** 絵（lucide-react）は children に入れる。大きさと線の太さは CSS が決める */
export function IconButton({ label, shortcut, on, className, ...rest }: IconButtonProps) {
  return (
    <button type="button" aria-label={label} aria-pressed={on} title={shortcut ? `${label}  ${shortcut}` : label}
      {...rest} className={cx('t3-icon-btn', on && 'is-on', className)} />
  );
}
