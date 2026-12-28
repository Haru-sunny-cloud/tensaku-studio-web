/** 添削の画面で、答案・解答解説・指摘の欄をどう並べるか（計算だけ） */
import { between } from './panels';

/**
 * 2枚の紙を並べている間、この幅からは、指摘の欄のために右の列をいつも空けておく。狭い窓では解答解説に重ねる。
 * どちらも、指摘を開いても閉じても紙の位置と大きさを変えないため。
 */
export const LANE_FROM = 1440;
/** 指摘の欄の列（カード 280 ＋ 左右 12） */
export const LANE = 304;
/** 境目を引いた時に、紙1枚に残す幅（PDFの帯が切れない幅） */
export const PAPER_MIN = 360;
/** 欄を重ねる窓での、解答解説の最小の幅。欄（292）の左に 160 残し、送れば全部見えるようにする */
export const KEY_MIN_UNDER_CARD = 452;

/** 解答解説の幅。total は境目（1px）も含めた2枚分の幅、share は解答解説の割合 */
export function splitPanes(total: number, share: number, underCard: boolean) {
  const both = Math.max(0, total - 1);
  const half = Math.floor(both / 2);
  const min = Math.min(underCard ? KEY_MIN_UNDER_CARD : PAPER_MIN, half);
  const max = both - Math.min(PAPER_MIN, half);
  return { both, half, min, max, key: between(Math.round(both * share), min, max) };
}
