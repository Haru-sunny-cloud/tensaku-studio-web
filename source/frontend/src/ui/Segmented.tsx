import type { ReactNode } from 'react';
import { cx } from './cx';

export interface SegmentedProps<T extends string> {
  options: readonly { value: T; label: ReactNode; disabled?: boolean }[];
  /** まだ選んでいない時は null */
  value: T | null;
  onChange: (value: T) => void;
  /** 読み上げ用の名前 */
  label: string;
  /** 画面の切り替え（添削・講評・返却PDF）は true */
  tabs?: boolean;
  className?: string;
}

export function Segmented<T extends string>({ options, value, onChange, label, tabs = false, className }: SegmentedProps<T>) {
  return (
    <div role={tabs ? 'tablist' : 'group'} aria-label={label} className={cx('t3-seg', className)}>
      {options.map((o) => {
        const on = o.value === value;
        return (
          <button key={o.value} type="button" disabled={o.disabled} className={cx(on && 'is-on')}
            {...(tabs ? { role: 'tab', 'aria-selected': on } : { 'aria-pressed': on })}
            onClick={() => onChange(o.value)}>
            {o.label}
          </button>
        );
      })}
    </div>
  );
}
