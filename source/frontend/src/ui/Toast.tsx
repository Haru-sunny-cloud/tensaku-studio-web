import { useEffect, useRef, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { Button } from './Button';
import { cx } from './cx';

export interface ToastProps {
  children: ReactNode;
  /** 例: { label: '元に戻す', onClick: undo } */
  action?: { label: string; onClick: () => void };
  /** 6秒たった時と、action を押した時に呼ぶ */
  onClose: () => void;
}

export const TOAST_MS = 6000;

/** 1つだけ出す。続けて出す時は key を変えると、6秒を数え直す */
export function Toast({ children, action, onClose }: ToastProps) {
  const close = useRef(onClose);
  useEffect(() => { close.current = onClose; });
  useEffect(() => {
    const t = window.setTimeout(() => close.current(), TOAST_MS);
    return () => window.clearTimeout(t);
  }, []);
  return createPortal(
    <div role="status" className={cx('t3-toast t3-glass', action && 'has-action')}>
      <span>{children}</span>
      {action && <Button size="small" variant="ghost" onClick={() => { onClose(); action.onClick(); }}>{action.label}</Button>}
    </div>,
    document.body,
  );
}
