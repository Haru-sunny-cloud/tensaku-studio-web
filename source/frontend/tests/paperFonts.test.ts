/** 紙の書体の読み込み。失敗が残らず、読み直すこと */
import { readFileSync } from 'node:fs';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { PAPER_FONTS, loadPaperFonts } from '../src/lib/paperFonts';

const added: string[] = [];
beforeEach(() => {
  added.length = 0;
  vi.useFakeTimers();
  vi.stubGlobal('FontFace', class { constructor(readonly family: string) {} async load() { return this; } });
  Object.defineProperty(document, 'fonts', { configurable: true, value: { add: (f: { family: string }) => added.push(f.family) } });
});
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

it('断られても、つながらなくても、読み直して3つとも足す', async () => {
  let n = 0;
  vi.stubGlobal('fetch', vi.fn(async () => {
    n++;
    if (n <= 3) return new Response('', { status: 403 });
    if (n <= 5) throw new TypeError('つながらない');
    return new Response(new Uint8Array(4));
  }));
  const done = loadPaperFonts();
  await vi.runAllTimersAsync();
  await done;
  expect(added.sort()).toEqual(PAPER_FONTS.map((f) => f.family).sort());
});

it('CSS からは読まない（リンク版で失敗が残る）', () => {
  expect(readFileSync('src/index.css', 'utf8')).not.toContain('@font-face');
});

it('字を幅に収める時は、字の形ごと縮める（代わりの書体でも重ならない）', () => {
  expect(readFileSync('src/components/canvas/InkLayer.tsx', 'utf8')).toContain('lengthAdjust="spacingAndGlyphs"');
});
