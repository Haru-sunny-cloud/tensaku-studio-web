#!/usr/bin/env python3
"""書き込み位置を求める（工程7・段階2 項目5。段階1-1 の試し `道具/試し/位置を求める（D-381 で控えへ）.py`・`重ね書き.py` の方法 d を上げた・D-014）。

赤入れ.json の指摘の「対象」（確定した読み取りの欄・行・字）を、原本の上の下線の区間（行ごと）にする。
- 行の上下は `行の位置.json`（確認画面と同じ・求め直さない）。
- 横の位置: macOS の文字認識（`道具/部品/vision_ocr`。Mac の中で動き外へ送らない）で行の字の位置を出し、確定した文字と突き合わせる（方法 c）。
  語句の端の近くにある「筆跡のない縦の隙間」を候補にし、切り出して読み直した結果が語句といちばん合う端を選ぶ（方法 d）。
- 検査（境界）: 選んだ範囲を読み直し、語句の最初と最後の字が端にあるか（欠け・はみ出しが1字以内）。行をまたぐ語句は行ごと。
- 下線の高さ: 区間の手書きの下端（列ごとの下端の80%点）のすぐ下。罫線より下には出さない。
fitz だけ（PIL は使わない）。

入力（答案フォルダ）: 読み取り.json・行の位置.json・赤入れ.json・原本（読み取りの 原本.ファイル）
      下線の直し.json（あれば・D-265）: 本人が確認画面の /下線 で、下線の疑い（行の外まで伸びた）を見て、そのままか筆跡の塊の番号で選んだ物。
      同じ行では AI の 塊で下線 より先に使い、同じ検査（ほかの欄の枠の中・ない番号）をし、ほかの指摘の下線と重なれば止める。AI は書かない。
      下線を下げる.json（あれば・A-10・D-094）: AI が 作業/位置_p<n>.png を見て「下線が対象の語句の外にある」と決めた指摘だけを
      `{"下げる": [{"指摘ID": "...", "方法": "行のかぎ括弧", "理由": "..."}]}` で書く。その指摘は下線を引かず、組版が
      対象の行だけの横にかぎ括弧を描く（位置.json の `下げた`・区間は空・元の区間は `元の区間` に残す）。
出力: 位置.json（指摘ごとの区間）と 作業/位置_p<n>.png（下線の位置を原本に重ねた画像。AI が自分で見る）

使い方: python3 道具/書き込み位置を求める.py <答案フォルダ>
        python3 道具/書き込み位置を求める.py --試す   作り話の用紙で境界が合格し、読み取りの字が違うと不合格になることを確かめる
"""
import difflib
import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import fitz

ここ = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("材料", ここ / "道具" / "読み取りの材料を作る.py")
材料 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(材料)
sys.path.insert(0, str(ここ / "道具"))
import 赤入れ部品 as 部品  # noqa: E402  回転の印のあるページ（D-140）
import 読めない字  # noqa: E402
文字認識 = ここ / "道具" / "部品" / "vision_ocr"   # D-381: 運用の部品（Mac の文字認識・外へ送らない）。作り直し: swiftc -O -o 道具/部品/vision_ocr 道具/部品/vision_ocr.swift
文字認識なしで進める = False   # D-381: --試す の中で旗を立てたときだけ True にしてよい。ふだんは文字認識がなければ止まる（黙って質を落とさない）


def 文字認識がある() -> bool:
    """D-381: 文字認識があれば True。なければ止める（--試す で 文字認識なしで進める を立てたときだけ False を返して進む）。"""
    if 文字認識.exists():
        return True
    if 文字認識なしで進める:
        return False
    raise SystemExit(f"止める: 文字認識（{文字認識}）がない。`swiftc -O -o 道具/部品/vision_ocr 道具/部品/vision_ocr.swift` で作り直してからもう一度（D-381）")
DPI = 200
GAP = 4      # 画素: 手書きの下端から下線まで
端 = 8       # 画素: 罫線そのものを筆跡に数えない幅
語の切れ目の点 = 5   # 画素: 読めない英文の行で語の切れ目を数えるとき、これ以下の小さな点は筆跡に数えない（不具合メモ 30 の続き）
小さな尾 = 20  # 画素: よく読めた行の右の端で、上の行の字の尾として数えない小さなかたまり（今週の不具合メモ 32）
行全体の右のごみを除く = True   # 行の全部を引いた指摘の下線で、字の終わりより右の離れたごみ・上の行の尾を数えない（D-147・ハイパー英作文の不具合メモ 1）
隣の重なりを詰める = True   # 同じ行で順に並ぶ2つの区間の下線が重なれば、読み直して前の右か後の左を詰める（D-161）
詰める重なり = 0.0015   # ページ割合（約 1pt）: これより小さい重なりは詰めない（組版が間で切る・詰めると読み直しが揺れて境界だけ不合格になった）
行末までの右のごみを除く = True   # 行の途中から行の終わりまでを引いた下線も、右は 行全体の左右 の右で止める（D-161・ハイパー長文の不具合メモ 4）
ごみのかたまりの間 = 0.25   # 行の帯の高さの割合: これより狭い隙間の列のかたまりは1つのかたまり（語の中・語と句点）とみる
離れたごみの間 = 0.5     # 行の帯の高さの割合: 前のかたまりからこれ以上離れ、墨が 離れたごみの墨 より少ないかたまりはごみ
離れたごみの墨 = 60      # 画素: これ以上の墨のかたまり（上の行の尾でない）を字とみる
離れたごみの後ろの墨 = 100   # 画素: 最後の字のかたまりより右の墨の合わせた量がこれより少なく、帯の高さの半分以上離れていればごみ


