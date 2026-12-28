import { useId, useState, type ComponentProps } from 'react';
import { ChevronDown } from 'lucide-react';
import { Menu } from './Menu';
import { cx } from './cx';

export interface SelectProps<T extends string> extends Omit<ComponentProps<'button'>, 'value' | 'onChange' | 'children'> {
  options: readonly { value: T; label: string; disabled?: boolean }[];
  value: T | null;
  onChange: (value: T) => void;
  /** まだ選んでいない時の字 */
  placeholder?: string;
}

/** 幅は style か className で決める */
export function Select<T extends string>({ options, value, onChange, placeholder = '', className, onClick, onKeyDown, ...rest }: SelectProps<T>) {
  const [at, setAt] = useState<HTMLElement | null>(null);
  const listId = useId();
  return (
    <>
      <button type="button" role="combobox" aria-haspopup="listbox" aria-expanded={!!at} aria-controls={at ? listId : undefined}
        {...rest} className={cx('t3-select', className)}
        onClick={(e) => { setAt(at ? null : e.currentTarget); onClick?.(e); }}
        onKeyDown={(e) => {
          onKeyDown?.(e);
          if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
          e.preventDefault();
          e.stopPropagation();
          setAt(e.currentTarget);
        }}>
        <span>{options.find((o) => o.value === value)?.label ?? placeholder}</span>
        <ChevronDown aria-hidden />
      </button>
      {at && (
        <Menu anchor={at} id={listId} role="listbox" label={rest['aria-label']} onClose={() => setAt(null)}
          items={options.map((o) => ({ label: o.label, checked: o.value === value, disabled: o.disabled, onSelect: () => onChange(o.value) }))} />
      )}
    </>
  );
}
