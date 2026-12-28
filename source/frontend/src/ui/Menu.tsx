import { useEffect, useLayoutEffect, useRef, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { Check } from 'lucide-react';

export interface MenuItem {
  label: ReactNode;
  /** 右端の弱い字（「実寸」、キーなど） */
  hint?: ReactNode;
  /** true / false を渡すと、左に ✓ の場所を取る */
  checked?: boolean;
  disabled?: boolean;
  onSelect?: () => void;
}

export interface MenuProps {
  /** 開くのに押した物。この右端（listbox は左端）にそろえて、すぐ下（入らなければ上）に出す */
  anchor: HTMLElement;
  items: readonly (MenuItem | 'line')[];
  onClose: () => void;
  label?: string;
  id?: string;
  /** listbox は Select が使う */
  role?: 'menu' | 'listbox';
}

/**
 * 開いている間だけ描く。
 *   const [at, setAt] = useState<HTMLElement | null>(null);
 *   <IconButton onClick={(e) => setAt(at ? null : e.currentTarget)} … />
 *   {at && <Menu anchor={at} items={…} onClose={() => setAt(null)} />}
 */
export function Menu({ anchor, items, onClose, label, id, role = 'menu' }: MenuProps) {
  const box = useRef<HTMLDivElement>(null);
  const close = useRef(onClose);
  useLayoutEffect(() => { close.current = onClose; });

  useLayoutEffect(() => {
    const m = box.current!;
    const r = anchor.getBoundingClientRect();
    const below = r.bottom + 4;
    m.style.left = `${Math.max(8, Math.min(window.innerWidth - m.offsetWidth - 8, role === 'listbox' ? r.left : r.right - m.offsetWidth))}px`;
    m.style.top = `${Math.max(8, below + m.offsetHeight > window.innerHeight - 8 ? r.top - m.offsetHeight - 4 : below)}px`;
  });

  useEffect(() => {
    const m = box.current!;
    m.focus({ preventScroll: true });
    const outside = (e: PointerEvent) => {
      const t = e.target as Node;
      // 開くのに押した物は、その onClick が閉じる
      if (!m.contains(t) && !anchor.contains(t)) close.current();
    };
    // 開いている間のキーはここだけが受け、点や拡大のキーへ渡さない
    const key = (e: KeyboardEvent) => {
      if (e.isComposing) return;
      e.stopPropagation();
      if (e.key === 'Escape' || e.key === 'Tab') {
        if (e.key === 'Escape') e.preventDefault();
        anchor.focus({ preventScroll: true });
        close.current();
        return;
      }
      if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(e.key)) return;
      e.preventDefault();
      const rows = [...m.querySelectorAll<HTMLButtonElement>('.t3-menu-item:not(:disabled)')];
      if (!rows.length) return;
      const now = rows.indexOf(document.activeElement as HTMLButtonElement);
      const checked = rows.findIndex((x) => x.getAttribute('aria-checked') === 'true' || x.getAttribute('aria-selected') === 'true');
      const last = rows.length - 1;
      const next = e.key === 'Home' ? 0
        : e.key === 'End' ? last
        : now < 0 ? (checked >= 0 ? checked : e.key === 'ArrowDown' ? 0 : last)
        : (now + (e.key === 'ArrowDown' ? 1 : last)) % rows.length;
      rows[next].focus();
    };
    const resized = () => close.current();
    window.addEventListener('pointerdown', outside, true);
    window.addEventListener('keydown', key, true);
    window.addEventListener('resize', resized);
    return () => {
      window.removeEventListener('pointerdown', outside, true);
      window.removeEventListener('keydown', key, true);
      window.removeEventListener('resize', resized);
    };
  }, [anchor]);

  const pick = (item: MenuItem) => {
    anchor.focus({ preventScroll: true });
    onClose();
    item.onSelect?.();
  };

  // カードのぼかしの中では position: fixed がずれるので、body の直下に出す
  return createPortal(
    <div ref={box} id={id} role={role} aria-label={label} tabIndex={-1} className="t3-menu t3-glass t3-scroll">
      {items.map((item, i) => {
        if (item === 'line') return <div key={i} role="separator" className="t3-menu-line" />;
        const tick = item.checked !== undefined;
        const aria = role === 'listbox' ? { role: 'option', 'aria-selected': !!item.checked }
          : tick ? { role: 'menuitemcheckbox', 'aria-checked': item.checked }
          : { role: 'menuitem' };
        return (
          <button key={i} type="button" tabIndex={-1} disabled={item.disabled} {...aria} className="t3-menu-item" onClick={() => pick(item)}>
            {tick && <span className="t3-menu-check">{item.checked && <Check aria-hidden />}</span>}
            {item.label}
            {item.hint != null && <span className="t3-menu-hint">{item.hint}</span>}
          </button>
        );
      })}
    </div>,
    document.body,
  );
}
