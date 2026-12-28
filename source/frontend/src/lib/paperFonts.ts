/**
 * 紙の赤い字の書体。返却PDFの組版と同じ物を受け取って、画面に足す（外へは通信しない）。
 * CSS の @font-face は使わない。リンク版の作業役を通らずに読みに行くことがあり、一度の失敗がそのまま残るため。
 */
export const PAPER_FONTS: { family: string; file: string; unicodeRange?: string }[] = [
  { family: 'Tensaku Zen Maru', file: 'ZenMaruGothic-Medium.ttf' },
  { family: 'Tensaku Inter', file: 'Inter-Medium.ttf', unicodeRange: 'U+0250-02FF' },
  { family: 'Tensaku Noto', file: 'NotoSansJP-Medium-足した字.ttf' },
];
const TRIES = 10;
const rest = (ms: number) => new Promise((done) => setTimeout(done, ms));

async function load({ family, file, unicodeRange }: (typeof PAPER_FONTS)[number]) {
  for (let n = 0; n < TRIES; n++) {
    if (n) await rest(Math.min(30000, 500 * 2 ** n));
    try {
      const res = await fetch(`/api/v1/assets/${encodeURIComponent(file)}`);
      if (!res.ok) continue;
      document.fonts.add(await new FontFace(family, await res.arrayBuffer(), { unicodeRange: unicodeRange ?? 'U+0-10FFFF' }).load());
      return;
    } catch { /* 間を空けて、もう一度読む */ }
  }
}

/** 画面を出した後に1回呼ぶ。読めるまでの間は、似た書体で同じ幅に収めて出る（InkLayer） */
export const loadPaperFonts = () => Promise.all(PAPER_FONTS.map(load));
