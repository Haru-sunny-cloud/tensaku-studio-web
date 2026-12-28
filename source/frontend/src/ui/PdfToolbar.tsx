import { useState } from 'react';
import { ChevronDown, ChevronUp, Maximize, Minus, MoveHorizontal, Plus, ScanText } from 'lucide-react';
import { IconButton } from './IconButton';
import { Menu } from './Menu';

/** 幅に合わせる・全体を表示・決めた倍率（1 = 100%） */
export type ZoomMode = 'width' | 'page' | number;

export const ZOOM_MIN = 0.3;
export const ZOOM_MAX = 4;
export const ZOOM_STEP = 1.25;
export const ZOOM_PRESETS = [0.5, 0.75, 1, 1.25, 1.5, 2, 3] as const;
export const clampZoom = (z: number) => Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, z));

export interface PdfToolbarProps {
  /** 見ているページ（1 から） */
  page: number;
  pageCount: number;
  onPrevPage: () => void;
  onNextPage: () => void;
  /** 省くと、1ページ目で前を、最後のページで次を薄くする */
  canPrev?: boolean;
  canNext?: boolean;
  /** 今の実際の倍率（1 = 100%） */
  scale: number;
  mode: ZoomMode;
  /** 数の時は、もう 30〜400% に収めてある */
  onModeChange: (mode: ZoomMode) => void;
  /** 手書きの欄だけを幅いっぱいに出す（答案だけ） */
  writing?: { on: boolean; onClick: () => void };
}

const MAC = typeof navigator !== 'undefined' && /Mac/.test(navigator.platform);
const key = (mac: string, win: string) => (MAC ? mac : win);

/** 答案・解答解説・返却PDF・講評の4つに共通の帯 */
export function PdfToolbar({
  page, pageCount, onPrevPage, onNextPage, canPrev = page > 1, canNext = page < pageCount, scale, mode, onModeChange, writing,
}: PdfToolbarProps) {
  const [at, setAt] = useState<HTMLElement | null>(null);
  const percent = `${Math.round(scale * 100)}%`;
  return (
    <div role="toolbar" aria-label="PDFの表示" className="t3-pdfbar">
      <span className="t3-pdfbar-page" title="ページ">{page} / {pageCount}</span>
      <IconButton label="前のページ" shortcut="[" disabled={!canPrev} onClick={onPrevPage}><ChevronUp aria-hidden /></IconButton>
      <IconButton label="次のページ" shortcut="]" disabled={!canNext} onClick={onNextPage}><ChevronDown aria-hidden /></IconButton>
      <span className="t3-pdfbar-gap" />
      <IconButton label="縮小" shortcut={key('⌘−', 'Ctrl −')} onClick={() => onModeChange(clampZoom(scale / ZOOM_STEP))}><Minus aria-hidden /></IconButton>
      <button type="button" className="t3-pdfbar-zoom" title="倍率を選ぶ" aria-label={`倍率 ${percent}`} aria-haspopup="menu" aria-expanded={!!at}
        onClick={(e) => setAt(at ? null : e.currentTarget)}>
        {percent}
      </button>
      <IconButton label="拡大" shortcut={key('⌘＋', 'Ctrl ＋')} onClick={() => onModeChange(clampZoom(scale * ZOOM_STEP))}><Plus aria-hidden /></IconButton>
      <span className="t3-pdfbar-gap" />
      {writing && <IconButton label={writing.on ? '紙の幅に戻す' : '手書きを大きく'} shortcut="Z" on={writing.on} onClick={writing.onClick}><ScanText aria-hidden /></IconButton>}
      <IconButton label="幅に合わせる" shortcut={key('⌘0', 'Ctrl 0')} on={mode === 'width'} onClick={() => onModeChange('width')}><MoveHorizontal aria-hidden /></IconButton>
      <IconButton label="全体を表示" shortcut={key('⌘9', 'Ctrl 9')} on={mode === 'page'} onClick={() => onModeChange('page')}><Maximize aria-hidden /></IconButton>
      {at && (
        <Menu anchor={at} label="倍率" onClose={() => setAt(null)}
          items={ZOOM_PRESETS.map((z) => ({ label: `${z * 100}%`, hint: z === 1 ? '実寸' : undefined, checked: mode === z, onSelect: () => onModeChange(z) }))} />
      )}
    </div>
  );
}
