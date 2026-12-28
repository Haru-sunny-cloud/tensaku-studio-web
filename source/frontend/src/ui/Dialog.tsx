import { useEffect, useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { X } from 'lucide-react';
import { IconButton } from './IconButton';
import { cx } from './cx';

const TABBABLE = 'button:not(:disabled), input:not(:disabled), textarea:not(:disabled), select:not(:disabled), a[href], summary, [tabindex]:not([tabindex="-1"])';

export interface DialogProps {
  title: string;
  onClose: () => void;
  children: ReactNode;
  /** 下に並べるボタン（右寄せ） */
  footer?: ReactNode;
  /** 幅（px）。省くと 680 */
  width?: number;
  /** false を返す間は、Esc と外側で閉じない（保存を待つ間など）。× はいつでも閉じる */
  canClose?: () => boolean;
  className?: string;
}

/**
 * 窓。後ろは暗くせず、面の色60%＋ぼかし。
 * 最初に data-autofocus の付いた物へ、なければ窓そのものへ移り、閉じたら元の所へ戻す。
 * 入力欄のある窓は、外側を押しても閉じない。
 */
export function Dialog({ title, onClose, children, footer, width, canClose, className }: DialogProps) {
  const ref = useRef<HTMLDivElement>(null);
  // autoFocus が動く前（最初の描画中）に、戻り先を控える
  const [previous] = useState(() => document.activeElement as HTMLElement | null);
  useEffect(() => {
    const panel = ref.current;
    const first = panel?.querySelector<HTMLElement>('[data-autofocus]');
    if (first) first.focus();
    else if (!panel?.contains(document.activeElement)) panel?.focus();
    return () => previous?.focus?.();
  }, [previous]);
  // ボタンが押せなくなった時などに、フォーカスが窓の外へ落ちても、Tab で後ろの画面へ行かせない
  useEffect(() => {
    const guard = (e: KeyboardEvent) => {
      const panel = ref.current;
      const now = document.activeElement;
      if (e.key !== 'Tab' || !panel || panel.contains(now) || now?.closest('.t3-menu')) return;
      e.preventDefault();
      (panel.querySelector<HTMLElement>(TABBABLE) ?? panel).focus();
    };
    window.addEventListener('keydown', guard, true);
    return () => window.removeEventListener('keydown', guard, true);
  }, []);
  const free = () => canClose?.() ?? true;
  return createPortal(
    <div className="t3-veil"
      onPointerDown={(e) => {
        if (e.target !== e.currentTarget) return;
        // 押した先（後ろ）へフォーカスが移らないようにして、閉じた時に元の所へ戻す
        e.preventDefault();
        if (free() && !ref.current?.querySelector('input, textarea, select')) onClose();
      }}
      onKeyDown={(e) => {
        if (e.key === 'Tab') {
          // Tab は窓の中だけを回る
          const stops = [...(ref.current?.querySelectorAll<HTMLElement>(TABBABLE) ?? [])].filter((x) => x.offsetParent !== null);
          if (!stops.length) { e.preventDefault(); return; }
          const first = stops[0];
          const last = stops[stops.length - 1];
          const now = document.activeElement;
          if (e.shiftKey ? now === first || now === ref.current : now === last) {
            e.preventDefault();
            (e.shiftKey ? last : first).focus();
          }
          return;
        }
        if (e.key !== 'Escape' || e.nativeEvent.isComposing) return;
        e.stopPropagation();
        if (free()) onClose();
      }}>
      <div ref={ref} tabIndex={-1} role="dialog" aria-modal="true" aria-label={title} className={cx('t3-dialog', className)} style={width ? { width: `min(${width}px, calc(100vw - 32px))` } : undefined}>
        <header className="t3-dialog-head">
          <h2>{title}</h2>
          <IconButton label="閉じる" shortcut="Esc" onClick={onClose}><X aria-hidden /></IconButton>
        </header>
        <div className="t3-dialog-body t3-scroll">{children}</div>
        {footer != null && <footer className="t3-dialog-foot">{footer}</footer>}
      </div>
    </div>,
    document.body,
  );
}