def SHA(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class 行の絵:
    """1行（上下の罫線の間）を 200dpi の灰色の画素で持つ。座標はページの割合と画素を行き来する。"""
    def __init__(self, page: fitz.Page, 枠, 行, 左=None, 右=None):
        """左: 切り抜きの左（ページ割合）。ふつうは 枠の左 − 0.01。行の頭の字が枠の左の外に書かれた行だけ、行の絵を作る が広げる。
        右: 切り抜きの右（ページ割合）。ふつうは 枠の右 ＋ 0.01。行の終わりの印刷（【 】の指示・D-249）のある行だけ、印刷の左の手前。"""
        self.W, self.H = page.rect.width, page.rect.height
        self.上, self.下 = 行["上"], 行["下"]
        x0, x1 = (枠[0] - 0.01 if 左 is None else 左), (枠[2] + 0.01 if 右 is None else 右)
        self.左の限り = 枠[0] if 左 is None else 左   # 下線をこれより左へ出さない（ふつうは欄の枠の左・A-2）
        top = min(材料.線のy(self.上, x0), 材料.線のy(self.上, x1))
        bot = max(材料.線のy(self.下, x0), 材料.線のy(self.下, x1))
        h = bot - top
        self.box = [max(0, x0), max(0, top - 0.2 * h), min(1, x1), min(1, bot + 0.05 * h)]
        clip = fitz.Rect(self.box[0] * self.W, self.box[1] * self.H, self.box[2] * self.W, self.box[3] * self.H)
        self.pix = page.get_pixmap(dpi=DPI, clip=clip, colorspace=fitz.csGRAY)
        self.w, self.h, self.s = self.pix.width, self.pix.height, self.pix.samples
        self.枠 = 枠
        self._縦線 = None

    def px(self, x, y):
        return self.s[y * self.w + x]

    def fx(self, X):   # 画素 → ページ割合（横）
        return self.box[0] + X / self.w * (self.box[2] - self.box[0])

    def X(self, fx):   # ページ割合 → 画素（横）
        return int(round((fx - self.box[0]) / (self.box[2] - self.box[0]) * self.w))

    def Y(self, fy):
        return int(round((fy - self.box[1]) / (self.box[3] - self.box[1]) * self.h))

    def 縦の範囲(self, X):
        """その列で、上の罫線と下の罫線の間（罫線そのものは除く）の画素の y。"""
        fx = self.fx(X)
        return max(0, self.Y(材料.線のy(self.上, fx)) + 端), min(self.h, self.Y(材料.線のy(self.下, fx)) - 端 // 2)

    def 黒い列(self, X) -> bool:
        """筆跡のある列。行の高さの9割以上が黒い列は印刷の縦線（得点欄の枠など）として数えない
        （A-2: 行末の字が得点欄のきわまで書かれ、下線が枠まで伸びた）。
        欄の枠の左右の際で、少し傾いて2〜3列に分かれた印刷の縦線も数えない（今週の不具合メモ 32）。"""
        y0, y1 = self.縦の範囲(X)
        n = sum(1 for y in range(y0, y1) if self.px(X, y) < 128)
        return 0 < n < 0.9 * max(1, y1 - y0) and X not in self.傾いた縦線()

    def 傾いた縦線(self) -> set:
        """欄の枠の左右の端から 0.012（ページの割合）の内の列で、となりの3列までを合わせると行の高さの9割以上が黒い所（印刷の縦線が
        少し傾いて列ごとには9割に届かない・今週の不具合メモ 32: 短い行の右の得点欄の線を筆跡に数え、下線が行の右端まで伸びた）。
        手書きの字は罫線の際から際まで続かないので、際の帯の中だけ見る。"""
        if self._縦線 is None:
            self._縦線 = set()
            際 = [X for X in range(self.w) if min(abs(self.fx(X) - self.枠[0]), abs(self.fx(X) - self.枠[2])) <= 0.012]
            黒 = {}
            for X in 際:
                y0, y1 = self.縦の範囲(X)
                黒[X] = ({y for y in range(y0, y1) if self.px(X, y) < 128}, y1 - y0)
            for X in 際:
                for a in range(X - 2, X + 1):
                    窓 = [k for k in range(a, a + 3) if k in 黒]
                    if len(窓) < 2 or not 黒[X][0]:
                        continue
                    高さ = max(黒[k][1] for k in 窓)
                    if len(set().union(*(黒[k][0] for k in 窓))) >= 0.9 * max(1, 高さ):
                        self._縦線.update(k for k in 窓 if 黒[k][0])
                        break
        return self._縦線

    上の行を除く = False   # 字の位置 が「読めない行」で True にする（不具合メモ 30）

    def 上の行の筆跡(self, cols: list, 小さい物だけ: bool = False) -> set:
        """上の行の字の下のはみ出し（g・y・f の尾）が、この行の帯の上から垂れているだけの列のかたまり（不具合メモ 30）。
        黒い列の続くかたまりで、筆跡が帯の上の端（罫線の際）に触れ、帯の真ん中より下へ来ない物。
        この行の字につながっていれば真ん中より下まで来るので除かれない（今までどおり）。"""
        除く, run = set(), []
        def 見る(run):
            上 = 下 = None
            数 = 0
            for X in run:
                y0, y1 = self.縦の範囲(X)
                ys = [y for y in range(y0, y1) if self.px(X, y) < 128]
                数 += len(ys)
                a, b = (min(ys) - y0) / max(1, y1 - y0), (max(ys) - y0) / max(1, y1 - y0)
                上 = a if 上 is None else min(上, a)
                下 = b if 下 is None else max(下, b)
            if 上 is not None and 上 <= 0.05 and 下 < 0.5 and (not 小さい物だけ or 数 <= 小さな尾):
                除く.update(run)
        for X in cols:
            if run and X != run[-1] + 1:
                見る(run)
                run = []
            run.append(X)
        if run:
            見る(run)
        return 除く

    def 筆跡の左右(self):
        cols = [X for X in range(self.w) if self.黒い列(X)]
        if self.上の行を除く:
            除く = self.上の行の筆跡(cols)
            cols = [X for X in cols if X not in 除く] or cols
        else:
            # よく読めた行でも、行の右の端の小さな字の尾（上の行の点・はね）は数えない（今週の不具合メモ 32: 短い行の右端が
            # 上の行の尾の点まで伸びた）。右の端から内へ、尾のかたまりが続くあいだだけ除く。左の端は今までどおり
            # （左の端を除くと、了承済みの答案の行の頭の下線が動いた）。
            除く = self.上の行の筆跡(cols, 小さい物だけ=True)
            while len(cols) > 1 and cols[-1] in 除く:
                cols.pop()
        # 切り抜きの左の端に接した小さなかたまり（罫線の端の切れ端。3画素まで）が、ほかの筆跡から大きく離れていれば数えない。
        # 右の端は削らない（行の終わりの句点などの小さな字を落とし、端の候補が空になって落ちた・A-3 の答案05）（A-12 予行演習の5講座目・D-105: 下線の上の記号1字は文字認識が読めず、区間が筆跡の左右そのものになり、
        # 下線が欄の左の端から記号まで伸びた）
        if len(cols) > 4 and cols[0] == 0:
            k = next((i for i in range(1, len(cols)) if cols[i] - cols[i - 1] > 1), None)
            if k is not None and k <= 3 and cols[k] - cols[k - 1] > 30:
                cols = cols[k:]
        return (cols[0], cols[-1] + 1) if cols else (0, self.w)

    def 行全体の左右(self):
        """行の全部を引いた指摘の下線の左右（D-147）。左は 筆跡の左右 のまま。右は、字の終わりより右にある次のかたまりを、
        右から順に数えない: 上の行の字の尾だけのかたまり（帯の上の端から真ん中より上まで・大きさは問わない）／最後の字のかたまり
        （墨 60 画素以上）から帯の高さの半分以上離れ、右の墨を全部合わせても 100 画素より少ないかたまりたち
        （ハイパー英作文の不具合メモ 1: 紙の点・得点欄の角の切れ端・上の行の g や y の尾まで下線が伸びた）。
        句点は字のすぐ右にあるので残る。いちばん左のかたまりは残す。"""
        X0, X1 = self.筆跡の左右()
        if not 行全体の右のごみを除く:
            return X0, X1
        cols = [X for X in range(X0, X1) if self.黒い列(X)]
        if not cols:
            return X0, X1
        帯 = max(1, self.縦の範囲(self.w // 2)[1] - self.縦の範囲(self.w // 2)[0])
        かたまり = []   # [左, 右, 墨, 上の割合, 下の割合]
        for X in cols:
            y0, y1 = self.縦の範囲(X)
            ys = [y for y in range(y0, y1) if self.px(X, y) < 128]
            上 = (min(ys) - y0) / max(1, y1 - y0) if ys else 1
            下 = (max(ys) - y0) / max(1, y1 - y0) if ys else 0
            if かたまり and X - かたまり[-1][1] - 1 < ごみのかたまりの間 * 帯:
                k = かたまり[-1]
                k[1], k[2], k[3], k[4] = X, k[2] + len(ys), min(k[3], 上), max(k[4], 下)
            else:
                かたまり.append([X, X, len(ys), 上, 下])
        def 尾(k):
            return k[3] <= 0.05 and k[4] < 0.5
        while len(かたまり) > 1 and 尾(かたまり[-1]):   # 上の行の字の尾だけのかたまり（大きさは問わない）
            かたまり.pop()
        主 = max((i for i, k in enumerate(かたまり) if k[2] >= 離れたごみの墨 and not 尾(k)), default=None)
        if 主 is not None and 主 < len(かたまり) - 1:
            後ろ = [k for k in かたまり[主 + 1:] if not 尾(k)]
            間 = 後ろ[0][0] - かたまり[主][1] - 1
            if 間 >= 離れたごみの間 * 帯 and sum(k[2] for k in 後ろ) < 離れたごみの後ろの墨:
                del かたまり[主 + 1:]
        return X0, min(X1, かたまり[-1][1] + 1)


左へ見る幅 = 0.04   # ページ割合: 行の頭の字が枠の左の外にあるか見るとき、切り抜きの左からさらに左へ見る幅（今週の不具合メモ 39）
罫線の外の余り = 0.005   # ページ割合: 広げるとき、下の罫線の左の端からさらに左へ取る分（字の頭が罫線の端から少し出る）


def 罫線の左の端(絵: 行の絵, fx: float):
    """下の罫線を fx（ページ割合）から左へたどり、途切れる所（2画素を超える切れ目の手前）の x（ページ割合）。fx に罫線がなければ None。"""
    def ある(X):
        yc = 絵.Y(材料.線のy(絵.下, 絵.fx(X)))
        return any(0 <= y < 絵.h and 絵.px(X, y) < 128 for y in range(yc - 3, yc + 4))
    X = 絵.X(fx)
    if not 0 <= X < 絵.w or not ある(X):
        return None
    左端, 切れ = X, 0
    while X > 0 and 切れ <= 2:
        X -= 1
        if ある(X):
            左端, 切れ = X, 0
        else:
            切れ += 1
    return 絵.fx(左端)


def 行の絵を作る(page: fitz.Page, 枠, 行) -> 行の絵:
    """ふつうは 行の絵(page, 枠, 行)。その行の下の罫線が切り抜きの左（枠の左 − 0.01）より左まで続き、その罫線の上（切り抜きの外）に
    筆跡があるときだけ、切り抜きの左を罫線の左の端（の少し外）まで広げる（今週の不具合メモ 39: 答案07 の 5-(1) の2行目・3行目は
    印刷の罫線が1行目より左から始まり、生徒は罫線の頭から書いた。読み取りの欄の枠の左は1行目に合わせた幅で、行の頭の字が
    切り抜きで途中から切れて文字認識が読めず、下線も枠の左で切られて2字目から始まった）。
    印刷の設問番号の四角や「問5」が切り抜きの左にかかる行は多いが、それらは罫線の始まりより左にあるので広げない
    （読み取りのある 568 行のうち、広げるのは答案07 の 5-(1) の3行だけ）。頭の字が切り抜きより完全に左にあり、切り抜きの端に
    隙間がある行も、罫線の上に筆跡があれば広げる。"""
    絵 = 行の絵(page, 枠, 行)
    元の左 = 枠[0] - 0.01
    if 元の左 <= 0:
        return 絵
    見る = 行の絵(page, 枠, 行, 左=max(0, 元の左 - 左へ見る幅))
    端の = 罫線の左の端(見る, 元の左)
    if 端の is None or 端の >= 元の左 - 罫線の外の余り:
        return 絵
    if not any(見る.黒い列(X) for X in range(見る.X(端の), 見る.X(元の左))):
        return 絵
    return 行の絵(page, 枠, 行, 左=max(0, 端の - 罫線の外の余り))


def 行の絵を選ぶ(page: fitz.Page, e: dict, 行, li: int) -> 行の絵:
    """欄 e の li 行目の絵。行の頭に印刷の字がある行（読み取りの 行の頭の印刷・A-12 予行演習・D-096: 並べ替えの用紙の
    「英文の書き出し＋( 語群 )」）は、切り抜きと下線の左の限りを印刷の右の端から始める（印刷の字を筆跡に数えず、その下に下線を引かない）。
    ほかの行は 行の絵を作る のまま。"""
    頭 = next((x for x in e.get("行の頭の印刷", []) if x["行"] == li), None)
    # D-249: 英文の最後の行の右に刷られた【 】の指示（黄金の読解法 第3回・行の終わりの印刷）は、切り抜きの右を印刷の左の手前で終える
    # （印刷を筆跡に数えず、行の終わりまでの下線を指示の下へ伸ばさない）
    終 = next((x for x in e.get("行の終わりの印刷", []) if x["行"] == li), None) if 行の終わりの印刷を見る else None
    右 = max(e["枠"][0] + 0.02, 終["枠"][0] - 0.003) if 終 else None
    if 頭 is None:
        return 行の絵を作る(page, e["枠"], 行) if 右 is None else 行の絵(page, e["枠"], 行, 右=右)
    return 行の絵(page, e["枠"], 行, 左=min(頭["右"] + 0.003, e["枠"][2] - 0.01), 右=右)


行の終わりの印刷を見る = True   # D-249。--試す では False にして、直しを外すと右の端が印刷まで伸びることを見る


def 読む(page: fitz.Page, clip: fitz.Rect, tmp: Path) -> list[dict]:
    page.get_pixmap(dpi=DPI, clip=clip).save(tmp)
    if not 文字認識がある():   # D-381: 横の位置は文字認識なしでは出せない
        raise SystemExit("止める: 文字認識なしでは書き込み位置を求められない（D-381）")
    out = subprocess.run([str(文字認識), str(tmp)], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def 幅のない字を置く(字: list) -> list:
    """英文の空白は文字認識が位置 0 で返す（A-2）。そのままだと、空白の次の字が合わないとき区間の左端が行の頭に飛ぶ。
    幅のない字は前の字の右端と次の字の左端の間に置く。字 = [(字, x0, x1)]。"""
    字 = list(字)
    for k, (c, x0, x1) in enumerate(字):
        if x1 <= x0:
            前 = 字[k - 1][2] if k > 0 else 0
            次 = next((字[j][1] for j in range(k + 1, len(字)) if 字[j][2] > 字[j][1]), 前)
            字[k] = (c, 前, max(前, 次))
    return 字


def 頼れる対応(blocks, 字: list, 文の長さ: int, l: float, r: float) -> list:
    """文字認識と確定した文字の対応（difflib の (a, b, n)）から、位置のつじつまが合わない短い対応（2字まで）を除く（不具合メモ 25）。
    文字認識が行の一部しか読めないと、読めなかった語の1字が読めた所の同じ字に偶然対応し、その間の字の幅が 0 に押しつぶされ、
    手前の字が行の半分に引き伸ばされた（下線が対象の語句の先まで伸びた）。
    隣の対応（行の筆跡の左右も端の対応として数える）との間の字が、ふつうの字の幅（対応した字の幅の中央）の 1/4 未満にしか
    入らないか、4倍を超えて広がるなら、短いほうの対応を除く。字 = [(字, x0, x1)]（認識の字・画素）。"""
    bl = [(a, b, n) for a, b, n in blocks if n]
    幅 = sorted(字[b + k][2] - 字[b + k][1] for a, b, n in bl for k in range(n) if 字[b + k][2] > 字[b + k][1])
    if not 幅:
        return bl
    cw = 幅[len(幅) // 2]
    while True:
        端 = [(0, None, 0, l, l)] + [(a, b, n, 字[b][1], 字[b + n - 1][2]) for a, b, n in bl] + [(文の長さ, None, 0, r, r)]
        悪い = None
        for (a0, b0, n0, _, x0), (a1, b1, n1, x1, _) in zip(端, 端[1:]):
            g = a1 - (a0 + n0)
            if g <= 0:
                continue
            if x1 - x0 < 0.25 * g * cw or x1 - x0 > 4 * (g + 1) * cw:
                候補 = [(n, a, b) for a, b, n in ((a0, b0, n0), (a1, b1, n1)) if b is not None and n <= 2]
                if 候補:
                    悪い = min(候補)
                    break
        if 悪い is None:
            return bl
        bl = [x for x in bl if (x[2], x[0], x[1]) != 悪い]


def 間を埋める(文: str, pos: list, l: float, r: float) -> list:
    """対応しない字の位置: 前後の対応した字（なければ行の筆跡の左右）の間を等分。pos は (x0, x1) か None の並び（画素）。"""
    pos = list(pos)
    i = 0
    while i < len(文):
        if pos[i] is not None:
            i += 1
            continue
        j = i
        while j < len(文) and pos[j] is None:
            j += 1
        left = pos[i - 1][1] if i > 0 else l
        right = pos[j][0] if j < len(文) else r
        w = (right - left) / (j - i)
        for k in range(i, j):
            pos[k] = (left + (k - i) * w, left + (k - i + 1) * w)
        i = j
    return pos


def 語の切れ目で置く(絵: 行の絵, 文: str, l: int, r: int):
    """読めない英文の行（不具合メモ 30 の続き）: 筆跡の左右の間の黒い列のかたまりの切れ目のうち、広い順に「語の数 − 1」個を
    語の境とし、語ごとにその中で字を等分する（空白は語の間の切れ目に置く）。選んだ切れ目のいちばん狭い物が、選ばなかった
    切れ目のいちばん広い物の 1.5 倍に届かなければ（語の境がはっきりしない）None。小さな点（語の切れ目の点 画素以下のかたまり）は切れ目に数える。
    D-079 でやめた「いちばん広い切れ目で分ける」形と違い、語の数だけ切れ目がはっきり見える英文の行だけに使う。"""
    import re
    語 = [(m.start(), m.end()) for m in re.finditer(r"\S+", 文)]
    if len(語) < 2:
        return None
    除く = 絵.上の行の筆跡([X for X in range(絵.w) if 絵.黒い列(X)]) if 絵.上の行を除く else set()
    runs = []
    for X in range(l, r):
        if not 絵.黒い列(X) or X in 除く:
            continue
        y0, y1 = 絵.縦の範囲(X)
        n = sum(1 for y in range(y0, y1) if 絵.px(X, y) < 128)
        if runs and X == runs[-1][1]:
            runs[-1][1], runs[-1][2] = X + 1, runs[-1][2] + n
        else:
            runs.append([X, X + 1, n])
    runs = [x for x in runs if x[2] > 語の切れ目の点]
    if len(runs) < len(語):
        return None
    間 = sorted(((runs[k + 1][0] - runs[k][1], k) for k in range(len(runs) - 1)), reverse=True)
    要る = len(語) - 1
    選ぶ, 残り = 間[:要る], 間[要る:]
    if 残り and 選ぶ[-1][0] < 1.5 * 残り[0][0]:
        return None
    境 = sorted(k for _, k in 選ぶ)
    塊 = []
    頭 = 0
    for k in 境 + [len(runs) - 1]:
        塊.append((runs[頭][0], runs[k][1]))
        頭 = k + 1
    # 語の幅が字の数に見合わなければ使わない（答案04: 終わりの「.」だけ離れて書かれ、続けて書いた2語が1つの塊になった）
    cw = sum(x1 - x0 for x0, x1 in 塊) / sum(b - a for a, b in 語)
    if any(not 0.35 * cw <= (x1 - x0) / (b - a) <= 3.0 * cw for (a, b), (x0, x1) in zip(語, 塊)):
        return None
    pos = [None] * len(文)
    for (a, b), (x0, x1) in zip(語, 塊):
        w = (x1 - x0) / (b - a)
        for i in range(a, b):
            pos[i] = (x0 + (i - a) * w, x0 + (i - a + 1) * w)
    return 間を埋める(文, pos, l, r)


def 字の位置(page, 絵: 行の絵, 文: str, tmp: Path):
    """方法 c: 行を文字認識で読み、確定した文字の1字ごとの位置（画素）を出す。対応しない字は前後の間を等分。
    行の半分も対応しないときだけ（不具合メモ 25）、つじつまの合わない短い対応を使わない（よく読めた行は今までと同じ位置）。"""
    clip = fitz.Rect(絵.box[0] * 絵.W, 絵.box[1] * 絵.H, 絵.box[2] * 絵.W, 絵.box[3] * 絵.H)
    res = 読む(page, clip, tmp)
    字 = []
    for o in sorted(res, key=lambda o: min([c["x0"] for c in o["chars"]] or [0])):
        字 += [(c["c"], c["x0"] * 絵.w, c["x1"] * 絵.w) for c in o["chars"]]
    字 = 幅のない字を置く(字)
    認識 = "".join(c[0] for c in 字)
    blocks = [x for x in difflib.SequenceMatcher(None, 文, 認識, autojunk=False).get_matching_blocks() if x[2]]
    読めない = sum(n for a, b, n in blocks) * 2 < len(文)
    # 読めない行は、上の行の字の尾を行の筆跡の左右に数えない（不具合メモ 30。端を選ぶ・行全体の区間も同じ左右を使う）
    絵.上の行を除く = 読めない
    l, r = 絵.筆跡の左右()
    pos = [None] * len(文)
    for a, b, n in (頼れる対応(blocks, 字, len(文), l, r) if 読めない else blocks):
        for k in range(n):
            pos[a + k] = (字[b + k][1], 字[b + k][2])
    対応した位置 = {i for i, p in enumerate(pos) if p is not None}
    pos = 間を埋める(文, pos, l, r)
    info = {"認識": 認識, "対応した字": len(対応した位置), "字数": len(文), "読めない行": 読めない, "対応した位置": 対応した位置}
    if 読めない:   # 読めない英文の行は、語の境がはっきり見えれば語の切れ目で置く（不具合メモ 30 の続き）
        語で = 語の切れ目で置く(絵, 文, l, r)
        if 語で is not None:
            pos, info["語の切れ目で置いた"] = 語で, True
    return pos, info


def 隙間(絵: 行の絵) -> list[float]:
    cands, run = [], []
    for X in range(絵.w):
        if not 絵.黒い列(X):
            run.append(X)
        elif run:
            cands.append((run[0] + run[-1]) / 2)
            run = []
    if run:
        cands.append((run[0] + run[-1]) / 2)
    return cands


終わりのない始めを選び直す = True   # D-197。--試す では False にして、直しを外すと落ちることを見る
空きの区間を見る = True   # D-188 追い（本人 2026-11-28）: 行の中の空き（全角の空白だけの対象）は筆跡のない列のいちばん長い続きに引く


def 空きの区間(絵, 文: str, pos: list, s: int, e: int):
    """行の中の空き（対象 文[s:e] が空白だけ・生徒が語を書かずに空けた所。訳の抜けの指摘はここを指す）の区間（画素）。
    文字認識は空白を字にせず、空きの次の字の箱を空きの頭まで広げて返すことがある（slow reading 答案01: 「が」1字が 94 画素・
    ほかの字は 25 画素ほど）。そのままでは空白の字に幅が残らず、下線が空きの左の端の 1 字分ほどになった。
    前の字の真ん中から次の字の箱の右までで、筆跡のない列のいちばん長い続きを空きとする。字のある対象・行の頭か終わりの空き・
    筆跡のない列がない・切り替えが切れている、なら None（今までの求め方）。"""
    if not 空きの区間を見る or pos is None or 文[s:e].strip() or s <= 0 or e >= len(pos):
        return None
    a, b = int((pos[s - 1][0] + pos[s - 1][1]) / 2), int(pos[e][1])
    最良, 頭 = None, None
    for X in range(a, b + 1):
        白 = X < b and not 絵.黒い列(X)
        if 白 and 頭 is None:
            頭 = X
        elif not 白 and 頭 is not None:
            if 最良 is None or X - 頭 > 最良[1] - 最良[0]:
                最良 = (頭, X)
            頭 = None
    return 最良


def 空きの高さの区間(pos: list, s: int, e: int):
    """空きの下線の高さを測る横の範囲: 前の字の左から次の字の右まで（空きには筆跡がなく、空きだけで測ると下線が罫線から浮いた・
    slow reading 答案01 の 1-4）。"""
    return pos[s - 1][0], pos[e][1]


def 読み直す(page, 絵, X0, X1, tmp) -> str:
    X0, X1 = max(0, X0), min(絵.w, X1)
    if X1 - X0 < 4:
        return ""
    clip = fitz.Rect(絵.fx(X0) * 絵.W, 絵.box[1] * 絵.H, 絵.fx(X1) * 絵.W, 絵.box[3] * 絵.H)
    res = 読む(page, clip, tmp)
    return "".join(o["text"] for o in sorted(res, key=lambda o: min([c["x0"] for c in o["chars"]] or [0])))


def 英数(t: str) -> str:
    import re
    import unicodedata
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKC", t).lower())


def 似ている(a, b):
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def 境界(target, got, tol=1):
    """語句の最初と最後の字が読み直しの端にあるか（欠け・はみ出し tol 字まで）。
    英字は大文字・小文字を区別しない（手書きの T/t・Y/y の読み違い）。3字以上の語句は、字の半分以上が合うことも求める
    （A-2: 英字は種類が少なく、1語ずらした所の離れた2字が偶然合って端の検査だけ通った）。"""
    target, got = target.casefold(), got.casefold()
    blocks = [b for b in difflib.SequenceMatcher(None, target, got, autojunk=False).get_matching_blocks() if b.size]
    if not blocks:
        return {"先頭欠け": len(target), "末尾欠け": len(target), "前はみ出し": len(got), "後はみ出し": 0, "合格": False}
    f, l = blocks[0], blocks[-1]
    r = {"先頭欠け": f.a, "末尾欠け": len(target) - (l.a + l.size), "前はみ出し": f.b, "後はみ出し": len(got) - (l.b + l.size)}
    r["合った字"] = sum(b.size for b in blocks)
    r["合格"] = all(r[k] <= tol for k in ("先頭欠け", "末尾欠け", "前はみ出し", "後はみ出し")) and \
        (len(target) < 3 or r["合った字"] * 2 >= len(target))
    return r


def 端を選ぶ(page, 絵, 文, s, e, pos, tmp, 比べ=None, 対応=frozenset()):
    """方法 d。行の端（s=0 や e=行末）は筆跡の左端・右端をそのまま使う。
    比べ: 語句と読み直しをそろえてから比べる（カッコの欄は英字と数字だけ・A-11）。
    対応: 行全体の文字認識が確定した字と対応した字の番号（今週の不具合メモ 37）。対象の端の字や、その外の隣の字が対応していれば、
    端の候補はその字の真ん中を越えない（切り出しの読み直しは短いと揺れ、隣の字を1字含んだ読みのほうが似て見えることがあった。
    漢字かなの行で下線が1字前から始まる・最後の字に届かない）。
    外の隣の字が対応していない（読めない行など）ときは、選んだ始めの読み直しに前の字がはみ出していれば、右の隙間へ進めて
    はみ出しが減り、先頭の字が欠けない所を使う。"""
    比べ = 比べ or (lambda t: t)
    似 = lambda a, b: 似ている(比べ(a), 比べ(b))   # noqa: E731
    target = 文[s:e]
    cw = (pos[-1][1] - pos[0][0]) / max(1, len(文))
    l, r = 絵.筆跡の左右()
    xs0 = l if s == 0 else pos[s][0]
    xe0 = r if e == len(文) else pos[e - 1][1]
    # D-161（ハイパー長文の不具合メモ 4）: 行の途中から行の終わりまでの区間も、右は字の終わりより右の離れたごみ・上の行の尾・
    # 得点欄の角を数えない（行の全部の区間と同じ 行全体の左右 の右）。文字認識が対応した最後の字の右より左へは行かない。
    # 始めを選ぶ読み直しの右端（wide）は今までどおり r（動くのは右の端だけ）。始め以下になれば r に戻す
    元のr = None
    if e == len(文) and s > 0 and 行末までの右のごみを除く:
        R = 絵.行全体の左右()[1]
        if e - 1 in 対応:
            R = max(R, pos[e - 1][1])
        if R < r:
            元のr, xe0 = r, R
    中 = lambda i: (pos[i][0] + pos[i][1]) / 2   # noqa: E731
    # 外の隣が空白なら、空白を飛ばしてその先の字の真ん中を境にする（英文の空白は文字認識が幅 0 で返し、語の間の隙間の
    # 本当の真ん中が隣の語の字の箱の中に入ることがある・答案10 の印刷の英文）
    前 = next((i for i in range(s - 1, -1, -1) if not 文[i].isspace()), None)
    後 = next((i for i in range(e, len(文)) if not 文[i].isspace()), None)
    sの下 = 中(前) if s > 0 and 前 is not None and 前 in 対応 else -1e9
    sの上 = 中(s) if s in 対応 else 1e9
    eの下 = 中(e - 1) if e - 1 in 対応 else -1e9
    eの上 = 中(後) if e < len(文) and 後 is not None and 後 in 対応 else 1e9
    cands = 隙間(絵)
    starts = [xs0] if s == 0 else sorted({c for c in cands if xs0 - 1.5 * cw <= c <= xs0 + 1.0 * cw} | {xs0})
    ends = [xe0] if e == len(文) else sorted({c for c in cands if xe0 - 1.0 * cw <= c <= xe0 + 1.5 * cw} | {xe0})
    wide = max(ends) if 元のr is None else 元のr   # 始めを比べる読み直しの右端は今までどおり（端の字の真ん中で候補を絞っても、範囲の中の選び方は変えない）
    starts = [x for x in starts if x == xs0 or sの下 <= x <= sの上]
    ends = [x for x in ends if x == xe0 or eの下 <= x <= eの上]
    best_s = max(starts, key=lambda x: (似(target, 読み直す(page, 絵, int(x), int(wide), tmp)), -abs(x - xs0)))
    if 元のr is not None and xe0 <= best_s:
        ends = [元のr]
    tried = [(x, 読み直す(page, 絵, int(best_s), int(x), tmp)) for x in ends if x > best_s]
    if not tried and 終わりのない始めを選び直す:
        # D-197（ハイレベル英作文part2 の不具合メモ 1）: 文字認識の位置の見積もりが縮み、選んだ始めがどの終わりの候補より右になると
        # tried が空で落ちていた。終わりの候補より左の始めから選び直す。それもなければ読みを空にして返す（境界が不合格になり、06 で画像を見て決める）
        starts2 = [x for x in starts if x < max(ends)]
        if starts2:
            best_s = max(starts2, key=lambda x: (似(target, 読み直す(page, 絵, int(x), int(wide), tmp)), -abs(x - xs0)))
            tried = [(x, 読み直す(page, 絵, int(best_s), int(x), tmp)) for x in ends if x > best_s]
        if not tried:
            return best_s, max(max(ends), best_s + cw), ""
    best_e, got = max(tried, key=lambda t: (似(target, t[1]), -abs(t[0] - xe0)))
    if s > 0 and s - 1 not in 対応 and got.strip():
        b = 境界(比べ(target), 比べ(got))
        for c in [c for c in cands if best_s < c <= best_s + 1.5 * cw and c < best_e]:
            if b["前はみ出し"] < 1:
                break
            g2 = 読み直す(page, 絵, int(c), int(best_e), tmp)
            b2 = 境界(比べ(target), 比べ(g2))
            if g2.strip() and b2["前はみ出し"] < b["前はみ出し"] and b2["先頭欠け"] == 0:
                best_s, got, b = c, g2, b2
    return best_s, best_e, got


破線のマスも見る = True   # D-207。--試す では False にして、直しを外すとマスが1つになることを見る


def 破線で分ける(絵: 行の絵, 線: list) -> list:
    """左右の端の実線2本の間の縦線が破線のマス目（D-207・D-205 の 破線の縦線 と同じ用紙）: 間を n 等分した所のどれか（前後2〜3画素）に
    行の高さの3割以上が黒い列がある数 n がただ1つに決まるとき、その n 等分の線を返す（マスの幅は行の高さの 0.55〜1.6 倍）。決まらなければ元の線。"""
    L, R = 線
    y0, y1 = 絵.縦の範囲(絵.w // 2)
    H = max(1, y1 - y0)
    def 濃さ(X):
        a, b = 絵.縦の範囲(X)
        return sum(1 for y in range(a, b) if 絵.px(X, y) < 128) / max(1, b - a)
    黒 = [濃さ(X) for X in range(絵.w)]
    合う = []
    for n in range(3, 41):
        w = (R - L) / n
        if 0.55 * H <= w <= 1.6 * H:
            v = [max(黒[max(0, int(L + i * w) - 2):int(L + i * w) + 4]) >= 0.3 for i in range(1, n)]
            if sum(v) >= 0.9 * len(v):
                合う.append(n)
    if len(合う) != 1:
        return 線
    n = 合う[0]
    return [L + i * (R - L) / n for i in range(n + 1)]


def マス(絵: 行の絵) -> list[tuple[int, int]]:
    """マス目の行（不具合メモ 2）: 行の高さの9割以上が黒い列（マスの縦線）を境に、マスの左右（画素）を並べる。"""
    縦 = []
    for X in range(絵.w):
        y0, y1 = 絵.縦の範囲(X)
        if y1 > y0 and sum(1 for y in range(y0, y1) if 絵.px(X, y) < 128) >= 0.9 * (y1 - y0):
            if 縦 and X - 縦[-1][-1] <= 2:
                縦[-1].append(X)
            else:
                縦.append([X])
    線 = [(g[0] + g[-1]) / 2 for g in 縦]
    if len(線) < 2:
        return []
    if len(線) == 2 and 破線のマスも見る:
        線 = 破線で分ける(絵, 線)
    間 = sorted(b - a for a, b in zip(線, 線[1:]))
    幅 = 間[len(間) // 2]
    def 濃さ(X):
        y0, y1 = 絵.縦の範囲(X)
        return sum(1 for y in range(y0, y1) if 絵.px(X, y) < 128) / max(1, y1 - y0)
    # 両端の縦線が薄くて見つからないとき（答案05）: 1マス先の近く（±2割）に6割以上黒い列があれば、その列を端にする
    for 向き in (-1, 1):
        while True:
            端の列 = 線[0] if 向き < 0 else 線[-1]
            候補 = [X for X in range(int(端の列 + 向き * 0.8 * 幅), int(端の列 + 向き * 1.2 * 幅), 向き) if 0 <= X < 絵.w]
            濃い = [X for X in 候補 if 濃さ(X) >= 0.6]
            if not 濃い:
                break
            X = max(濃い, key=濃さ)
            線 = [X] + 線 if 向き < 0 else 線 + [X]
    out, 今 = [], 線[0]
    for x in 線[1:]:   # 縦線が途切れて見つからないマスは、間隔で等分する（答案05 の薄い線）
        k = round((x - 今) / 幅)
        if k == 0:
            continue
        out += [(今 + j * (x - 今) / k, 今 + (j + 1) * (x - 今) / k) for j in range(k)]
        今 = x
    return [(int(a) + 2, int(b) - 1) for a, b in out]


中の下限 = 1    # マスの中の筆跡（画素）: 読み取りの字のマスはこれ以上（マスの下の隅の小さな「、」は 2 ほどしか数えられない）
外の下限 = 20   # 読み取りの字より後ろのマス: これ以上なら字があると見る（小さな点・はね 10 ほどは字にしない）


def マスの墨(絵: 行の絵, ms) -> list[int]:
    """マスごとの筆跡の画素（マスの縁の2画素と罫線は数えない）。"""
    out = []
    for a, b in ms:
        n = 0
        for X in range(a + 2, b - 2):
            y0, y1 = 絵.縦の範囲(X)
            n += sum(1 for y in range(y0, y1) if 絵.px(X, y) < 128)
        out.append(n)
    return out


def マスで求める(絵: 行の絵, 文: str, s: int, e: int):
    """マス目の欄は1マス＝1字なので、字の位置はマスの位置（文字認識は使わない・不具合メモ 2）。
    検査: 行の頭から読み取りの字数のマスに筆跡があり、その後ろのマスに字がない（マスと字が1つずつ対応する）。"""
    ms = マス(絵)
    墨 = マスの墨(絵, ms)
    n = len(文)
    合 = len(ms) >= n and all(x >= 中の下限 for x in 墨[:n]) and not any(x >= 外の下限 for x in 墨[n:])
    r = {"マス目": True, "マスの数": len(ms), "字のあるマス": sum(x >= 中の下限 for x in 墨), "字数": n, "合格": 合}
    if not 合 or e > len(ms):
        return 0, 絵.w, r
    return ms[s][0], ms[e - 1][1], r


def 下線の高さ(絵: 行の絵, X0, X1) -> float:
    """区間の手書きの下端の80%点のすぐ下（ページ割合の y の、下の罫線からの差。負＝罫線より上）。罫線より下には出さない。"""
    bottoms = []
    除く = 絵.上の行の筆跡([X for X in range(絵.w) if 絵.黒い列(X)]) if 絵.上の行を除く else set()   # 不具合メモ 30
    for X in range(int(X0), int(X1)):
        if X in 除く:
            continue
        y0, y1 = 絵.縦の範囲(X)
        ys = [y for y in range(y0, y1) if 絵.px(X, y) < 128]
        if ys:
            fx = 絵.fx(X)
            bottoms.append(max(ys) - 絵.Y(材料.線のy(絵.下, fx)))
    if not bottoms:
        return -0.004
    bottoms.sort()
    b = bottoms[int(len(bottoms) * 0.8)]
    px_to_frac = (絵.box[3] - 絵.box[1]) / 絵.h
    return min(b + GAP, -1) * px_to_frac


def 字数の最後の字(e: dict):
    """字数の指摘（D-114）の置き場: 欄の字のある最後の行の、空白でない最後の字 (行, 字)。字がなければ None。"""
    for li in range(len(e["行"]) - 1, -1, -1):
        行 = e["行"][li]
        for c in range(len(行) - 1, -1, -1):
            if not 行[c].isspace():
                return li, c
    return None


def 区間に分ける(対象: dict, 行: list[str]):
    (行0, 字0), (行1, 字1) = 対象["始め"], 対象["終わり"]
    out = []
    for li in range(行0, 行1 + 1):
        s = 字0 if li == 行0 else 0
        e = 字1 if li == 行1 else len(行[li])
        if s < e:
            out.append((li, s, e))
    return out


塊で引く = True   # D-213。--試す では False にして、直しを外すと塊の下線が引かれないことを見る
下げる方法 = ("行のかぎ括弧", "塊で下線")


def 塊の絵(page, e, 行, li) -> "行の絵":
    """塊を選ぶ行の絵。行の終わりが欄の枠の右の外へ出た字（得点欄の上など）も入るように、右へ広げる（ページの 0.12・紙の右の余白まで）。"""
    元 = 行の絵を選ぶ(page, e, 行, li)
    枠 = list(e["枠"])
    枠[2] = min(0.965, 枠[2] + 0.12)
    return 行の絵(page, 枠, 行, 左=元.左の限り if 元.左の限り < e["枠"][0] else None)


def 塊たち(絵) -> list[tuple[int, int]]:
    """行の筆跡の塊（黒い列の続き。3画素までの切れ目はつなぐ・ごみの 3 画素未満は捨てる・上の行から垂れた尾だけの列は除く）の左右（画素）。番号は左から 1。"""
    列 = [X for X in range(絵.w) if 絵.黒い列(X)]
    除く = 絵.上の行の筆跡(列)
    out = []
    for X in 列:
        if X in 除く:
            continue
        if out and X - out[-1][1] <= 3:
            out[-1][1] = X
        else:
            out.append([X, X])
    def 黒(a, b):
        return sum(1 for X in range(a, b + 1) for y in range(*絵.縦の範囲(X)) if 絵.px(X, y) < 128)
    return [(a, b) for a, b in out if 黒(a, b) >= 3]


語の塊で決める = True   # D-219（本人 2026-11-30「たまに漏れがあるのが気になる」）。--試す では False にして、直しを外すとずれたままになることを見る
端の空きを詰める = True   # D-219。同じ
語の塊の費用の上限 = 0.4   # 測り: 見た 72 か所（0.4 以下）が全部、語の始めから終わりに合った。0.4 より上は外れが混ざる（今までの求め方に戻す）
_字幅 = {**{c: 0.55 for c in "iljtf!|1"}, **{c: 1.5 for c in "mwMW"}, **{c: 1.15 for c in "ABCDEFGHKLNOPQRSTUVXYZ"},
        **{c: 0.25 for c in ".,;:'’‘"}, **{c: 0.5 for c in "“”\"-–—/"}}


def 語を塊に割り当てる(塊: list, 語: list[str]):
    """行の筆跡の塊（左右）を、左から順に行の語へ割り当てる（どの語も続いた塊の群・余りなし）。語の幅が字の幅に見合い、大きい切れ目が語の間に来る
    割り当てを全体で選ぶ（動的計画法）。→ ([(始めの番, 終わりの番)…], 語ごとの費用の平均) か None。行の全部の語を使うので、語が1つずれると費用が上がる。"""
    n, m = len(塊), len(語)
    if m == 0 or n < m:
        return None
    幅 = lambda w: sum(_字幅.get(c, 1.0) for c in w)
    u = sum(b - a for a, b in 塊) / max(0.1, sum(幅(w) for w in 語))
    望み = [max(1.0, 幅(w)) * u * 1.12 for w in 語]
    間 = [塊[i + 1][0] - 塊[i][1] for i in range(n - 1)]
    境 = max(1, sorted(間, reverse=True)[min(m - 2, len(間) - 1)] if m > 1 and 間 else 1)   # 語の数から見た、語の切れ目の幅
    大 = float("inf")
    最 = [[大] * (n + 1) for _ in range(m + 1)]
    元 = [[None] * (n + 1) for _ in range(m + 1)]
    最[0][0] = 0.0
    for i in range(1, m + 1):
        for j in range(i, n - (m - i) + 1):
            内 = 0.0
            for k in range(j - 1, i - 2, -1):   # 群 = k〜j-1
                if k < j - 1:
                    内 = max(内, 間[k])
                w = 塊[j - 1][1] - 塊[k][0]
                if w > 望み[i - 1] * 3.2:
                    break
                if 最[i - 1][k] == 大:
                    continue
                c = ((w - 望み[i - 1]) / (0.45 * 望み[i - 1] + 0.6 * u)) ** 2 + 10 * max(0, 内 / 境 - 0.55) ** 2
                if j < n:
                    c += 6 * max(0, 1 - 間[j - 1] / 境) ** 2
                if 最[i - 1][k] + c < 最[i][j]:
                    最[i][j], 元[i][j] = 最[i - 1][k] + c, k
    if 最[m][n] == 大:
        return None
    out, j = [], n
    for i in range(m, 0, -1):
        out.append((元[i][j], j - 1))
        j = 元[i][j]
    return out[::-1], 最[m][n] / m


def 枠の中の塊(絵) -> list:
    左X, 右X = 絵.X(絵.左の限り) - 6, 絵.X(絵.枠[2]) + 6
    return [z for z in 塊たち(絵) if z[1] > 左X and z[0] < 右X]


def 語の端を決める(絵, 文: str, s: int, e: int):
    """英文の行で、対象が語の始めから終わりまでなら、語を塊に割り当てて左右を決める（D-219）。→ (X0, X1, 費用) か None（日本語の行・語の途中・費用が大きい）。"""
    import re
    if not 語の塊で決める or re.search(r"[ぁ-んァ-ン一-龥]", 文) or not re.search(r"[A-Za-z]", 文) or 読めない字.残り(文):
        return None
    語 = [(m.start(), m.end()) for m in re.finditer(r"\S+", 文)]
    当 = [i for i, (p, q) in enumerate(語) if p < e and q > s]
    if not 当 or 語[当[0]][0] != s or 語[当[-1]][1] - e > 1 or 語[当[-1]][1] < e:
        return None
    t = 枠の中の塊(絵)
    r = 語を塊に割り当てる(t, [文[p:q] for p, q in 語])
    if r is None or r[1] > 語の塊の費用の上限:
        return None
    return t[r[0][当[0]][0]][0], t[r[0][当[-1]][1]][1] + 1, r[1]


def 端を詰める(絵, X0, X1):
    """区間の左右の端が字のない所まで伸びていれば、端を筆跡の塊の端へ詰める（塊の途中の端は動かさない・D-219）。"""
    if not 端の空きを詰める:
        return X0, X1
    中 = [z for z in 枠の中の塊(絵) if z[1] > X0 and z[0] < X1]
    if not 中:
        return X0, X1
    return max(X0, 中[0][0]), min(X1, 中[-1][1] + 1)


def 塊の下線の高さ(絵, X0, X1) -> float:
    """選んだ塊の筆跡のいちばん下（罫線の手前まで）のすぐ下。「ア」のように横棒が広い字で、下線が横棒の高さに出ないように（下線の高さ は列ごとの下端の8割の点）。"""
    下たち = []
    for X in range(int(X0), int(X1)):
        y0, y1 = 絵.縦の範囲(X)
        ys = [y for y in range(y0, y1) if 絵.px(X, y) < 128]
        if ys:
            下たち.append(max(ys) - 絵.Y(材料.線のy(絵.下, 絵.fx(X))))
    if not 下たち:
        return -0.004
    return min(max(下たち) + GAP, -1) * (絵.box[3] - 絵.box[1]) / 絵.h


塊の絵の回転を見る = True   # D-232


def 塊を見る(答案: Path, 指ID: str) -> list:
    """指摘の対象の行ごとに、塊の番号を付けた絵 作業/塊_<指摘ID>_<行>.png を書く（D-213）。AI は絵を見て番号を選び、下線を下げる.json に書く。"""
    読 = json.loads((答案 / "読み取り.json").read_text(encoding="utf-8"))
    位 = json.loads((答案 / "行の位置.json").read_text(encoding="utf-8"))["欄"]
    赤 = json.loads((答案 / "赤入れ.json").read_text(encoding="utf-8"))
    指 = next(x for x in 赤["指摘"] if x["指摘ID"] == 指ID)
    e = next(x for x in 読["欄"] if x["欄ID"] == 指["対象"]["欄ID"])
    out = []
    for li, s, en in 区間に分ける(指["対象"], e["行"]):
        doc = fitz.open(材料.原本(答案, 読))
        page = doc[e["ページ"] - 1]
        絵 = 塊の絵(page, e, 位[e["欄ID"]]["行"][li], li)
        t = 塊たち(絵)
        W, H = page.rect.width, page.rect.height
        y1 = 絵.box[3] * H
        for n, (a, b) in enumerate(t, 1):
            xa, xb = 絵.fx(a) * W, 絵.fx(b) * W
            段 = (n % 3) * 7
            戻 = page.derotation_matrix if 塊の絵の回転を見る else fitz.Matrix(1, 1)   # 回転の印のある答案（東大B の 270）は、描く座標を回転の前に戻す（D-232）
            page.draw_line(fitz.Point(xa, y1 + 2) * 戻, fitz.Point(xb + 0.5, y1 + 2) * 戻, color=(0, 0.3, 1), width=1)
            page.insert_text(fitz.Point(xa, y1 + 9 + 段) * 戻, str(n), fontsize=6, color=(0, 0.3, 1), rotate=page.rotation if 塊の絵の回転を見る else 0)
        (答案 / "作業").mkdir(exist_ok=True)
        p = 答案 / "作業" / f"塊_{指ID.replace('/', '_')}_{li}.png"
        page.get_pixmap(dpi=200, clip=fitz.Rect(絵.box[0] * W - 4, 絵.box[1] * H - 6, 絵.box[2] * W + 4, y1 + 28)).save(p)
        out.append((li, e["行"][li][s:en], len(t), p))
    return out


def 塊の範囲のだめ(読: dict, e: dict, 絵b, t塊: list, a: int, b: int) -> str | None:
    """塊 a〜b（1から）を下線にしてよいか（AI の 塊で下線・D-213 と本人の 下線の直し.json・D-265 が同じ物を使う）。だめなら理由。
    番号が行にない・逆・ほかの設問の欄や得点欄などの枠の中（印刷・小計の字）なら だめ。字が欄の上を越えた所は許す（半分まで）。"""
    if not (1 <= a <= b):
        return f"塊の番号 {a}〜{b} が逆か 1 より小さい"
    if b > len(t塊):
        return f"塊 {b} は行にない（{len(t塊)} 個）"
    for 端 in ((a, b), (a, a), (b, b)) if 端の塊も見る else ((a, b),):   # 範囲の全体と、始めと終わりの塊1つずつ（範囲は広くても、端の塊だけが得点欄の印刷の字なら だめ・D-265）
        Xa, Xb = t塊[端[0] - 1][0], t塊[端[1] - 1][1] + 1
        左x, 右x = 絵b.fx(Xa), 絵b.fx(Xb)
        y上, y下 = 材料.線のy(絵b.上, (左x + 右x) / 2), 材料.線のy(絵b.下, (左x + 右x) / 2)
        for f in [x for x in 読["欄"] if x["ページ"] == e["ページ"] and x["設問ID"] != e["設問ID"]] + [u for u in 読["用紙の欄"] if u["ページ"] == e["ページ"] and u["種類"] != "小問番号"]:
            横 = min(右x, f["枠"][2]) - max(左x, f["枠"][0])
            縦 = min(y下, f["枠"][3]) - max(y上, f["枠"][1])
            if 横 > 0.5 * (右x - 左x) and 縦 > 0.6 * (y下 - y上):
                return f"{f.get('欄ID') or f.get('種類')} の枠の中にある" + ("" if 端[0] != 端[1] or a == b else f"（{'始め' if 端[0] == a else '終わり'}の塊）")
    return None


端の塊も見る = True   # D-265。--試す では False にして、直しを外すと端だけが得点欄の中の範囲が通ってしまうことを見る


本人の直しを読む_答え = ("このまま", "塊")
本人の直しを使う = True   # D-265。--試す では False にして、直しを外すと本人の選んだ塊が使われないことを見る


def 本人の直しを読む(答案: Path, 赤: dict) -> dict:
    """下線の直し.json（D-265・本人が確認画面の /下線 で書く・AI は書かない）。{(指摘ID, 行): 項目}。
    項目: {指摘ID, 行, 字: [始め, 終わり], 文字列, 区間: [x0, x1]（答えたときの道具の区間）, 答え: このまま|塊, 塊: [a, b]（塊の答えだけ）}。
    書き方の誤りは止める（画面が書くので、ふつうは出ない）。対象が変わった物は 求める が止める。"""
    f = 答案 / "下線の直し.json"
    if not f.exists():
        return {}
    d = json.loads(f.read_text(encoding="utf-8"))
    指たち = {x["指摘ID"]: x for x in 赤["指摘"]}
    out = {}
    for x in d.get("直す", []):
        i = x.get("指摘ID")
        if i not in 指たち or "始め" not in 指たち[i]["対象"]:
            raise SystemExit(f"下線の直し.json: 指摘ID {i} が赤入れ.json にないか、下線のない指摘（赤入れを直したなら、その項目を消して /下線 でもう一度見てもらう）")
        if x.get("答え") not in 本人の直しを読む_答え:
            raise SystemExit(f"下線の直し.json: {i} の答えは {'・'.join(本人の直しを読む_答え)} のどれか")
        if x["答え"] == "塊" and not (isinstance(x.get("塊"), list) and len(x["塊"]) == 2 and all(isinstance(v, int) for v in x["塊"])):
            raise SystemExit(f"下線の直し.json: {i} の 塊 は [始めの番号, 終わりの番号]")
        if (i, x.get("行")) in out:
            raise SystemExit(f"下線の直し.json: {i} の行 {x.get('行')} が2回ある")
        out[(i, x.get("行"))] = x
    return out


def 下げを読む(答案: Path, 赤: dict) -> dict:
    """下線を下げる.json（A-10・D-094）。書き方の誤りは止める（直して進む: 指摘ID・方法・理由を直す）。"""
    f = 答案 / "下線を下げる.json"
    if not f.exists():
        return {}
    d = json.loads(f.read_text(encoding="utf-8"))
    指たち = {x["指摘ID"]: x for x in 赤["指摘"]}
    out = {}
    for x in d.get("下げる", []):
        i = x.get("指摘ID")
        if i not in 指たち:
            raise SystemExit(f"下線を下げる.json: 指摘ID {i} が赤入れ.json にない")
        if x.get("方法") not in 下げる方法:
            raise SystemExit(f"下線を下げる.json: {i} の方法は {'・'.join(下げる方法)} のどれか")
        if not str(x.get("理由", "")).strip():
            raise SystemExit(f"下線を下げる.json: {i} に理由がない（画像で見て、下線がどの語句の下にあったかを書く）")
        if "始め" not in 指たち[i]["対象"]:
            raise SystemExit(f"下線を下げる.json: {i} は欄全体の指摘で、下線がない")
        if i in out:
            raise SystemExit(f"下線を下げる.json: {i} が2回ある")
        out[i] = {"方法": x["方法"], "理由": x["理由"]}
        if x["方法"] == "塊で下線":
            k = x.get("塊")
            if not (isinstance(k, list) and k and all(isinstance(q, list) and len(q) == 3 and all(isinstance(v, int) for v in q) and 1 <= q[1] <= q[2] for q in k)):
                raise SystemExit(f"下線を下げる.json: {i} の 塊 は [[行, 始めの番号, 終わりの番号], …]（番号は 書き込み位置を求める.py 塊 <答案> {i} の絵）")
            out[i]["塊"] = k
    return out


行の数も照らす = True   # D-309。--試す では False にして、直しを外すと IndexError で落ちることを見る


def 求める(答案: Path) -> dict:
    読 = json.loads((答案 / "読み取り.json").read_text(encoding="utf-8"))
    位 = json.loads((答案 / "行の位置.json").read_text(encoding="utf-8"))["欄"]
    赤 = json.loads((答案 / "赤入れ.json").read_text(encoding="utf-8"))
    原本 = 材料.原本(答案, 読)
    doc = fitz.open(原本)
    欄 = {e["欄ID"]: e for e in 読["欄"]}
    下げ = 下げを読む(答案, 赤)
    本人 = 本人の直しを読む(答案, 赤) if 本人の直しを使う else {}
    out = {"説明": "指摘の対象の下線の区間（ページ割合・左上原点）。行の上下は 行の位置.json。プログラムだけが書く（D-014）",
           "原本のSHA256": SHA(原本), "入力": {"読み取り": SHA(答案 / "読み取り.json"), "赤入れ": SHA(答案 / "赤入れ.json")},
           "指摘": []}
    if (答案 / "下線を下げる.json").exists():
        out["入力"]["下線を下げる"] = SHA(答案 / "下線を下げる.json")
    if (答案 / "下線の直し.json").exists():
        out["入力"]["下線の直し"] = SHA(答案 / "下線の直し.json")
    # 字数の減点の指摘（採点の追加の減点の 字数: true・対象は欄全体）は下線を引かず、答案の最後の字の後ろに記号と点数だけ
    # （本人 2026-11-23・D-114）。最後の字の区間を求めて 字数の後ろ に書く（組版が箱を置く）
    字数のID = set()
    if (答案 / "採点.json").exists():
        採 = json.loads((答案 / "採点.json").read_text(encoding="utf-8"))
        字数のID = {追["追加ID"] for 追 in 採.get("追加の減点", []) if 追.get("字数")}
        if any(指.get("項目ID") in 字数のID for 指 in 赤["指摘"]):
            out["入力"]["採点"] = SHA(答案 / "採点.json")
    絵たち, 字たち = {}, {}
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t) / "行.png"
        for 指 in 赤["指摘"]:
            対 = 指["対象"]
            e = 欄[対["欄ID"]]
            記録 = {"指摘ID": 指["指摘ID"], "欄ID": 対["欄ID"], "ページ": e["ページ"], "区間": []}
            字数 = 指.get("項目ID") in 字数のID and "始め" not in 対 and 字数の最後の字(e) is not None
            if 字数:
                記録["欄全体"] = e["枠"]
                li, c = 字数の最後の字(e)
                対 = {"欄ID": 対["欄ID"], "始め": [li, c], "終わり": [li, c + 1], "文字列": e["行"][li][c]}
            elif "始め" not in 対:
                記録["欄全体"] = e["枠"]
                out["指摘"].append(記録)
                continue
            if 対["欄ID"] not in 位:   # 記号の欄で罫線が見つからなかった（丸で囲む形など）・行の位置.json が古い（D-105）
                raise SystemExit(f"指摘 {指['指摘ID']}: 欄 {対['欄ID']}（{e['種類']}）に行の位置がなく、語句に下線を引けない。"
                                 "罫線の上に書いた記号なら 行 から作り直す。罫線のない欄なら、赤入れの対象を欄全体（欄ID だけ）にする")
            if 行の数も照らす and len(位[対["欄ID"]].get("行") or []) != len(e["行"]):   # D-309（C1 単元別）: 行が [] の欄で IndexError で落ちていた
                raise SystemExit(f"指摘 {指['指摘ID']}: 欄 {対['欄ID']}（{e['種類']}）の行の位置は {len(位[対['欄ID']].get('行') or [])} 行で、読み取りは {len(e['行'])} 行。"
                                 "語句に下線を引けない。行の位置.json が古ければ 行 から作り直す。行が作れない欄（読み取りで聞いて字だけ答えた欄など）なら、"
                                 "赤入れの対象を欄全体（欄ID だけ）にする")
            page = doc[e["ページ"] - 1]
            for li, s, en in 区間に分ける(対, e["行"]):
                高さの区間 = None
                key = (対["欄ID"], li)
                if key not in 絵たち:
                    絵たち[key] = 行の絵を選ぶ(page, e, 位[対["欄ID"]]["行"][li], li)
                    字たち[key] = (None, {"対応した字": "マス目", "字数": len(e["行"][li])}) if e.get("マス目") else \
                        字の位置(page, 絵たち[key], e["行"][li], tmp)
                絵 = 絵たち[key]
                pos, info = 字たち[key]
                マスr = None
                if e.get("マス目"):
                    X0, X1, r = マスで求める(絵, e["行"][li], s, en)
                    got = ""
                    if not r["合格"]:   # マスと字が合わない（1マスに2字など）: 行全体に引かず、文字認識の求め方に戻す（不合格の印は残す）
                        マスr = r
                        if 字たち[key][0] is None:
                            字たち[key] = 字の位置(page, 絵, e["行"][li], tmp)
                        pos, info = 字たち[key]
                if e.get("マス目") and マスr is None:
                    pass
                elif s == 0 and en == len(e["行"][li]):
                    # 行全体（空所の1語・行をまたぐ語句の途中の行）: 区間は行の筆跡の左右そのもの。読み直して検査する。
                    # 小さな2字ほどの語は文字認識が何も返さないことがある（A-2）。そのときだけ「行全体」として通す
                    X0, X1 = 絵.行全体の左右()
                    got = 読み直す(page, 絵, X0, X1, tmp)
                    r = 境界(e["行"][li], got) if got.strip() else {"行全体・読み直しなし": True, "合格": True}
                elif 空きの区間(絵, e["行"][li], pos, s, en) is not None:
                    # 行の中の空き（訳の抜けの指摘が空いた所を指す・D-188 追い）: 筆跡のない所に引く。読み直して字が出なければ合格
                    X0, X1 = 空きの区間(絵, e["行"][li], pos, s, en)
                    got = 読み直す(page, 絵, X0, X1, tmp)
                    r = {"空き": True, "合格": not got.strip()}
                    高さの区間 = 空きの高さの区間(pos, s, en)
                else:
                    X0, X1, got = 端を選ぶ(page, 絵, e["行"][li], s, en, pos, tmp, 英数 if e.get("カッコ") else None, info.get("対応した位置", frozenset()))
                    r = 境界(e["行"][li][s:en], got)
                if e.get("カッコ") and got.strip():
                    # カッコの欄（A-11）: 読み直すのは印刷の英文で、生徒の手書きのカッコは文字認識が読まないか別の字に読む。
                    # 境界は英字と数字だけで比べる（カッコが端にあっても欠け・はみ出しに数えない）
                    r = dict(境界(英数(e["行"][li][s:en]), 英数(got)), カッコの欄=True)
                if マスr is not None:
                    r = dict(マスr, 文字認識で求めた=r, 合格=False)
                # 下線は欄の枠の外へ出さない（A-2: 行末の語の後ろの空白の真ん中が得点欄の枠の上だった）。
                # 左は、行の頭の字が枠の左の外に書かれた行だけ広げた切り抜きの左まで（今週の不具合メモ 39）
                X0, X1 = max(X0, 絵.X(絵.左の限り)), min(X1, 絵.X(e["枠"][2]))
                if not e.get("マス目") and not e.get("カッコ") and 高さの区間 is None:   # D-219: 英文の語は塊への割り当てで決め、ほかは字のない所まで伸びた端を詰める
                    決 = 語の端を決める(絵, e["行"][li], s, en)
                    if 決:
                        X0, X1 = 決[0], min(決[1], 絵.X(e["枠"][2]))
                        r = {"語の塊": round(決[2], 2), "合格": True, "文字認識で求めた": r}
                    else:
                        X0, X1 = 端を詰める(絵, X0, X1)
                hx0, hx1 = 高さの区間 if 高さの区間 else (X0, X1)
                記録["区間"].append({"行": li, "字": [s, en], "x0": round(絵.fx(X0), 4), "x1": round(絵.fx(X1), 4),
                                 "下の罫線": 絵.下, "上の罫線": 絵.上, "下線の差": round(下線の高さ(絵, hx0, hx1), 5),
                                 "読み直し": got, "境界": r, "行の認識": f"{info['対応した字']}/{info['字数']}"})
            if 字数:   # 下線は引かない（組版は 欄全体 の道で、この区間の右に記号と点数を置く）
                記録["字数の後ろ"], 記録["区間"] = 記録["区間"], []
            if 塊で引く and 下げ.get(指["指摘ID"], {}).get("方法") == "塊で下線":   # D-213: AI が番号で選んだ筆跡の塊の下に引く（横の位置は道具が測った塊の左右）
                番 = {q[0]: q for q in 下げ[指["指摘ID"]]["塊"]}
                if set(番) != {k["行"] for k in 記録["区間"]}:
                    raise SystemExit(f"下線を下げる.json: {指['指摘ID']} の 塊 の行 {sorted(番)} が、対象の行 {sorted(k['行'] for k in 記録['区間'])} と違う")
                記録["元の区間"], 記録["塊で引いた"] = [dict(k) for k in 記録["区間"]], 下げ[指["指摘ID"]]["理由"]
                for k in 記録["区間"]:
                    絵b = 塊の絵(page, e, 位[対["欄ID"]]["行"][k["行"]], k["行"])
                    t塊 = 塊たち(絵b)
                    _, a, b = 番[k["行"]]
                    if b > len(t塊):
                        raise SystemExit(f"下線を下げる.json: {指['指摘ID']} の 塊 {b} は行 {k['行']} にない（{len(t塊)} 個）")
                    だめ = 塊の範囲のだめ(読, e, 絵b, t塊, a, b)
                    if だめ:
                        raise SystemExit(f"下線を下げる.json: {指['指摘ID']} の 塊 {a}〜{b}（行 {k['行']}）は、{だめ}（番号を見直す）")
                    Xa, Xb = t塊[a - 1][0], t塊[b - 1][1] + 1
                    k.update(x0=round(絵b.fx(Xa), 4), x1=round(絵b.fx(Xb), 4), 下線の差=round(塊の下線の高さ(絵b, Xa, Xb), 5), 読み直し="",
                             境界={"塊で選んだ": [a, b], "塊の数": len(t塊), "合格": True})
            elif 指["指摘ID"] in 下げ:   # 下線を引かず、対象の行だけの横にかぎ括弧（組版が描く・A-10・D-094）
                記録["下げた"] = dict(下げ[指["指摘ID"]], 行=[記録["区間"][0]["行"], 記録["区間"][-1]["行"]])
                記録["元の区間"], 記録["区間"] = 記録["区間"], []
            本人の直しを当てる(本人, 指, 記録, 読, e, page, 位[対["欄ID"]]["行"])
            out["指摘"].append(記録)
        本人の直しの重なりを確かめる(out["指摘"])
        重なりを詰める(out["指摘"], 欄, 絵たち, doc, tmp)
    return out


def 本人の直しを当てる(本人: dict, 指: dict, 記録: dict, 読: dict, e: dict, page, 行位: list):
    """本人が /下線 で選んだ塊（答え 塊）を、その行の区間にする（D-265）。AI の 塊で下線 より本人を先にする（同じ行なら本人）。
    答え このまま は位置を変えない（画面に二度出さないための記録）。対象の字が変わっていれば止める。"""
    for k in 記録["区間"]:
        x = 本人.get((指["指摘ID"], k["行"]))
        if not x:
            continue
        if x.get("字") != k["字"] or x.get("文字列") != e["行"][k["行"]][k["字"][0]:k["字"][1]]:
            raise SystemExit(f"下線の直し.json: {指['指摘ID']} 行 {k['行']} の対象の字が、本人が答えたときと違う（赤入れか読み取りを直した）。"
                             "その項目を消して位置を求め直し、/下線 でもう一度見てもらう")
        if x["答え"] != "塊":
            continue
        a, b = x["塊"]
        絵b = 塊の絵(page, e, 行位[k["行"]], k["行"])
        t塊 = 塊たち(絵b)
        だめ = 塊の範囲のだめ(読, e, 絵b, t塊, a, b)
        if だめ:
            raise SystemExit(f"下線の直し.json: {指['指摘ID']} 行 {k['行']} の 塊 {a}〜{b} は、{だめ}（画面で選び直してもらう）")
        Xa, Xb = t塊[a - 1][0], t塊[b - 1][1] + 1
        記録.setdefault("本人が直した区間", []).append(dict(k))
        k.update(x0=round(絵b.fx(Xa), 4), x1=round(絵b.fx(Xb), 4), 下線の差=round(塊の下線の高さ(絵b, Xa, Xb), 5), 読み直し="",
                 境界={"本人が塊で選んだ": [a, b], "塊の数": len(t塊), "合格": True})


def 本人の直しの重なりを確かめる(指摘たち: list):
    """本人が選んだ区間が、同じ行のほかの指摘の区間と 1pt より重なれば止める（重なりを詰めるが黙って本人の区間を削らないように・D-265）。"""
    for 指 in 指摘たち:
        for k in 指["区間"]:
            if "本人が塊で選んだ" not in k.get("境界", {}):
                continue
            for 他 in 指摘たち:
                if 他 is 指 or 他["欄ID"] != 指["欄ID"]:
                    continue
                for q in 他["区間"]:
                    if q["行"] == k["行"] and min(k["x1"], q["x1"]) - max(k["x0"], q["x0"]) > 1 / 595:
                        raise SystemExit(f"下線の直し.json: {指['指摘ID']} 行 {k['行']} の本人が選んだ下線が、{他['指摘ID']} の下線と重なる（画面で選び直してもらう）")


def 重なりを詰める(指摘たち: list, 欄: dict, 絵たち: dict, doc, tmp):
    """D-161: 同じ行で字が重ならず順に並ぶ2つの区間（前の 字[1] ≤ 後の 字[0]）の下線が重なれば（前の x1 > 後の x0）、
    まず前の右を後の左に詰めて読み直し、末尾欠けが増えなければ採る。だめなら後の左を前の右に詰めて、先頭欠けが増えなければ採る。
    どちらも決まらなければ今までどおり（組版が短いほうの3分の1まで間で切る・それより大きければ止める）。
    英語基礎演習2 の答案03: 行の途中の語句の終わりが次の語句の頭の字まで伸びていた（組版が間で切り、後の語の頭の字の途中から
    下線が始まった）。行の終わりの下線が字の終わりで止まって短くなり、同じ重なりが3分の1を越えて組版が止めた。
    重なりが 詰める重なり より小さければ触らない。マス目の欄・読み直しが空の区間は触らない（字数の後ろ・下げた指摘は 区間 にないので触らない）。"""
    if not 隣の重なりを詰める:
        return
    by = {}
    for 記 in 指摘たち:
        for k in 記["区間"]:
            by.setdefault((記["欄ID"], k["行"]), []).append((記, k))
    for (欄ID, li), ks in by.items():
        e = 欄[欄ID]
        if e.get("マス目") or (欄ID, li) not in 絵たち:
            continue
        絵, page, 行 = 絵たち[(欄ID, li)], doc[e["ページ"] - 1], e["行"][li]
        比べ = 英数 if e.get("カッコ") else (lambda t: t)
        ks.sort(key=lambda t: t[1]["字"][0])
        for (記a, a), (記b, b) in zip(ks, ks[1:]):
            if not (a["字"][1] <= b["字"][0] and a["x1"] - b["x0"] >= 詰める重なり and a["読み直し"].strip() and b["読み直し"].strip()):
                continue
            ta, tb = 比べ(行[a["字"][0]:a["字"][1]]), 比べ(行[b["字"][0]:b["字"][1]])
            ga = 読み直す(page, 絵, 絵.X(a["x0"]), 絵.X(b["x0"]), tmp)
            ra = 境界(ta, 比べ(ga))
            if ga.strip() and ra["末尾欠け"] <= 境界(ta, 比べ(a["読み直し"]))["末尾欠け"]:
                a.update(x1=b["x0"], 読み直し=ga, 境界=ra, 重なりを詰めた="右",
                         下線の差=round(下線の高さ(絵, 絵.X(a["x0"]), 絵.X(b["x0"])), 5))
                continue
            gb = 読み直す(page, 絵, 絵.X(a["x1"]), 絵.X(b["x1"]), tmp)
            rb = 境界(tb, 比べ(gb))
            if gb.strip() and rb["先頭欠け"] <= 境界(tb, 比べ(b["読み直し"]))["先頭欠け"]:
                b.update(x0=a["x1"], 読み直し=gb, 境界=rb, 重なりを詰めた="左",
                         下線の差=round(下線の高さ(絵, 絵.X(a["x1"]), 絵.X(b["x1"])), 5))


句読点の端を見る = True   # D-389（モデル分けの検証 試し1: 境界 ③ の「端が隣のカンマ・ピリオドにかかる」は Opus どうしでも半分しか一致しない）。--試す では False
_端の記号 = set(",.、。，．…・:;：；()（）[]［］「」〈〉<>\"“”'’!?！？")
句読点の重なりの限り = 0.6   # 下線の端が、外の句読点の塊の幅のこの割合より多くかかれば候補（試し1 の 72 指摘で 8・③ と見た 6 のうち 4）


def _墨の塊(pix, x0, x1, y0, y1) -> list:
    """切り抜き（画素）の中の黒の塊 [(左, 右, 上, 下)]。3 画素より小さい点は除く。"""
    w, sm = pix.width, pix.samples
    見た = set()
    out = []
    for y in range(y0, y1):
        for x in range(x0, x1):
            if (x, y) in 見た or sm[y * w + x] >= 140:
                continue
            st, xs, ys = [(x, y)], [], []
            見た.add((x, y))
            while st:
                a, b = st.pop()
                xs.append(a)
                ys.append(b)
                for da in (-1, 0, 1):
                    for db in (-1, 0, 1):
                        c, d = a + da, b + db
                        if x0 <= c < x1 and y0 <= d < y1 and (c, d) not in 見た and sm[d * w + c] < 140:
                            見た.add((c, d))
                            st.append((c, d))
            if len(xs) >= 3:
                out.append((min(xs), max(xs), min(ys), max(ys)))
    return out


def 句読点の端(答案: Path, 位置: dict) -> list[str]:
    """D-389: 下線の端が、対象のすぐ外の句読点・点々・生徒のカッコ（読み取りの字）にかかっている区間を拾う（境界 ③ の候補）。
    行の帯の中で、端から 14pt の中の小さな塊（行の高さの 45% 未満）のうち端にいちばん近い物に、端が幅の 60% より多くかかれば候補。
    塊で引いた・下げた・本人が直した指摘は見ない。→ 印の文のリスト。区間に "端の候補" を書く。"""
    if not 句読点の端を見る:
        return []
    読 = json.loads((答案 / "読み取り.json").read_text(encoding="utf-8"))
    doc = 部品.回転をならす(fitz.open(材料.原本(答案, 読)))
    欄 = {e["欄ID"]: e for e in 読["欄"]}
    DPI = 150
    pix = {}
    印 = []
    for 記 in 位置["指摘"]:
        e = 欄.get(記.get("欄ID"))
        if not e or 記.get("下げた") or 記.get("塊で引いた") or 記.get("本人が直した区間"):
            continue
        for k in 記["区間"]:
            if not k.get("字") or k["行"] >= len(e.get("行", [])):
                continue
            行 = e["行"][k["行"]]
            s, t = k["字"]
            if 記["ページ"] not in pix:
                pix[記["ページ"]] = doc[記["ページ"] - 1].get_pixmap(dpi=DPI, colorspace=fitz.csGRAY)
            P = pix[記["ページ"]]
            W, H = P.width, P.height
            for 側, 字 in (("右", 行[t] if t < len(行) else ""), ("左", 行[s - 1] if s > 0 else "")):
                if not 字 or 字 not in _端の記号:
                    continue
                X = k["x1"] if 側 == "右" else k["x0"]
                yb, yt = 材料.線のy(k["下の罫線"], X), 材料.線のy(k["上の罫線"], X)
                Y0, Y1 = int((yt + (yb - yt) * 0.15) * H), int((yb - (yb - yt) * 0.03) * H)
                if Y1 - Y0 < 4:
                    continue
                px, r = int(X * W), int(14 / 72 * DPI)
                小 = [b for b in _墨の塊(P, max(0, px - r), min(W, px + r), max(0, Y0), min(H, Y1)) if b[3] - b[2] < 0.45 * (Y1 - Y0)]
                if 側 == "右":
                    c = [b for b in 小 if b[1] >= px - int(2 / 72 * DPI)]
                    c = min(c, key=lambda b: abs(b[0] - px)) if c else None
                    重 = (px - c[0]) / max(1, c[1] - c[0] + 1) if c else None
                else:
                    c = [b for b in 小 if b[0] <= px + int(2 / 72 * DPI)]
                    c = min(c, key=lambda b: abs(b[1] - px)) if c else None
                    重 = (c[1] - px) / max(1, c[1] - c[0] + 1) if c else None
                if 重 is not None and 重 > 句読点の重なりの限り:
                    k["端の候補"] = f"{側}の端が外の「{字}」にかかる"
                    印.append(f"{記['指摘ID']} 行{k['行']}: 下線の{側}の端が、対象の外の「{字}」にかかって見える（境界 ③ の候補・作業/位置_p{記['ページ']}.png で見る・D-389）")
    return 印


def 重ねて見る(答案: Path, 位置: dict):
    読 = json.loads((答案 / "読み取り.json").read_text(encoding="utf-8"))
    doc = 部品.回転をならす(fitz.open(材料.原本(答案, 読)))   # 回転の印のあるページはまっすぐに置き直してから描く（D-140）
    (答案 / "作業").mkdir(exist_ok=True)
    for 記 in 位置["指摘"]:
        page = doc[記["ページ"] - 1]
        W, H = page.rect.width, page.rect.height
        for k in 記["区間"]:
            y = lambda x: (材料.線のy(k["下の罫線"], x) + k["下線の差"]) * H
            page.draw_line((k["x0"] * W, y(k["x0"])), (k["x1"] * W, y(k["x1"])), color=(0.9, 0, 0), width=1.4)
            page.insert_text((k["x0"] * W, y(k["x0"]) + 7), 記["指摘ID"] + ("" if k["境界"]["合格"] else " ×"), fontsize=5.5, color=(0, 0.3, 1))
        for k in 記.get("元の区間", []):   # 下げた指摘: 元の下線を点線で（組版では引かない）
            y = lambda x: (材料.線のy(k["下の罫線"], x) + k["下線の差"]) * H
            page.draw_line((k["x0"] * W, y(k["x0"])), (k["x1"] * W, y(k["x1"])), color=(0.6, 0.6, 0.6), width=1, dashes="[2] 0")
            page.insert_text((k["x0"] * W, y(k["x0"]) + 7), 記["指摘ID"] + " 下げた（かぎ括弧）", fontsize=5.5, color=(0.5, 0.5, 0.5))
    for i, page in enumerate(doc):
        page.get_pixmap(dpi=110).save(答案 / "作業" / f"位置_p{i + 1}.png")


def 試す() -> int:
    """作り話の用紙（答案のページを組む.py の 作り話の案件）で、区間の境界が合格し、下線が対象の字の下に来ること。
    仕込み: 読み取りの字が原本と違う（行の字を入れかえた）と、境界が不合格になる。"""
    import tempfile
    spec = importlib.util.spec_from_file_location("組版", ここ / "道具" / "答案のページを組む.py")
    組版 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(組版)
    ok = True
    # D-381: 文字認識（道具/部品/vision_ocr）がなければ止まる。--試す の旗を立てたときだけ文字認識なしで進む。部品の場所に本物がある
    global 文字認識, 文字認識なしで進める
    _元の文字認識 = 文字認識
    文字認識 = Path("/存在しない/vision_ocr")
    try:
        文字認識がある()
        _止まる = False
    except SystemExit:
        _止まる = True
    文字認識なしで進める = True
    try:
        _進む = 文字認識がある() is False
    finally:
        文字認識なしで進める = False
        文字認識 = _元の文字認識
    _当 = _止まる and _進む and 文字認識.exists() and 文字認識.parent.name == "部品"
    print(f"  {'○' if _当 else '×'} 文字認識がなければ止まる {_止まる}・旗を立てたときだけ進む {_進む}・道具/部品/ に本物がある {文字認識.exists()}（D-381）")
    if not _当:
        ok = False
    # D-389: 下線の端が対象の外のカンマにかかれば「端の候補」の印・かからなければ出ない・直しを外すと出ない（作り話の紙）
    global 句読点の端を見る
    with tempfile.TemporaryDirectory() as t:
        d0 = fitz.open()
        pg = d0.new_page(width=300, height=200)
        pg.draw_rect(fitz.Rect(50, 84, 100, 98), color=(0, 0, 0), fill=(0, 0, 0))   # 語（背の高い塊）
        pg.draw_rect(fitz.Rect(103, 92, 107, 98), color=(0, 0, 0), fill=(0, 0, 0))   # カンマ（小さな塊）
        pdf = Path(t) / "作り話.pdf"
        d0.save(pdf)
        答t = Path(t) / "答案01"
        答t.mkdir()
        (答t / "読み取り.json").write_text(json.dumps({"欄": [{"欄ID": "1", "行": ["ab,"]}]}), encoding="utf-8")
        def 位(x1):
            return {"指摘": [{"指摘ID": "1-1", "欄ID": "1", "ページ": 1, "区間": [{"行": 0, "字": [0, 2], "x0": 50 / 300, "x1": x1 / 300,
                                                                          "上の罫線": [0.40, 0], "下の罫線": [0.50, 0]}]}]}
        _元の原本 = 材料.原本
        材料.原本 = lambda 答案, 読: pdf
        try:
            かかる, かからない = 句読点の端(答t, 位(106.5)), 句読点の端(答t, 位(100.5))
            句読点の端を見る = False
            外す = 句読点の端(答t, 位(106.5))
        finally:
            句読点の端を見る = True
            材料.原本 = _元の原本
    当 = len(かかる) == 1 and not かからない and not 外す
    ok &= 当
    print(f"  {'○' if 当 else '×'} 下線の端が外のカンマにかかれば印「端の候補」・かからなければ出ない・直しを外すと出ない（{len(かかる)}・{len(かからない)}・{len(外す)}・D-389）")
    # 切り抜きの端の罫線の切れ端（D-105）: 左の端に3画素の黒・離れて記号1字の筆跡 → 筆跡の左右は記号だけ（直しを外すと端から）
    class 仮(行の絵):
        def __init__(self, 黒): self.w, self._黒, self.上の行を除く = 200, set(黒), False
        def 黒い列(self, X): return X in self._黒
        def 上の行の筆跡(self, cols, 小さい物だけ=False): return set()
    左右 = 仮([0, 1, 2] + list(range(120, 136))).筆跡の左右()
    当 = 左右 == (120, 136)
    ok &= 当
    print(f"  {'○' if 当 else '×'} 切り抜きの左の端の罫線の切れ端を筆跡に数えない（{左右}・本当は (120, 136)）")
    左右2 = 仮(list(range(0, 10)) + list(range(60, 80))).筆跡の左右()   # 端の字が4画素以上なら字として残す
    当 = 左右2 == (0, 80)
    ok &= 当
    print(f"  {'○' if 当 else '×'} 端に接した字（4画素以上）は数える（{左右2}）")
    with tempfile.TemporaryDirectory() as t:   # 想定の表（D-176）: 行に線で消した字が残り、読み取りは写していない（手順書 02 の 4）。下線は消した字の右から
        答案 = 組版.作り話の案件(Path(t), 形=("消し線",))
        位 = 求める(答案)
        k = next(x for x in 位["指摘"] if x["指摘ID"] == "1-1")["区間"][0]
        f = 組版.fitz.Font(fontfile=組版.FONT)
        本の左, だの右 = (90 + f.text_length("彼はその見本を読んだ"[:n], 18) for n in (5, 10))
        当 = k["境界"]["合格"] and abs(k["x0"] * 595 - 本の左) < 4 and abs(k["x1"] * 595 - だの右) < 4
        ok &= 当
        print(f"  {'○' if 当 else '×'} 行に線で消した字（見）が残る: 下線は消した字の右の 本 から（{k['x0'] * 595:.0f}〜{k['x1'] * 595:.0f}pt・本当は {本の左:.0f}〜{だの右:.0f}・想定の表）")
    with tempfile.TemporaryDirectory() as t:
        答案 = 組版.作り話の案件(Path(t))
        位 = 求める(答案)
        区 = [k for x in 位["指摘"] for k in x["区間"]]
        当 = len(区) == 2 and all(k["境界"]["合格"] for k in 区) and all(k["x0"] < k["x1"] for k in 区)
        ok &= 当
        print(f"  {'○' if 当 else '×'} 作り話の2つの指摘の区間が境界の検査に合格する（読み直し: {[k['読み直し'] for k in 区]}）")
        読 = json.loads((答案 / "読み取り.json").read_text(encoding="utf-8"))
        読["欄"][0]["行"][1] = "彼はその本を見せたことがない。"   # 原本は「読んだ」。字数は同じ
        (答案 / "読み取り.json").write_text(json.dumps(読, ensure_ascii=False), encoding="utf-8")
        赤 = json.loads((答案 / "赤入れ.json").read_text(encoding="utf-8"))
        for x in 赤["指摘"]:
            if x["項目ID"] == "1-a":
                x["対象"]["文字列"] = "本を見せた"
        (答案 / "赤入れ.json").write_text(json.dumps(赤, ensure_ascii=False), encoding="utf-8")
        位 = 求める(答案)
        落ち = [k for x in 位["指摘"] for k in x["区間"] if not k["境界"]["合格"]]
        当 = bool(落ち)
        ok &= 当
        print(f"  {'○' if 当 else '×'} 読み取りの字が原本と違うと、境界が不合格になる（不合格 {len(落ち)}）")
        文 = "あいうえおかきくけこさしすせそたちつてと"[:len(読["欄"][0]["行"][1])]   # 別の行の文と取り違えた読み取り
        読["欄"][0]["行"][1] = 文
        (答案 / "読み取り.json").write_text(json.dumps(読, ensure_ascii=False), encoding="utf-8")
        for x in 赤["指摘"]:   # 行全体を対象にしても、読み取りが原本と違えば落ちる（行全体の近道で検査を外さない）
            if x["項目ID"] == "1-a":
                x["対象"].update({"始め": [1, 0], "終わり": [1, len(文)], "文字列": 文})
        (答案 / "赤入れ.json").write_text(json.dumps(赤, ensure_ascii=False), encoding="utf-8")
        位 = 求める(答案)
        落ち = [k for x in 位["指摘"] for k in x["区間"] if not k["境界"]["合格"]]
        当 = bool(落ち)
        ok &= 当
        print(f"  {'○' if 当 else '×'} 行全体を対象にしても、読み取りが原本と違う文なら不合格になる（行の途中の字の違いは元から見ない決まり）（不合格 {len(落ち)}）")
    # マス目の欄（不具合メモ 2）: 字の位置はマスの位置。行をまたぐ語句・短い最後の行も。字の数が違う読み取りは落ちる
    with tempfile.TemporaryDirectory() as t:
        R = Path(t)
        (R / "受領").mkdir()
        pdf = R / "受領" / "答案01.pdf"
        c = 材料.マス目の原本(pdf)
        答案 = R / "答案" / "答案01"
        答案.mkdir(parents=True)
        行 = list(材料.マス目の行)
        読 = {"答案ID": "答案01", "課題ID": "英語_作り話_01", "道具": "作り話",
             "原本": {"ファイル": "受領/答案01.pdf", "SHA256": SHA(pdf), "ページ数": 1},
             "欄": [{"欄ID": "1", "設問ID": "1-問1", "ページ": 1, "枠": [60 / 595, 140 / 842, 535 / 595, (150 + 3 * c + 36) / 842],
                    "向き": "横", "種類": "文", "行": 行, "マス目": True}],
             "用紙の欄": [], "あなたからの一言": ""}
        (答案 / "読み取り_下書き.json").write_text(json.dumps(読, ensure_ascii=False), encoding="utf-8")
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()):
            材料.行の位置を作る(答案)
        (答案 / "読み取り.json").write_text(json.dumps(読, ensure_ascii=False), encoding="utf-8")
        対象 = [([0, 3], [0, 8]), ([1, 17], [2, 3]), ([2, 1], [2, 5])]
        (答案 / "赤入れ.json").write_text(json.dumps({"指摘": [{"指摘ID": f"指{i + 1}", "対象": {"欄ID": "1", "始め": a, "終わり": b}}
                                                           for i, (a, b) in enumerate(対象)]}, ensure_ascii=False), encoding="utf-8")
        位 = 求める(答案)
        区 = [k for x in 位["指摘"] for k in x["区間"]]
        期待 = [(3, 8), (17, 20), (0, 3), (1, 5)]
        ずれ = max(max(abs(k["x0"] - (70 + s * c) / 595), abs(k["x1"] - (70 + e * c) / 595)) for k, (s, e) in zip(区, 期待))
        当 = len(区) == 4 and all(k["境界"]["合格"] for k in 区) and ずれ < 0.006
        ok &= 当
        print(f"  {'○' if 当 else '×'} マス目: 語句の区間がマスの端に合う（行をまたぐ・短い最後の行も・ずれ {ずれ:.4f}）")
        for 名, 変 in (("1字抜けた", lambda t: t[:5] + t[6:]), ("1字多い", lambda t: t[:5] + "あ" + t[5:])):
            d = json.loads(json.dumps(読))
            d["欄"][0]["行"][0] = 変(行[0])
            (答案 / "読み取り.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            落ち = [k for x in 求める(答案)["指摘"] for k in x["区間"] if k["行"] == 0 and not k["境界"]["合格"]]
            幅 = [round((k["x1"] - k["x0"]) * 595) for k in 落ち]
            当 = bool(落ち) and all(w < 10 * c for w in 幅)   # 下線は行全体（20マス）に伸ばさず、文字認識の求め方に戻す
            ok &= 当
            print(f"  {'○' if 当 else '×'} マス目: 読み取りの字が{名}と、マスと字が合わず不合格になる（下線は行全体に伸ばさない・幅 {幅}pt）")
    # 破線のマス目（D-207・ハイレベル国公立大英語03 2-問5・ハイレベル英語長文読解 1）
    with tempfile.TemporaryDirectory() as t:
        pdf = Path(t) / "a.pdf"
        字 = "作り話の答えをマス目に書いてみたところです続き"
        材料._破線のマス目の原本(pdf, 字)
        page = fitz.open(pdf)[0]
        枠 = [80 / 595, 142 / 842, 480 / 595, (150 + 5 * 35 + 2) / 842]
        行 = 材料.行を求める(材料.灰色(page), 枠, 短い線=True)["行"]
        def 見る():
            出 = []
            for li, n in ((0, 20), (3, 6)):
                絵 = 行の絵(page, 枠, 行[li])
                文 = (字 * 5)[li * 20:li * 20 + n]
                X0, X1, r = マスで求める(絵, 文, 2, 5)
                出.append((r["マスの数"], r["合格"], abs(絵.fx(X0) - (90 + 2 * 19) / 595) < 0.006 and abs(絵.fx(X1) - (90 + 5 * 19) / 595) < 0.006))
            return 出
        今 = 見る()
        globals()["破線のマスも見る"] = False
        try:
            前 = 見る()
        finally:
            globals()["破線のマスも見る"] = True
        当 = 今 == [(20, True, True)] * 2 and all(not b for _, b, _ in 前)
        ok &= 当
        print(f"  {'○' if 当 else '×'} 破線のマス目: マスの数 {[n for n, _, _ in 今]}・区間がマスの端に合う・（直しを外すと）マスの数 {[n for n, _, _ in 前]}（D-207）")
    # 語を塊に割り当てる・端を詰める（D-219）
    class 作絵:
        枠 = [0, 0, 1, 1]
        左の限り = 0
        def X(self, f): return int(f * 1000)
    塊 = [(0, 8), (10, 30), (60, 64), (66, 90), (94, 120), (150, 175), (178, 190), (230, 236)]   # "I'm" 風に切れた4語
    割 = 語を塊に割り当てる(塊, ["have", "reading", "book", "I"])
    良割 = 割 is not None and 割[0] == [(0, 1), (2, 4), (5, 6), (7, 7)] and 割[1] <= 語の塊の費用の上限
    違い = 語を塊に割り当てる(塊, ["I", "have", "a", "reading", "book", "here"])   # 行の語と筆跡が合わない
    悪割 = 違い is None or 違い[1] > 語の塊の費用の上限
    元の塊 = globals()["塊たち"]
    globals()["塊たち"] = lambda 絵: 塊
    try:
        決 = 語の端を決める(作絵(), "have reading book I", 5, 12)
        途中 = 語の端を決める(作絵(), "have reading book I", 6, 12)
        和 = 語の端を決める(作絵(), "本を読む reading", 5, 12)
        詰 = 端を詰める(作絵(), 40, 140), 端を詰める(作絵(), 70, 100)
        globals()["語の塊で決める"] = globals()["端の空きを詰める"] = False
        外 = 語の端を決める(作絵(), "have reading book I", 5, 12), 端を詰める(作絵(), 40, 140)
    finally:
        globals()["語の塊で決める"] = globals()["端の空きを詰める"] = True
        globals()["塊たち"] = 元の塊
    import inspect
    源 = inspect.getsource(求める)
    当 = 良割 and 悪割 and 決 is not None and 決[:2] == (60, 121) and 途中 is None and 和 is None and 詰 == ((60, 121), (70, 100)) and 外 == (None, (40, 140)) \
        and "語の端を決める(絵" in 源 and "端を詰める(絵" in 源
    ok &= 当
    print(f"  {'○' if 当 else '×'} 語を塊に割り当てる {良割}・合わない行は使わない {悪割}・対象の語の左右 {決 and 決[:2]}・語の途中と日本語の行は使わない・字のない端を詰める {詰}（塊の途中は動かさない）・直しを外すと動かない {外}（D-219）")
    # 塊で下線（D-213）: AI が番号で選んだ筆跡の塊の下に引く
    with tempfile.TemporaryDirectory() as t:
        R = Path(t)
        (R / "受領").mkdir()
        pdf = R / "受領" / "答案01.pdf"
        doc = fitz.open()
        pg = doc.new_page(width=595, height=842)
        for y in (200, 240):
            pg.draw_line((70, y), (460, y), color=(0, 0, 0), width=1.0)
        語x = [(80, 120), (140, 200), (220, 260), (300, 380), (500, 520)]   # 5つ目は欄の枠の右の外
        for a, b in 語x:
            pg.draw_rect(fitz.Rect(a, 180, b, 194), color=(0, 0, 0), width=2)
        pg.draw_rect(fitz.Rect(545, 178, 560, 198), color=(0, 0, 0), width=2)   # 得点欄の中の印刷
        doc.save(pdf)
        答案 = R / "答案" / "答案01"
        答案.mkdir(parents=True)
        読 = {"答案ID": "答案01", "課題ID": "英語_作り話_01", "道具": "作り話", "原本": {"ファイル": "受領/答案01.pdf", "SHA256": SHA(pdf), "ページ数": 1},
             "欄": [{"欄ID": "1", "設問ID": "1", "ページ": 1, "枠": [60 / 595, 160 / 842, 470 / 595, 246 / 842], "向き": "横", "種類": "文", "行": ["aa bb cc dd"]}],
             "用紙の欄": [{"種類": "得点欄", "ページ": 1, "枠": [535 / 595, 160 / 842, 575 / 595, 246 / 842], "設問ID": "1"}], "あなたからの一言": ""}
        (答案 / "読み取り_下書き.json").write_text(json.dumps(読, ensure_ascii=False), encoding="utf-8")
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()):
            材料.行の位置を作る(答案)
        (答案 / "読み取り.json").write_text(json.dumps(読, ensure_ascii=False), encoding="utf-8")
        (答案 / "赤入れ.json").write_text(json.dumps({"指摘": [{"指摘ID": "指1", "対象": {"欄ID": "1", "始め": [0, 3], "終わり": [0, 5], "文字列": "bb"}}]}, ensure_ascii=False), encoding="utf-8")
        def 下げて(塊, 方法="塊で下線"):
            (答案 / "下線を下げる.json").write_text(json.dumps({"下げる": [{"指摘ID": "指1", "方法": 方法, "塊": 塊, "理由": "作り話"}]}, ensure_ascii=False), encoding="utf-8")
            try:
                return 求める(答案)["指摘"][0]
            except SystemExit as ex:
                return str(ex)
        数 = 塊を見る(答案, "指1")[0][2]
        合 = 下げて([[0, 2, 3]])
        外 = 下げて([[0, 5, 5]])
        端 = lambda r, a, b: isinstance(r, dict) and len(r["区間"]) == 1 and abs(r["区間"][0]["x0"] * 595 - a) < 3 and abs(r["区間"][0]["x1"] * 595 - b) < 3 and bool(r.get("塊で引いた"))
        悪い = [下げて([[0, 2, 60]]), 下げて([[1, 1, 1]]), 下げて([[0, 6, 数]]), 下げて([[0, 3, 2]])]
        globals()["塊で引く"] = False
        try:
            前 = 下げて([[0, 2, 3]])
        finally:
            globals()["塊で引く"] = True
        当 = 端(合, 140, 260) and 端(外, 500, 520) and all(isinstance(x, str) and "下線を下げる.json" in x for x in 悪い) and not 端(前, 140, 260)
        ok &= 当
        print(f"  {'○' if 当 else '×'} 塊で下線: 選んだ塊の左右に合う（枠の右の外の語も）・番号の範囲外／行の違い／得点欄の中／番号の逆は止める {[isinstance(x, str) for x in 悪い]}・直しを外すと引かれない（D-213）")
        # D-309: 行の位置.json の欄の行が [] でも落ちずに止める（直しを外すと IndexError）
        (答案 / "下線を下げる.json").unlink(missing_ok=True)
        位p = 答案 / "行の位置.json"
        元の位 = 位p.read_text(encoding="utf-8")
        空 = json.loads(元の位)
        空["欄"]["1"]["行"] = []
        位p.write_text(json.dumps(空, ensure_ascii=False), encoding="utf-8")
        try:
            try:
                止め = str(求める(答案))
            except SystemExit as ex:
                止め = str(ex)
            globals()["行の数も照らす"] = False
            try:
                求める(答案)
                外す = "落ちない"
            except IndexError:
                外す = "IndexError"
            except SystemExit as ex:
                外す = str(ex)
            finally:
                globals()["行の数も照らす"] = True
        finally:
            位p.write_text(元の位, encoding="utf-8")
        当 = "行の位置は 0 行で、読み取りは 1 行" in 止め and 外す == "IndexError"
        ok &= 当
        print(f"  {'○' if 当 else '×'} 行の位置の行が [] の欄は落ちずに止める（{止め[:40]}）・直しを外すと {外す}（D-309）")
        # 本人の下線の直し（D-265・確認画面の /下線 が書く）: 塊の答えはその行の区間に・AI の塊で下線より先・このままは変えない・同じ検査
        def 本人で(直す, 下げる=None, 赤=None):
            (答案 / "下線を下げる.json").unlink(missing_ok=True)
            if 下げる:
                (答案 / "下線を下げる.json").write_text(json.dumps({"下げる": [{"指摘ID": "指1", "方法": "塊で下線", "塊": 下げる, "理由": "作り話"}]}, ensure_ascii=False), encoding="utf-8")
            (答案 / "下線の直し.json").write_text(json.dumps({"直す": 直す}, ensure_ascii=False), encoding="utf-8")
            if 赤:
                (答案 / "赤入れ.json").write_text(json.dumps(赤, ensure_ascii=False), encoding="utf-8")
            try:
                return 求める(答案)
            except SystemExit as ex:
                return str(ex)
            finally:
                (答案 / "下線の直し.json").unlink(missing_ok=True)
                (答案 / "赤入れ.json").write_text(json.dumps({"指摘": [{"指摘ID": "指1", "対象": {"欄ID": "1", "始め": [0, 3], "終わり": [0, 5], "文字列": "bb"}}]}, ensure_ascii=False), encoding="utf-8")
        項 = lambda 答え="塊", 塊=(2, 3), 字=(3, 5), 文字列="bb", i="指1": {"指摘ID": i, "行": 0, "字": list(字), "文字列": 文字列, "区間": [0.2, 0.3], "答え": 答え, **({"塊": list(塊)} if 答え == "塊" else {})}
        (答案 / "下線を下げる.json").unlink(missing_ok=True)
        元 = 求める(答案)
        本 = 本人で([項()])
        先 = 本人で([項()], 下げる=[[0, 2, 2]])
        まま = 本人で([項("このまま")])
        二つ = {"指摘": [{"指摘ID": "指1", "対象": {"欄ID": "1", "始め": [0, 3], "終わり": [0, 5], "文字列": "bb"}},
                         {"指摘ID": "指2", "対象": {"欄ID": "1", "始め": [0, 6], "終わり": [0, 8], "文字列": "cc"}}]}
        悪い = [本人で([項(文字列="bx")]), 本人で([項(塊=(数, 数))]), 本人で([項(塊=(2, 数))]), 本人で([項(塊=(3, 2))]), 本人で([項(答え="ちがう")]), 本人で([項(塊=(2, 3))], 赤=二つ)]
        globals()["本人の直しを使う"] = False
        try:
            外 = 本人で([項()])
        finally:
            globals()["本人の直しを使う"] = True
        globals()["端の塊も見る"] = False
        try:
            端外 = 本人で([項(塊=(2, 数))])
        finally:
            globals()["端の塊も見る"] = True
        k0 = lambda r: r["指摘"][0]["区間"][0] if isinstance(r, dict) else None
        当 = (isinstance(本, dict) and abs(k0(本)["x0"] * 595 - 140) < 3 and abs(k0(本)["x1"] * 595 - 260) < 3 and k0(本)["境界"].get("本人が塊で選んだ") == [2, 3]
              and "下線の直し" in 本["入力"] and "下線の直し" not in 元["入力"] and 本["指摘"][0].get("本人が直した区間")
              and isinstance(先, dict) and k0(先)["境界"].get("本人が塊で選んだ") == [2, 3]
              and isinstance(まま, dict) and (k0(まま)["x0"], k0(まま)["x1"]) == (k0(元)["x0"], k0(元)["x1"])
              and all(isinstance(x, str) and "下線の直し.json" in x for x in 悪い)
              and isinstance(外, dict) and (k0(外)["x0"], k0(外)["x1"]) == (k0(元)["x0"], k0(元)["x1"]) and isinstance(端外, dict))
        ok &= 当
        print(f"  {'○' if 当 else '×'} 本人の下線の直し: 選んだ塊の左右になる・AI の塊で下線より先・このままは変えない・対象の字の違い／得点欄の中／終わりの塊だけ得点欄の中／逆／答えの誤り／ほかの指摘と重なるは止める "
              f"{[isinstance(x, str) for x in 悪い]}・ファイルがなければ 位置.json の入力も前と同じ・直しを外すと使われない（D-265）")
    # A-2 の英文で見つかった所（文字認識なしで確かめられる部分）
    字 = 幅のない字を置く([("a", 10, 20), (" ", 0, 0), ("b", 30, 40)])
    当 = 字[1][1:] == (20, 30)
    ok &= 当
    print(f"  {'○' if 当 else '×'} 英文の空白（文字認識が位置 0 で返す）を前後の字の間に置く: {字[1]}")
    # 行の右側しか読めないとき（不具合メモ 25・作り話の文）: 読めなかった語の1字が読めた所の字に偶然対応しても使わない
    文 = "The quick fox jumps over dogs."
    認識 = "ah over dogs."
    字 = []
    x = 400
    for c in 認識:
        字.append((c, x, x) if c == " " else (c, x, x + 10))
        x += 0 if c == " " else 10
    字 = 幅のない字を置く(字)
    bl = difflib.SequenceMatcher(None, 文, 認識, autojunk=False).get_matching_blocks()
    残り = 頼れる対応(bl, 字, len(文), 0, 540)
    当 = any(a == 1 for a, b, n in bl if n) and not any(a < 19 for a, b, n in 残り) and any(a >= 19 for a, b, n in 残り)
    ok &= 当
    print(f"  {'○' if 当 else '×'} 行の一部しか読めないとき、離れた所の1字の偶然の対応は使わない: {[(a, n) for a, b, n in 残り]}")
    pos = [None] * len(文)
    for a, b, n in 残り:
        for k in range(n):
            pos[a + k] = (字[b + k][1], 字[b + k][2])
    埋 = 間を埋める(文, pos, 0, 540)
    当 = all(埋[k][1] <= 420 for k in range(19)) and abs(埋[4][1] - 埋[4][0] - (420 / 19)) < 1e-6   # 読めた所は空白（420）から
    ok &= 当
    print(f"  {'○' if 当 else '×'} 対応しない字は行の頭から読めた所の手前までの間に等分する（The の終わり {round(埋[2][1])}）")
    # 上の行の字の尾が垂れている読めない行（不具合メモ 30・作り話の用紙）: 行の筆跡の左右に数えない。
    # この行の背の高い字（上の罫線の際から下まで続く）は除かない。よく読めた行（上の行を除く=False）は今までどおり
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.draw_line((60, 200), (535, 200), width=0.8)
    page.draw_line((60, 240), (535, 240), width=0.8)
    page.insert_text((70, 236), "abc def", fontsize=16)
    page.draw_line((400, 185), (400, 211), width=1.5)     # 上の行の g の尾（帯の上の端から 1/4 まで）
    行 = {"上": [200 / 842, 0], "下": [240 / 842, 0]}
    枠 = [60 / 595, 150 / 842, 535 / 595, 250 / 842]
    絵 = 行の絵(page, 枠, 行)
    前 = 絵.fx(絵.筆跡の左右()[1]) * 595
    絵.上の行を除く = True
    後 = 絵.fx(絵.筆跡の左右()[1]) * 595
    高さ = 下線の高さ(絵, *絵.筆跡の左右())
    page.draw_line((300, 203), (300, 228), width=1.5)     # この行の背の高い字（帯の上の端から真ん中より下まで。9割を超えると印刷の縦線とみなされる）
    絵2 = 行の絵(page, 枠, 行)
    絵2.上の行を除く = True
    背 = 絵2.fx(絵2.筆跡の左右()[1]) * 595
    当 = 前 > 395 and 後 < 150 and 背 > 295 and -0.006 < 高さ < 0
    ok &= 当
    print(f"  {'○' if 当 else '×'} 読めない行は上の行の字の尾を左右に数えない（右端 {前:.0f} → {後:.0f}pt・背の高い字は残す {背:.0f}pt・下線の差 {高さ:.4f}）")
    # 今週の不具合メモ 30 の続き・32（作り話の用紙・文字認識なしで確かめられる部分）
    # ① 読めない英文の行は、語の境がはっきり見えれば語の切れ目で置く。はっきりしなければ使わない
    def 英文の行(書く: str):
        d = fitz.open()
        pg = d.new_page(width=595, height=842)
        pg.draw_line((60, 200), (535, 200), width=0.8)
        pg.draw_line((60, 240), (535, 240), width=0.8)
        pg.insert_text((70, 234), 書く, fontsize=16)
        return d, pg
    d, pg = 英文の行("We can watch at the game")
    絵 = 行の絵(pg, 枠, 行)
    l, r = 絵.筆跡の左右()
    文 = "We can watch at the game"
    pos = 語の切れ目で置く(絵, 文, l, r)
    at0 = 70 + fitz.get_text_length("We can watch ", fontsize=16)
    at1 = at0 + fitz.get_text_length("at", fontsize=16)
    x0, x1 = 絵.fx(pos[13][0]) * 595, 絵.fx(pos[14][1]) * 595
    当 = pos is not None and abs(x0 - at0) < 2.5 and abs(x1 - at1) < 2.5
    ok &= 当
    print(f"  {'○' if 当 else '×'} 読めない英文の行は語の切れ目で置く（at は {x0:.0f}〜{x1:.0f}pt・本当は {at0:.0f}〜{at1:.0f}pt）")
    d, pg = 英文の行("Wecanwatch at thegame")
    絵 = 行の絵(pg, 枠, 行)
    当 = 語の切れ目で置く(絵, 文, *絵.筆跡の左右()) is None
    ok &= 当
    print(f"  {'○' if 当 else '×'} 語の数だけ切れ目がはっきり見えないとき（語が続けて書いてある）は語の切れ目で置かない")
    d, pg = 英文の行("We can watch at thegame")
    絵 = 行の絵(pg, 枠, 行)
    当 = 語の切れ目で置く(絵, 文, *絵.筆跡の左右()) is None
    ok &= 当
    print(f"  {'○' if 当 else '×'} 最後の2語だけ続けて書いてあるとき（語の数 − 1 番目の切れ目が字の間の切れ目とほぼ同じ幅）は語の切れ目で置かない")
    d, pg = 英文の行("and being    realyyoung        .")
    絵 = 行の絵(pg, 枠, 行)
    当 = 語の切れ目で置く(絵, "and being realy young.", *絵.筆跡の左右()) is None
    ok &= 当
    print(f"  {'○' if 当 else '×'} 終わりの「.」だけ離れ、2語が続けて書いてあるとき（塊の幅が字の数に見合わない）は語の切れ目で置かない（答案04）")
    # ② 欄の枠の際の、少し傾いて2〜3列に分かれた印刷の縦線は筆跡に数えない。際でも行の高さに届かない手書きの線は数える
    d, pg = 英文の行("abc")
    pg.draw_line((533.5, 200), (534.3, 240), width=0.5)   # 帯の中で 3 列にまたがる傾き（答案05 の得点欄の線と同じくらい）
    絵 = 行の絵(pg, 枠, 行)
    右端 = 絵.fx(絵.筆跡の左右()[1]) * 595
    pg.draw_line((528, 206), (528, 226), width=1.0)
    絵2 = 行の絵(pg, 枠, 行)
    右端2 = 絵2.fx(絵2.筆跡の左右()[1]) * 595
    当 = 右端 < 120 and 525 < 右端2 < 532
    ok &= 当
    print(f"  {'○' if 当 else '×'} 枠の際の傾いた印刷の縦線は筆跡に数えない（右端 {右端:.0f}pt）・際の手書きの線は数える（{右端2:.0f}pt）")
    # ③ よく読めた行でも、行の端の小さな字の尾（上の罫線の際の点）は数えない（大きな尾は今までどおり・上の 30 の試しの「前」）
    d, pg = 英文の行("abc")
    pg.draw_line((300, 199), (300, 205), width=1.0)
    絵 = 行の絵(pg, 枠, 行)
    右端 = 絵.fx(絵.筆跡の左右()[1]) * 595
    当 = 右端 < 120
    ok &= 当
    print(f"  {'○' if 当 else '×'} よく読めた行の端の小さな字の尾は数えない（右端 {右端:.0f}pt）")
    # ④ D-147（ハイパー英作文の不具合メモ 1）: 行の全部を引いた指摘の下線は、字の終わりより右の離れた紙の点・上の行の字の尾まで
    # 伸ばさない。離れていても字（墨の多いかたまり）は残す。切り替えを外すと今までどおり点まで伸びる（落ちる）
    global 行全体の右のごみを除く
    d, pg = 英文の行("abc def.")
    pg.draw_circle((400, 232), 0.6, color=(0, 0, 0), fill=(0, 0, 0))        # 紙の点
    pg.draw_line((450, 199), (452, 214), width=1.5)                          # 上の行の字の尾（帯の上の端から真ん中より上まで）
    絵 = 行の絵(pg, 枠, 行)
    点 = 絵.fx(絵.行全体の左右()[1]) * 595
    行全体の右のごみを除く = False
    外す = 絵.fx(絵.行全体の左右()[1]) * 595
    行全体の右のごみを除く = True
    d, pg = 英文の行("abc def                                  xyz")
    絵 = 行の絵(pg, 枠, 行)
    字 = 絵.fx(絵.行全体の左右()[1]) * 595
    字の終わり = 70 + fitz.get_text_length("abc def.", fontsize=16)
    当 = abs(点 - 字の終わり) < 3 and 外す > 445 and abs(字 - 絵.fx(絵.筆跡の左右()[1]) * 595) < 0.5 and 字 > 250
    ok &= 当
    print(f"  {'○' if 当 else '×'} 行の全部を引いた下線は離れた点・上の行の尾まで伸ばさない（右端 {点:.0f}pt・字の終わり {字の終わり:.0f}pt・"
          f"切り替えを外すと {外す:.0f}pt）・離れた字は残す（{字:.0f}pt）")
    # 今週の不具合メモ 39（作り話の用紙）: 下の罫線が欄の枠の左（60pt）より左（40pt）から始まり、字が罫線の頭（45pt）から
    # 書かれた行は、切り抜きの左（54pt）を広げて字の頭を筆跡の左に数え、下線の左の限りも字の頭まで。
    # 印刷の番号の四角が切り抜きの左にかかっても、罫線が枠の左から始まる行は広げない（今までどおり）
    def 罫線の行(罫線の左: float):
        d = fitz.open()
        pg = d.new_page(width=595, height=842)
        pg.draw_line((罫線の左, 200), (535, 200), width=0.8)
        pg.draw_line((罫線の左, 240), (535, 240), width=0.8)
        return d, pg
    d, pg = 罫線の行(40)
    pg.draw_line((45, 232), (68, 214), width=1.5)   # 行の頭の字（切り抜きの左 54pt をまたぐ）
    pg.insert_text((72, 234), "bcdef", fontsize=16)
    絵 = 行の絵を作る(pg, 枠, 行)
    左, 限り = 絵.fx(絵.筆跡の左右()[0]) * 595, 絵.左の限り * 595
    元 = 行の絵(pg, 枠, 行)
    元の左 = 元.fx(元.筆跡の左右()[0]) * 595
    d, pg = 罫線の行(40)
    pg.draw_line((42, 232), (50, 214), width=1.5)   # 行の頭の字が切り抜きの左（54pt）より完全に左にあり、端に隙間がある
    pg.insert_text((60, 234), "bcdef", fontsize=16)
    絵3 = 行の絵を作る(pg, 枠, 行)
    左3 = 絵3.fx(絵3.筆跡の左右()[0]) * 595
    d, pg = 罫線の行(60)
    pg.draw_rect(fitz.Rect(40, 212, 56, 236), width=1.0)   # 印刷の設問番号の四角（罫線の始まりより左）
    pg.insert_text((62, 234), "abc", fontsize=16)
    絵2 = 行の絵を作る(pg, 枠, 行)
    当 = 44 <= 左 <= 46.5 and 限り <= 左 and 元の左 > 53 and 41 <= 左3 <= 43.5 and 絵2.box == 行の絵(pg, 枠, 行).box and abs(絵2.左の限り * 595 - 60) < 0.01
    ok &= 当
    print(f"  {'○' if 当 else '×'} 罫線の頭から枠の左の外に書いた行は切り抜きを広げる（筆跡の左 {元の左:.0f} → {左:.1f}pt・限り {限り:.1f}pt・"
          f"頭の字が切り抜きより完全に左 {左3:.1f}pt）・印刷の番号の四角がかかる行は広げない")
    # A-12 予行演習（D-096）: 行の頭に印刷の書き出しがある行は、切り抜きと下線の左の限りを印刷の右から始める
    d, pg = 罫線の行(60)
    pg.insert_text((62, 234), "It was", fontsize=12)   # 印刷の書き出し（62〜約115pt）
    pg.draw_line((150, 232), (170, 214), width=1.5)        # 生徒の字
    pg.insert_text((175, 234), "make", fontsize=16)
    e頭 = {"枠": 枠, "行の頭の印刷": [{"行": 0, "右": 120 / 595, "文": "It was"}]}
    絵4 = 行の絵を選ぶ(pg, e頭, 行, 0)
    左4, 限り4 = 絵4.fx(絵4.筆跡の左右()[0]) * 595, 絵4.左の限り * 595
    無し = 行の絵を選ぶ(pg, {"枠": 枠}, 行, 0)
    左0 = 無し.fx(無し.筆跡の左右()[0]) * 595
    当 = 148 <= 左4 <= 152 and 限り4 >= 120 and 左0 < 70
    ok &= 当
    print(f"  {'○' if 当 else '×'} 行の頭の印刷: 筆跡の左は生徒の字から（{左4:.1f}pt・限り {限り4:.1f}pt）・印刷を書かなければ印刷から（{左0:.1f}pt）")
    # D-249（黄金の読解法 第3回）: 英文の最後の行の右に刷られた【 】の指示（行の終わりの印刷）は、筆跡の右に数えない
    global 行の終わりの印刷を見る
    d, pg = 罫線の行(60)
    pg.insert_text((62, 234), "for many years.", fontsize=12)       # 英文の最後の行（62〜約140pt）
    pg.insert_text((300, 234), "[( ) 2]", fontsize=12)               # 指示（作り話・300〜約340pt）
    e終 = {"枠": 枠, "行の終わりの印刷": [{"行": 0, "枠": [295 / 595, 220 / 842, 350 / 595, 238 / 842], "文": "【( )2つ】"}]}
    右5 = (lambda 絵: 絵.fx(絵.筆跡の左右()[1]) * 595)(行の絵を選ぶ(pg, e終, 行, 0))
    行の終わりの印刷を見る = False
    try:
        右6 = (lambda 絵: 絵.fx(絵.筆跡の左右()[1]) * 595)(行の絵を選ぶ(pg, e終, 行, 0))
    finally:
        行の終わりの印刷を見る = True
    当 = 右5 < 160 and 右6 > 300
    ok &= 当
    print(f"  {'○' if 当 else '×'} 行の終わりの印刷（【 】の指示）: 筆跡の右は英文の終わり（{右5:.1f}pt）・直しを外すと指示まで（{右6:.1f}pt）")
    # 今週の不具合メモ 37（文字認識なし: 読み直しと隙間を作り話に差し替える）。字 i は x = 50i〜50i+50、隙間は字の境
    class 仮の絵:
        def __init__(self, 隙, 全=None): self.隙, self.全 = 隙, 全
        def 筆跡の左右(self): return (0, 1000)
        def 行全体の左右(self): return self.全 or self.筆跡の左右()
    g = globals()
    元 = (g["隙間"], g["読み直す"])
    def 端(文, s, e, 隙, 読み, 対応, pos=None, 全=None):
        g["隙間"] = lambda 絵: 絵.隙
        g["読み直す"] = lambda page, 絵, X0, X1, tmp: 読み(X0, X1)
        try:
            return 端を選ぶ(None, 仮の絵(隙, 全), 文, s, e, pos or [(50 * i, 50 * i + 50) for i in range(len(文))], None, None, 対応)
        finally:
            g["隙間"], g["読み直す"] = 元
    # ① 始め: 1字前（て）を含む読みのほうが、正しい始めの読み（頭の字を 3 と読む）より似て見える。前の字が対応していれば その真ん中を越えない
    文 = "窓あてみる。と"
    読 = lambda X0, X1: "てみる。" if X0 <= 100 else "3る。" if X0 <= 150 else "る。"   # noqa: E731
    前, 後 = 端(文, 3, 6, [100, 150, 200, 300], 読, frozenset())[0], 端(文, 3, 6, [100, 150, 200, 300], 読, frozenset(range(7)))[0]
    当 = 前 == 100 and 後 == 150
    ok &= 当
    print(f"  {'○' if 当 else '×'} 漢字かなの行: 対応した前の字の真ん中を越えて始めない（対応を見ないと {前}・見ると {後}・本当は 150）")
    # ② 終わり: 後ろの字（で）まで含む読みがいちばん似て見える。最後の字の真ん中より手前・後ろの字の真ん中より先は使わない
    文 = "えにカナダでは"
    読 = lambda X0, X1: "カナ" if X1 <= 200 else "カ1ダ" if X1 <= 250 else "カナダで"   # noqa: E731
    前, 後 = 端(文, 2, 5, [100, 200, 250, 300], 読, frozenset())[1], 端(文, 2, 5, [100, 200, 250, 300], 読, frozenset(range(7)))[1]
    当 = 前 == 300 and 後 == 250
    ok &= 当
    print(f"  {'○' if 当 else '×'} 漢字かなの行: 最後の字に届き、後ろの字の真ん中を越えない（対応を見ないと {前}・見ると {後}・本当は 250）")
    # D-197: 位置の見積もりが縮み、選んだ始め（140）がどの終わりの候補（110・140）より右 → 前は max() の空で落ちた。左の始めから選び直す
    global 終わりのない始めを選び直す
    文 = "xxabyy"
    pos = [(0, 50), (50, 100), (100, 105), (105, 110), (110, 250), (250, 300)]
    読 = lambda X0, X1: "ab" if X0 >= 140 else "xab"   # noqa: E731
    try:
        x = 端(文, 2, 4, [140], 読, frozenset(), pos)
        落ちない = True
    except ValueError:
        x, 落ちない = None, False
    終わりのない始めを選び直す = False
    try:
        端(文, 2, 4, [140], 読, frozenset(), pos)
        外すと落ちる = False
    except ValueError:
        外すと落ちる = True
    終わりのない始めを選び直す = True
    当 = 落ちない and x[0] == 100 and x[1] > x[0] and 外すと落ちる
    ok &= 当
    print(f"  {'○' if 当 else '×'} 始めがどの終わりの候補より右（D-197・ハイレベル英作文part2）: 落ちずに左の始めから選び直す {x}・直しを外すと落ちる {外すと落ちる}")
    # ③ 読めない行（対応なし）: 等分の位置が1字前にずれ、どの候補の読みも前の字（を）で始まる → 右の隙間へ進める
    文 = "道をあるく"
    読 = lambda X0, X1: "をあるく" if X0 < 125 else "あるく"   # noqa: E731
    pos = [(50 * i - 40, 50 * i + 10) for i in range(5)]   # 本当より 0.8 字ずつ左（本当の「あ」の始めは 130・始めの候補は 110 まで）
    x = 端(文, 2, 5, [25, 50, 75, 100, 130, 300], 読, frozenset(), pos)[0]
    当 = x == 130
    ok &= 当
    print(f"  {'○' if 当 else '×'} 読めない行: 選んだ始めの読みに前の字がはみ出せば、右の隙間へ進める（始め {x}・本当は 130）")
    # ④ 英文: 外の隣が空白なら、空白を飛ばした先の字の真ん中が境（空白の箱の右端で絞ると語の最後の字に届かない・答案10 の印刷の英文）
    文 = "a duck Ox"
    pos = [(0, 40), (40, 50), (50, 100), (100, 150), (150, 200), (200, 250), (250, 260), (260, 310), (310, 360)]
    読 = lambda X0, X1: "duc" if X1 < 270 else "duck" if X1 <= 300 else "duck O"   # noqa: E731
    x = 端(文, 2, 6, [45, 230, 280, 330], 読, frozenset(range(9)), pos)[1]
    当 = x == 280
    ok &= 当
    print(f"  {'○' if 当 else '×'} 英文: 外の隣が空白なら空白の先の字の真ん中まで終わりの候補にする（終わり {x}・本当は 280）")
    # ⑤ D-161（ハイパー長文の不具合メモ 4）: 行の途中から行の終わりまでの区間は、右を 行全体の左右 の右（字の終わり 300）で止める。
    # 切り替えを外すと筆跡の右の端（1000・得点欄の角など）まで伸びる。行全体の右が始めより左（最後の短い語をごみと見た）なら、
    # 対応した最後の字の右（300）まで戻し、対応もなければ今までの右（1000）に戻す（落ちない）
    global 行末までの右のごみを除く
    文 = "abcdef"
    読 = lambda X0, X1: "def"   # noqa: E731
    止め = 端(文, 3, 6, [150], 読, frozenset(), 全=(0, 300))[1]
    行末までの右のごみを除く = False
    外す = 端(文, 3, 6, [150], 読, frozenset(), 全=(0, 300))[1]
    行末までの右のごみを除く = True
    戻す = 端(文, 3, 6, [150], 読, frozenset(), 全=(0, 120))[1]
    対応で = 端(文, 3, 6, [150], 読, frozenset({5}), 全=(0, 120))[1]
    始め = 端(文, 3, 6, [150], 読, frozenset(), 全=(0, 300))[0]
    当 = 止め == 300 and 外す == 1000 and 戻す == 1000 and 対応で == 300 and 始め == 150
    ok &= 当
    print(f"  {'○' if 当 else '×'} 行の途中から行の終わりまでの下線は字の終わりで止める（{止め}・切り替えを外すと {外す}）・"
          f"行全体の右が始めより左なら対応した最後の字まで（{対応で}）・対応もなければ今までの右（{戻す}）")
    # ⑥ D-161（英語基礎演習2 の答案03）: 同じ行で順に並ぶ2つの語句の下線が重なれば、前の右を後の左に詰める（読み直しで末尾が欠けない）。
    # 前の右を詰めると最後の字が欠けるなら、後の左を前の右に詰める。切り替えを外すと重なったまま（組版が間で切るか止める）
    global 隣の重なりを詰める
    class 仮の行の絵:
        def X(self, f): return f
    def 詰める(読み):
        記たち = [{"欄ID": "q", "区間": [{"行": 0, "字": [0, 3], "x0": 0, "x1": 170, "読み直し": "abce", "境界": {}}]},
                  {"欄ID": "q", "区間": [{"行": 0, "字": [4, 8], "x0": 150, "x1": 300, "読み直し": "efgh", "境界": {}}]}]
        g["読み直す"], 元の高さ = (lambda page, 絵, X0, X1, tmp: 読み(X0, X1)), g["下線の高さ"]
        g["下線の高さ"] = lambda 絵, X0, X1: 0.0
        try:
            重なりを詰める(記たち, {"q": {"行": ["abc efgh"], "ページ": 1}}, {("q", 0): 仮の行の絵()}, [None], None)
        finally:
            g["読み直す"], g["下線の高さ"] = 元[1], 元の高さ
        return 記たち[0]["区間"][0]["x1"], 記たち[1]["区間"][0]["x0"]
    右で = 詰める(lambda X0, X1: "abc" if X1 <= 150 else "efgh" if X0 >= 150 else "abce")
    左で = 詰める(lambda X0, X1: "ab" if X1 <= 150 else "efgh" if X0 >= 150 else "abce")
    隣の重なりを詰める = False
    外す = 詰める(lambda X0, X1: "abc")
    隣の重なりを詰める = True
    当 = 右で == (150, 150) and 左で == (170, 170) and 外す == (170, 150)
    ok &= 当
    print(f"  {'○' if 当 else '×'} 同じ行の隣の語句の下線が重なれば前の右を詰める（{右で}）・前の最後の字が欠けるなら後の左を詰める（{左で}）・"
          f"切り替えを外すと重なったまま（{外す}）")
    # ⑦ D-188 追い: 行の中の空き（全角の空白3つ）の下線は、筆跡のない列のいちばん長い続き。文字認識は空きの次の字（が）の箱を
    # 空きの頭まで広げて返す（字の箱: と 100〜140・が 140〜240・あ 240〜265）。本当の空きは 141〜215（が の筆跡は 215 から）
    global 空きの区間を見る
    文 = "日と　　　があ"
    箱 = [(60, 100), (100, 140), None, None, None, (140, 240), (240, 265)]
    箱 = 間を埋める(文, 箱, 60, 265)
    絵の = 仮(list(range(62, 98)) + list(range(102, 141)) + list(range(215, 238)) + list(range(242, 264)))
    空 = 空きの区間(絵の, 文, 箱, 2, 5)
    今まで = (箱[2][0], 箱[4][1])
    空きの区間を見る = False
    外す = 空きの区間(絵の, 文, 箱, 2, 5)
    空きの区間を見る = True
    当 = 空 == (141, 215) and 空きの区間(絵の, 文, 箱, 5, 7) is None and 外す is None and 今まで[1] - 今まで[0] < 1
    当 = 当 and 空きの高さの区間(箱, 2, 5) == (100, 240)
    ok &= 当
    print(f"  {'○' if 当 else '×'} 行の中の空きの下線は筆跡のない所（{空}・本当は (141, 215)・字の箱のままだと {今まで}・切り替えを外すと {外す}）・字のある対象は今までどおり")
    当 = not 境界("kitchen", "ka sun")["合格"] and 境界("river", "RivEr")["合格"] and 境界("the window", "The window")["合格"]
    ok &= 当
    print(f"  {'○' if 当 else '×'} 境界: 端の字が偶然合うだけ（kitchen と ka sun）は不合格、大文字・小文字の違いは合格")
    print("試す:", "合格" if ok else "不合格")
    return 0 if ok else 1


def main() -> int:
    if sys.argv[1:] == ["--試す"]:
        return 試す()
    if len(sys.argv) == 4 and sys.argv[1] == "塊":
        for li, 語, n, p in 塊を見る(Path(sys.argv[2]), sys.argv[3]):
            print(f"行{li} 対象「{語}」塊 {n} 個: {p}")
        return 0
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    答案 = Path(sys.argv[1])
    位置 = 求める(答案)
    端の印 = 句読点の端(答案, 位置)   # D-389: 境界 ③ の候補（止めない）
    (答案 / "位置.json").write_text(json.dumps(位置, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    重ねて見る(答案, 位置)
    落ち = 0
    for 記 in 位置["指摘"]:
        for k in 記["区間"]:
            ok = k["境界"]["合格"]
            落ち += not ok
            print(f"  {'○' if ok else '×'} {記['指摘ID']} 行{k['行']} 字{k['字']} 認識 {k['行の認識']}")
    for 記 in 位置["指摘"]:
        if 記.get("下げた"):
            print(f"  下げた {記['指摘ID']}: {記['下げた']['方法']}（行 {記['下げた']['行']}）")
    for x in 端の印:
        print(f"  印 端の候補 {x}")
    print(f"位置.json: 指摘 {len(位置['指摘'])}・区間 {sum(len(x['区間']) for x in 位置['指摘'])}・境界の不合格 {落ち}・下げた "
          f"{sum(1 for x in 位置['指摘'] if x.get('下げた'))}・端の候補 {len(端の印)}。作業/位置_p<n>.png を自分で見る（境界の不合格は止めではない・手順書 06 の境界・D-094）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
