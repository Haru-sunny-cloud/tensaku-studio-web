/** キーの一覧。動きの正本は lib/shortcuts.ts（画面全体）・lib/pdfViewport.ts（紙）・canvas/PageView.tsx（なぞる） */
import { useStudio } from '../store/studioStore';
import { Box, BoxRow, Dialog } from '../ui';

const MAC = /Mac/.test(navigator.platform);
const key = (mac: string, win: string) => (MAC ? mac : win);

const ROWS: [text: string, keys: string][] = [
  // 指摘を書く
  ['語をなぞって指摘する', 'ドラッグ'],
  ['1語を選ぶ・そこの指摘を開く', 'クリック'],
  ['1字単位で選ぶ', key('⌥ ドラッグ', 'Alt ドラッグ')],
  ['開いている指摘の範囲を伸ばす', key('⇧ クリック', 'Shift クリック')],
  ['答案全体への指摘', '欄の左の余白をクリック'],
  ['なぞった範囲の、ほかの候補に変える', 'Tab'],
  ['紙の赤い字を動かす（元の所へ近づけると戻る）', '赤い字をドラッグ'],
  ['減点の設問: 引く点 / 減点なし', '1 〜 9 / 0'],
  ['○×・加点の設問: 取れた点（0 は 0点）', '0 〜 9'],
  ['区分を変える', '↑ ↓'],
  ['うっかり / 判読できない', 'U / H'],
  ['文へ進む / 閉じた後は、その設問の短評へ', 'Enter'],
  ['書いている行を四角で囲む・やめる', key('⌘ E', 'Ctrl E')],
  ['指摘を閉じる（書いている途中でも）', key('Esc / ⌘ Enter', 'Esc / Ctrl Enter')],
  ['指摘を消す（元に戻せます）', key('⌫', 'Backspace')],
  ['元に戻す / やり直す', key('⌘ Z / ⇧ ⌘ Z', 'Ctrl Z / Ctrl Shift Z')],
  // 設問の点
  ['いまの設問に ○ / × を付けて、まだの設問へ（減点は ○ だけ）', 'O / X'],
  ['○×・加点の設問に、取れた点を付けて、まだの設問へ', '0 〜 9'],
  // 移る
  ['次 / 前の指摘', 'J / K'],
  ['次 / 前の設問', key('N / ⇧ N', 'N / Shift N')],
  ['次 / 前の答案', key('⌥ ↓ / ⌥ ↑', 'Alt ↓ / Alt ↑')],
  // 紙
  ['前・次のページ', '[ ]'],
  ['拡大・縮小', key('⌘ ＋ / −', 'Ctrl ＋ / −')],
  ['手書きの欄を大きく出す・戻す', 'Z'],
  ['幅に合わせる', key('⌘ 0', 'Ctrl 0')],
  ['全体を表示', key('⌘ 9', 'Ctrl 9')],
  ['紙をつかんで動かす', 'Space ＋ ドラッグ'],
  // 画面
  ['赤入れを隠す / 出す', 'P'],
  ['枠を直す', 'F'],
  ['選んだ枠を動かす / 大きく動かす', key('矢印 / ⇧ 矢印', '矢印 / Shift 矢印')],
  ['答案の一覧を開く・閉じる', key('⌘ B', 'Ctrl B')],
  ['この一覧', '?'],
];

export function HelpModal() {
  const setModal = useStudio((s) => s.setModal);
  return (
    <Dialog title="キーの一覧" onClose={() => setModal(null)}>
      <p className="t3-small is-lines t3-muted px-4 pb-2.5">語をなぞる → 点 → 文を書く → 次をなぞる</p>
      <Box>
        {ROWS.map(([text, keys]) => (
          <BoxRow key={text} className="is-key">
            <span className="min-w-0 flex-1">{text}</span>
            <span className="t3-small t3-muted shrink-0">{keys}</span>
          </BoxRow>
        ))}
      </Box>
    </Dialog>
  );
}
