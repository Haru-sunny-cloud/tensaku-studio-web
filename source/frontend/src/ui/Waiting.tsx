import type { ReactNode } from 'react';
import { Loader2 } from 'lucide-react';
import { useLate } from '../lib/late';
import { cx } from './cx';

/** 待っている場所そのものに置く小さな札。すぐ終わる時は出ない */
export function Waiting({ children, className }: { children: ReactNode; className?: string }) {
  if (!useLate(true)) return null;
  return <span role="status" className={cx('t3-waiting', className)}><Loader2 aria-hidden className="animate-spin" />{children}</span>;
}

/** これから開く紙。中身が来るまで、同じ形の白い紙を置いておく */
export function WaitingPaper({ children }: { children: ReactNode }) {
  return <div className="t3-waiting-paper"><div className="t3-paper t3-sheet t3-on-paper"><Waiting>{children}</Waiting></div></div>;
}
