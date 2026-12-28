import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { createBuildRequester } from '../src/api/client';

beforeEach(() => { vi.useFakeTimers(); vi.stubGlobal('window', globalThis); });
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

it('書き続けて予約が延び続けても、紙の作り直しを頼む', () => {
  const requester = createBuildRequester(1500, 2500);
  const run = vi.fn();
  for (let t = 0; t < 6000; t += 300) {
    requester.schedule('a', run, 500);
    vi.advanceTimersByTime(300);
    requester.cancel('a');                  // 保存を始めるたびに、予約は取り消される
  }
  expect(run).toHaveBeenCalledTimes(2);
});

it('手を止めたら、待ち時間の後に1回だけ頼む', () => {
  const requester = createBuildRequester();
  const run = vi.fn();
  requester.schedule('a', run, 500);
  vi.advanceTimersByTime(300);
  requester.schedule('a', run, 500);
  vi.advanceTimersByTime(499);
  expect(run).not.toHaveBeenCalled();
  vi.advanceTimersByTime(5000);
  expect(run).toHaveBeenCalledTimes(1);
});
