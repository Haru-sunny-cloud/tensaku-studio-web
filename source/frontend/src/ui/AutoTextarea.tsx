import { useImperativeHandle, useLayoutEffect, useRef, type ComponentProps } from 'react';
import { cx } from './cx';

export type AutoTextareaProps = ComponentProps<'textarea'>;

const NATIVE = typeof CSS !== 'undefined' && CSS.supports('field-sizing', 'content');

/** field-sizing がないブラウザ用。上下の限りは CSS の min-height / max-height が決める */
function grow(el: HTMLTextAreaElement) {
  if (NATIVE) return;
  el.style.height = 'auto';
  el.style.height = `${el.scrollHeight + el.offsetHeight - el.clientHeight}px`;
}

export function AutoTextarea({ className, ref, onInput, ...rest }: AutoTextareaProps) {
  const inner = useRef<HTMLTextAreaElement>(null);
  useImperativeHandle(ref, () => inner.current!, []);
  useLayoutEffect(() => { if (inner.current) grow(inner.current); });
  return (
    <textarea {...rest} ref={inner} className={cx('t3-field is-area', className)}
      onInput={(e) => { grow(e.currentTarget); onInput?.(e); }} />
  );
}
