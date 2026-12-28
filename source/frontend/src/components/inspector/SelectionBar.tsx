/** 文を選ぶと、選んだ所のすぐ上に出る小さな操作。四角で囲むのは行ごとなので、選んだ文のある行を囲む */
import { useEffect, useLayoutEffect, useRef, type RefObject } from 'react';
import { createPortal } from 'react-dom';
import { Square, SquareDashed } from 'lucide-react';

const MAC = /Mac/.test(navigator.platform);

/** 後ろに重ねた同じ字組みから、選んだ範囲の画面上の場所を読む（入力欄そのものは場所を教えてくれない） */
function placeOf(layer: HTMLElement, from: number, to: number): DOMRect | null {
  const range = document.createRange();
  let at = 0;
  let begun = false;
  for (const row of layer.children) {
    const node = row.firstChild;
    if (!node) return null;
    const length = node.textContent === '\u200b' ? 0 : node.textContent!.length;
    if (!begun && from <= at + length) {
      range.setStart(node, Math.max(0, from - at));
      begun = true;
    }
    if (begun && to <= at + length) {
      range.setEnd(node, Math.max(0, to - at));
      return range.getClientRects()[0] ?? range.getBoundingClientRect();
    }
    at += length + 1;
  }
  return null;
}

export function SelectionBar({ layer, area, from, to, boxed, onBox, onClose }: {
  layer: RefObject<HTMLDivElement | null>; area: RefObject<HTMLTextAreaElement | null>;
  from: number; to: number; boxed: boolean; onBox: () => void; onClose: () => void;
}) {
  const bar = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const place = () => {
      const el = bar.current;
      const field = area.current?.getBoundingClientRect();
      const at = layer.current && placeOf(layer.current, from, to);
      if (!el || !field || !at) return;
      // 送って見えなくなった文の上には出さず、欄の端で止める
      const top = Math.min(Math.max(at.top, field.top), field.bottom - 20);
      const above = top - el.offsetHeight - 6;
      el.style.left = `${Math.max(8, Math.min(window.innerWidth - el.offsetWidth - 8, at.left))}px`;
      el.style.top = `${above >= 8 ? above : top + 26}px`;
    };
    place();
    window.addEventListener('resize', place);
    document.addEventListener('scroll', place, true);
    return () => {
      window.removeEventListener('resize', place);
      document.removeEventListener('scroll', place, true);
    };
  });
  // Esc は、まずこの操作だけを閉じる
  const close = useRef(onClose);
  useLayoutEffect(() => { close.current = onClose; });
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || e.isComposing) return;
      e.preventDefault();
      e.stopPropagation();
      close.current();
    };
    window.addEventListener('keydown', key, true);
    return () => window.removeEventListener('keydown', key, true);
  }, []);

  return createPortal(
    // 押しても、選んだ範囲とカーソルを失わない
    <div ref={bar} role="toolbar" aria-label="選んだ文" className="t3-menu t3-glass t3-selection" onMouseDown={(e) => e.preventDefault()}>
      <button type="button" className="t3-menu-item" onClick={onBox}>
        {boxed ? <SquareDashed aria-hidden /> : <Square aria-hidden />}{boxed ? '四角をやめる' : '四角で囲む'}
        <span className="t3-menu-hint">{MAC ? '⌘E' : 'Ctrl E'}</span>
      </button>
    </div>,
    document.body,
  );
}
