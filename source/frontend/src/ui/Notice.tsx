import type { ReactNode } from 'react';
import { CircleAlert, Info } from 'lucide-react';
import { cx } from './cx';

/** 画面の中に置く知らせ（紙の上・窓の中）。warn は注意の色の絵を付ける。赤は使わない */
/** quiet: 入力のたびに変わる知らせ。読み上げに割り込まない */
export function Notice({ tone = 'warn', quiet = false, children, className }: { tone?: 'info' | 'warn'; quiet?: boolean; children: ReactNode; className?: string }) {
  const Icon = tone === 'warn' ? CircleAlert : Info;
  return (
    <div role={tone === 'warn' && !quiet ? 'alert' : 'status'} className={cx('t3-notice', tone === 'warn' && 'is-warn', className)}>
      <Icon aria-hidden />
      <div>{children}</div>
    </div>
  );
}

export function Kbd({ children }: { children: ReactNode }) {
  return <kbd className="t3-kbd">{children}</kbd>;
}
