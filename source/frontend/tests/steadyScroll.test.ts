/** 一覧の高さが変わった時の送り。選んだ行は見え、ほかの行は動かない */
import { act, createElement } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import { FloatingCard } from '../src/ui';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

it('下の欄が出て一覧が縮んだら、選んだ行が隠れる分だけ送る。見えたままの行と、人が送って離れた行は動かさない', () => {
  let resized = () => {};
  vi.stubGlobal('ResizeObserver', class { constructor(f: () => void) { resized = f; } observe() {} disconnect() {} });
  const box = document.body.appendChild(document.createElement('div'));
  const root = createRoot(box);
  const render = (on: number) => act(() => root.render(createElement(FloatingCard, null,
    ...Array.from({ length: 10 }, (_, i) => createElement('button', { key: i, className: `t3-card-row${i === on ? ' is-on' : ''}` })))));
  // 1行 30、10行
  let [height, top] = [300, 0];
  const proto = HTMLElement.prototype;
  const old = ['clientHeight', 'scrollHeight', 'scrollTop'].map((k) => [k, Object.getOwnPropertyDescriptor(proto, k)] as const);
  Object.defineProperties(proto, {
    clientHeight: { configurable: true, get: () => height },
    scrollHeight: { configurable: true, get: () => 300 },
    scrollTop: { configurable: true, get: () => top, set: (v: number) => { top = v; } },
  });
  vi.spyOn(proto, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
    const at = [...box.querySelectorAll('button')].indexOf(this as HTMLButtonElement);
    return { top: at < 0 ? 0 : at * 30 - top, height: 30 } as DOMRect;
  });
  const shrink = (to: number) => { height = to; resized(); return top; };
  render(2);
  expect(shrink(150)).toBe(0);
  render(7);
  expect(shrink(140)).toBe(100);      // 8行目の下の端 240 が、140 の高さに入る所
  height = 90;                        // 続けて縮んだ時に、送りの知らせが先に届いても、見失わない
  box.querySelector('.t3-card-list')!.dispatchEvent(new Event('scroll'));
  expect(shrink(90)).toBe(150);
  expect(shrink(200)).toBe(150);      // 広がっても動かない
  top = 0;                            // 人が上へ送った
  box.querySelector('.t3-card-list')!.dispatchEvent(new Event('scroll'));
  expect(shrink(120)).toBe(0);
  act(() => root.unmount());
  old.forEach(([k, d]) => { if (d) Object.defineProperty(proto, k, d); else delete (proto as unknown as Record<string, unknown>)[k]; });
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});
