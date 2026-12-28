import { useEffect, useState } from 'react';

/** 待ちの表示を出し始めるまで（ミリ秒）。これより早く終わる物は、ちらつくので出さない */
export const LATE = 300;

/** on が LATE 続いたら true。終わったら、すぐ false */
export function useLate(on: boolean): boolean {
  const [late, setLate] = useState(false);
  useEffect(() => {
    if (!on) return;
    const t = window.setTimeout(() => setLate(true), LATE);
    return () => { window.clearTimeout(t); setLate(false); };
  }, [on]);
  return on && late;
}
