/**
 * 一覧の高さが変わっても、行を動かさない。端まで送ってあった一覧も、広がった時にずり落ちない。
 * ただし、選んでいる行が下の欄に隠れる時だけ、見える所まで送る。
 */
import { useEffect, type RefObject } from 'react';

export function useSteadyScroll(ref: RefObject<HTMLElement | null>) {
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    let top = el.scrollTop;
    let height = el.clientHeight;
    let last: Element | null = null;
    /** 高さが変わって、見えていた（か、いま選んだばかりの）行が隠れるなら、その分だけ送る。人が送って離れた行へは戻さない */
    const reveal = () => {
      const on = el.querySelector('.t3-card-row.is-on');
      if (on) {
        const from = on.getBoundingClientRect().top - el.getBoundingClientRect().top + el.scrollTop;
        const to = from + on.getBoundingClientRect().height;
        if (on !== last || (to > top && from < top + height)) top = Math.min(Math.max(top, to - el.clientHeight), from);
      }
      last = on;
    };
    /** 足りない分だけ、中身の下に空きを足す。上へ送れば、その分だけ減らす */
    const hold = () => {
      const spare = parseFloat(el.style.getPropertyValue('--steady') || '0');
      const content = el.scrollHeight - spare;
      const need = top + el.clientHeight - content;
      // 中身が全部入るなら、送らずに見せる
      const next = need > 0.5 && top > 0 && content > el.clientHeight ? Math.ceil(need) : 0;
      if (next !== spare) el.style.setProperty('--steady', `${next}px`);
      if (Math.abs(el.scrollTop - top) > 0.5) el.scrollTop = top;
      top = el.scrollTop;
      height = el.clientHeight;
    };
    // 高さが変わったせいで縮められた送りは、人が送った物ではない
    const scrolled = () => {
      if (el.clientHeight === height) top = el.scrollTop;
      else reveal();
      hold();
    };
    const seen = new ResizeObserver(() => { reveal(); hold(); });
    seen.observe(el);
    el.addEventListener('scroll', scrolled, { passive: true });
    return () => { seen.disconnect(); el.removeEventListener('scroll', scrolled); };
  }, [ref]);
}
