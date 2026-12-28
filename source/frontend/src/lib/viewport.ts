/** 窓の幅で決まる並べ方 */
import { useEffect, useState } from 'react';

/** この幅からは、紙・解答解説・指摘の欄を横に並べられる */
export const THREE_COLUMNS = '(min-width: 1440px)';

export function useMedia(query: string) {
  const [matches, setMatches] = useState(() => window.matchMedia(query).matches);
  useEffect(() => {
    const media = window.matchMedia(query);
    const apply = () => setMatches(media.matches);
    apply();
    media.addEventListener('change', apply);
    return () => media.removeEventListener('change', apply);
  }, [query]);
  return matches;
}

export function useWindowSize() {
  const [size, setSize] = useState(() => ({ width: window.innerWidth, height: window.innerHeight }));
  useEffect(() => {
    const apply = () => setSize({ width: window.innerWidth, height: window.innerHeight });
    apply();
    window.addEventListener('resize', apply);
    return () => window.removeEventListener('resize', apply);
  }, []);
  return size;
}

export const roomForThree = () => window.matchMedia(THREE_COLUMNS).matches;
