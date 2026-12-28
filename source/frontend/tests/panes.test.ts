/** 答案と解答解説を並べる幅の計算と、場所の控え */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { flushKeyPlaces, keyPlaceId, noteKeyPlace, readKeyPlace, type KeyPlace } from '../src/lib/keyPlaces';
import { PAPER_MIN, splitPanes } from '../src/lib/panes';

describe('並べ方', () => {
  it('初めは同じ幅。引いても、紙が狭くなりすぎない', () => {
    expect(splitPanes(1025, 0.5, true)).toMatchObject({ both: 1024, half: 512, key: 512 });
    expect(splitPanes(1025, 0.1, true).key).toBe(452);
    expect(splitPanes(1025, 0.9, true).key).toBe(1024 - PAPER_MIN);
    expect(splitPanes(601, 0.9, true)).toMatchObject({ min: 300, max: 300, key: 300 });
  });
});

describe('設問ごとの、解答解説の場所', () => {
  const place = (page: number): KeyPlace => ({ page, x: 0.5, y: 0.3, atTop: false, mode: 'custom', scale: 1.2 });
  const q1 = keyPlaceId('p', 'as', '1');
  beforeEach(() => { flushKeyPlaces(); localStorage.clear(); });

  it('書く前でも読め、書いた後は控えから読める。設問ごとに別', () => {
    vi.useFakeTimers();
    noteKeyPlace(q1, place(2));
    expect(readKeyPlace(q1, 3)).toEqual(place(2));
    expect(localStorage.length).toBe(0);
    vi.advanceTimersByTime(300);
    expect(localStorage.length).toBe(1);
    expect(readKeyPlace(q1, 3)).toEqual(place(2));
    expect(readKeyPlace(keyPlaceId('p', 'as', '2'), 3)).toBeNull();
    vi.useRealTimers();
  });
  it('もうないページ・壊れた控えは使わない', () => {
    noteKeyPlace(q1, place(3));
    flushKeyPlaces();
    expect(readKeyPlace(q1, 2)).toBeNull();
    localStorage.setItem('tensaku_studio_key_places', JSON.stringify({ [q1]: { page: 'x' } }));
    expect(readKeyPlace(q1, 9)).toBeNull();
    localStorage.setItem('tensaku_studio_key_places', '[broken');
    expect(readKeyPlace(q1, 9)).toBeNull();
  });
});
