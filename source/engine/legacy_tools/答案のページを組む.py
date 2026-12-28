#!/usr/bin/env python3
"""答案のページを組み、続きのページと合わせて返却PDFにする（工程8・9・段階2 項目5・設計 §7b）。

順番（main）: 受け渡しの検査 → 2回目の確かめ（D-154）→ 赤入れの凍結と意味の点検（D-380）→ 組む。
組む の中（コードの順・手順書 06 の 2 と同じ）: 配置（下線・記号）→ 通しの番号の置き場 → 説明の置き場と段 → 段が下がった設問の置き直し（D-212）
→ 続きのページ（`続きのページを組む.py --段`）→ 記号と「→○ページに続く」→ 描く → 合体 → 検査。
- 記号（ア）（イ）は 続き.json の「記号」が正（D-032）。配置は記号の字の幅だけを使う（カタカナ1字で幅は同じ）。
- 下線は 位置.json（`書き込み位置を求める.py`）。手書きの答案なので、両端の縦線と折り返しの「＞」を付ける（§7b-4）。
- 記号と点数は1つにまとめて下線に付ける。候補の順に試し、筆跡（200dpi で 20 画素以下）・置いた物・用紙の欄と重ならない最初の所（§7b-2）。
- 判定印は小問番号の横（満点で良かった所を書いた設問ははなまる・部分点は △・0点は ×）。ほめ言葉の印は条件が案のままなので付けない。
- 小計は設問の得点欄、総得点は総得点欄（得点.json からだけ）。添削者の姓は --姓（なければ空けて印）。
- 説明: 設問の欄の下の空きに、指摘ごとに「（ア）点数　答案の上」を記号の順に、満点の設問は短評の本文、最後に「→○ページに続く」。
  入らなければ段2（誤りの1文）→ 段3（印だけ。説明は続きのページ）にする（D-033）。
- 講評は講評欄に、決めた字の大きさで入るか測る。入らなければ止める（書き直す・字を小さくしない・切らない）。欄が余れば印。
fitz だけ。

入力（答案フォルダ）: 読み取り.json・行の位置.json・位置.json・赤入れ.json・得点.json、課題の 基準.json
出力: 返却.pdf・配置.json・段.json（＋ 続き.pdf・続き.json）。作業/返却_p<n>.png（AI が自分で見る）

使い方: python3 道具/答案のページを組む.py <答案フォルダ> [--形 今の形|まとめた形（なければ 道具/設定.json の「返却の形」・D-404）] [--姓 <添削者の姓>（なければ 道具/設定.json）]
        python3 道具/答案のページを組む.py --講評を測る <答案フォルダ>   組版の前に、講評が講評欄に何行で入るかだけを測る（手順書 05）
        python3 道具/答案のページを組む.py --試す   作り話の用紙で 位置→組版→検査 が通り、仕込みが止まることを確かめる
"""
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import math
import fitz

ここ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ここ / "道具"))
import 赤入れ部品 as 部品  # noqa: E402
import 読めない字  # noqa: E402


def _読み込む(名, ファイル):
    spec = importlib.util.spec_from_file_location(名, ここ / "道具" / ファイル)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


材料 = _読み込む("材料", "読み取りの材料を作る.py")
得点道具 = _読み込む("得点", "得点を出す.py")
RED = 部品.RED
FONT = 部品.フォントの場所()
MARK = 部品.MARK_SIZE
PAD = 1.0
SLIDE_STEP, SLIDE_MAX = 3.0, 8
INK_MAX = 部品.INK_MAX_PX
縦の筋を除く = True   # D-357: スキャンの縦の筋（ページの上から下までの細い線）を筆跡に数えない。--試す では False にして止まることを見る
自分の下線が横切るのは最後 = True   # D-320（2026-12-10 の案件の不具合メモ 10）: 「罫線が字を横切る」の妥協の候補のうち、自分の下線が字を横切る物（取り消し線に見える）は使わず、ほかのどの置き方もだめなときだけ使う。--試す では False にして、直しを外すと自分の下線の上に置くことを見る
上の空きの上限 = 20.0   # D-320: 字の上の空きに置くとき、上の罫線からさらに上へ行ってよい高さ（pt）
ほかの行の下線のそばは席へ = True   # C5 案5（D-319）: ほかの行の指摘の下線のほうが近い記号と点数の候補は使わず、専用の席に取っておく（ほかに置き場がなければ席に置いて印）
上の下線から = 6.0   # 記号と点数の箱は、上の行のほかの指摘の下線から 6pt 以上離す（近いと上の行の記号に見える・今週の不具合メモ 33）
下の下線から = 10.0  # 記号と点数の箱は、別の行のほかの指摘の下線のすぐ上（10pt 未満）に置かない（その下線の記号に見える・㉒・D-115。全答案で今は 6.4pt の1つ・次は 12.6pt）
右の筆跡から離す = True  # D-176。記号と点数の箱の右の外（中ほどの帯・右の筆跡の幅 pt）に筆跡（字の尾・点）があれば、左右に接すると同じ扱い（ほかの候補を先に試し、なければ印を出して置く）。--試す では False にして、直しを外すと落ちることを見る
右の筆跡の幅 = 4.0   # D-176: 点数の数字の右（箱の右の端は数字の 1pt 右）から 4pt。ベイシック英作文の予行演習の 6-3 は g の尾が 0〜2pt にあり「−10」に見えた
下の下線を見る = True  # D-115（㉒・本人 2026-11-23「混み合っている方は少しみにくい」）。--試す では False にして、直しを外すと落ちることを見る
説明の字 = 9.0
説明の行送り = 12.6
必要な高さ = 説明の行送り + 2   # 説明の空きに1行（「→○ページに続く」）入る高さ
越える窓 = 60.0                 # 欄の下の筆跡を越えて空きを探すのは、最後の罫線の下このptまで（D-069）
右の空きを使う = True           # D-105。最後の欄の下に説明の置き場がないときだけ、欄の右の空きを使う
横に並ぶ欄をまとめる = True     # D-101。--試す では False にして、直しを外すと落ちることを見る
越えて伸ばす = True             # A-10a（D-100）。--試す では False にして、直しを外すと落ちることを見る
注記を越える = True            # D-128。--試す では False にして、直しを外すと落ちることを見る
下の空きを右へ広げる = True     # D-106。--試す では False にして、直しを外すと落ちることを見る
欄が1つでも右へ広げる = True   # D-109（㉛）。同じ設問に右まである欄がなくても、ページのいちばん右の欄の端まで広げる
帯は黒で見る = True             # D-109（㉜）。広げる帯の筆跡を1画素ずつ（g.黒）でも見る
講評の線を見る = True          # D-114（⑬）。講評の字が原本の線（講評欄の線・印刷の線）にかかれば最後の検査が止める
字数は下線なし = True          # D-114（本人 2026-11-23）。字数の減点の指摘は下線を引かず、答案の最後の字の後ろに記号と点数だけ（位置.json の 字数の後ろ）
マス目の外に置く = True         # D-109（⑱）。すき間のないマス目の行の途中の指摘は、記号と点数をマス目の上か右の外に置く
下げて置く = True               # D-136。ほかのどの置き方もだめなとき、下線の下の箱を少し（下げる上限 pt まで）下げて置く。--試す では False にして、直しを外すと落ちることを見る
二回目を見る = True             # D-154（A-13 ①）。組む前に2回目（手順書 05 の 10）の記録を見て、済んでいなければ組まない。--試す では False にして、直しを外すと落ちることを見る
判定印を離す = True             # D-143。番号の右に置いた判定印が答案の1字目に触れて見える（字まで 判定印の空き pt 未満・印の下に字があり 判定印の下の字の空き pt 未満）ときだけ、番号の左から置き直す。--試す では False にして、直しを外すと落ちることを見る
薄い鉛筆で白い縁を外す = True   # C5 案2（D-318）: 置いた記号と点数の箱に薄い鉛筆があれば白い縁を付けず、INK_MAX より多ければ印（判定印の箱も印）
上下に字を後回し = True   # C5 案4（D-317）: 判定印・ほめ言葉の印の候補で、上か下の 3pt に字がある所は後回し（どこにもなければ今までの所）
判定印の空き = 4.0              # D-143: 了承済みの写しと予行演習の判定印 424 で、字まで 3.0〜3.5pt の物が触れて見えた（4.0 以上は離れて見える）
判定印の下の字の空き = 6.0      # D-143: 印の箱の中に字（3画素以上）があるときは、字まで 6pt 未満で触れて見える（ハイレベル国公立大英語の答案03 の 1-(2)）
下げる上限 = 12.0               # D-136: 下線の下の箱を下げる上限（pt）。医学部英語の予行演習の答案03 は 10pt ほど下げて入った（行の間は約 40pt）
同じ設問の枠の遊び = 6.0        # ㉝: 欄の近くに置く1文は、同じ設問のほかの欄の枠の上の端をこれだけ（pt）越えてよい
欄ごとに説明を置く = True       # D-110（㉝）。欄が分かれた設問で段1 が入らないとき、誤りの1文をそれぞれの欄の近く（下・だめなら右）に置く
ごみの黒 = 80                   # A-10a: 空いた罫線の間のごみとして越える黒の画素の上限（予行演習の自由英作文で 26〜57）
下線のある欄は囲まない = True    # D-213。--試す では False にして、直しを外すと欄全体をかぎ括弧で囲むことを見る
余白を使い切る = True          # D-212。--試す では False にして、直しを外すと段3 のままになることを見る
一部も書く = True              # D-212。段2 も入らないとき、点の大きい指摘から入る分だけ答案の上に書く（残りは続きのページだけ）
線の高さ = 6                    # A-10a: 傾いた薄い罫線として越える高さ（黒い行の数・pt。予行演習で 4〜5）
線の列 = 0.8                    # A-10a: 傾いた薄い罫線として越える、黒のある列の割合の下限
越えたら印 = 20.0               # これより下まで越えたら印（字のはみ出しでなく生徒のメモらしい）
講評の字 = 材料.講評の字          # 講評の字と箱は読み取りの下書きの検査と同じ物（D-250）
講評の行送り = 材料.講評の行送り
余白 = 28.35            # 1cm（R-84）
かぎ括弧の候補の数 = 12   # 欄の左へ 2pt ずつ。--試す では 0 にして「置き場がない」形を作る（A-9）
括弧なしは罫線の下も = True   # D-393（通し 1214 の不具合メモ 1）。欄全体の指摘でかぎ括弧が置けず、行の字の終わりの右にも入らないとき、最後の罫線のすぐ下（かぎ括弧があるときの「かぎ括弧の下の端」と同じ高さ）の左から置く。前は「記号と点数の置き場がない」で止まった。--試す では False にして、直しを外すと止まることを見る
行の字の終わりを見る = True   # --試す だけ False にして、行の字の終わりの右に入らない形を作る（D-393）
説明なしも置き直す = True   # D-397（12-16 の案件の答案02 の 4-2・4-4）: 説明が1行も置けなかった設問も、最後に余白へ置き直す（前はこの設問だけ飛ばしていた）。どうしてもだめなら「→続く」だけでも置く。--試す では False にして前の形になることを見る
説明なしで組む = True      # D-225 先回り。説明の空きが全くない設問は、記号と点数だけにして説明は全部続きのページへ（切ると止まる）
小計を外へ置く = True      # D-225 先回り。得点欄に生徒の字があるとき、小計を得点欄のすぐ外の空きに「得点 N」と刷る（切ると止まる）
字の中の判定印を外す = True   # D-225 先回り。判定印・ほめ言葉の印が字の行の中にしか置けないとき、付けずに印（切ると最後の検査で止まる）
裁量も表を引く = True      # D-225 先回り
右の空きを狭める = True   # D-225（東大英語A）
番号をほかへ置く = True   # D-225 先回り（切ると、右下の角に書き込みがある答案は組めずに止まる）
番号を上げる上限 = 25     # 通しのページ番号を角の印刷の上へ上げるのは、角からこの pt まで（今週の不具合メモ 20）
番号の間 = 2.0            # 上げた番号と印刷の表示・筆跡の間（下と左・pt）
番号の上の間 = 0.5        # 上げた番号の上の間（上は講評欄の下の線など印刷の線。長文読解2 の最後のページはすき間が 14pt ほど・答案12）
縁の線を枠と見ない = True   # D-206。--試す では False にして、直しを外すと番号が 1cm の余白に出ること・検査が止めることを見る
番号の幅で角を見る = True   # D-120。試しでは False にして、直しを外すと落ちることを見る
下げの括弧を整える = True   # D-188 追い（本人 2026-11-28「カギカッコの高さが行の高さよりも大きい」）。行のかぎ括弧（下げた指摘）の高さを欄のふつうの行の高さ（中央）までにする（欄の1行目は上が枠の上の空きまで広い）。記号と点数の置き場は変えない（行の字の終わりの右は行が枠の端まで書かれて入らず、かぎ括弧の左は印刷の番号や「和訳：」にかかり、置き場がまちまちになった）。--試す では False にして、直しを外すと落ちることを見る
番号の周りの黒 = 2        # 上げた番号の周り（番号の間を足した箱）に許す黒の画素（INK_MAX では字が触れて見える）
DPI = 200


class 止める(Exception):
    pass


小計のごみ = 4   # D-237（東大SecondA: 紙のごみ1〜3画素で判定印の横に置けず、最後の小問の右に出た）
刷った物の下を見る = True   # C5 案1（D-302）: 総得点・姓・小計を刷る所の下に薄い鉛筆の字（k200・線と点を除く）か線があれば、欄の中のほかの所へ。なければ止める
前を指す矢印に印 = True     # C5 案6（D-302）: 「→Nページに続く」の N が矢印のページより前なら印（入れば字を「→Nページ（前）に続く」に）
矢印のページの番号 = None   # C5 案6: --試す だけが差し替える（ふつうは 続きのページを組む.原本の番号）
得点欄なしに小計 = True   # D-236（本人 2026-12-01「得点欄がなくても書いた方がいいのかも？…判断は任せます」）。過去問の用紙（総得点欄だけ）で、設問の小計を判定印の横に刷る。--試す では False にする
得点欄の左から始める = True   # D-233。--試す では False にして、直しを外すと得点欄の下から始まることを見る
マス目の下も見る = True   # D-230（一橋大 2-問3: 空いたマスの行 → 印刷「150字」→ 得点欄の順に当たり、下が半ページ空いたまま説明なしになった）。--試す では False
得点欄で狭める = True   # D-201。答案のページの説明の空きが得点欄で止まったら、得点欄の左まで幅を狭めて伸ばす。--試す では False
小さな点を除く = True   # D-201。判定印・ほめ言葉の印の左右の字の検査で、帯の中の小さな点（スキャンの汚れ）を数えない。--試す では False
点の画素 = 12
表の止めを見る = True   # D-200。--試す では False にして、直しを外すと（止めの文を出さずに）落ちることを見る
罫線とページを照らす = True   # D-290（B3 案2）。--試す では False にして、直しを外すと止まらないことを見る


def 区間の罫線とページ(位置: dict, 行位: dict, 読: dict) -> list:
    """D-290（測る役 B3 の案2）: 位置.json の区間の 上の罫線・下の罫線 が 行の位置.json の（欄ID, 行）の物と同じか、指摘の ページ が欄のページと同じかを見て、
    違う物の文の並びを返す。書き込み位置を求める.py は罫線を 行の位置.json から取るので、違うのは後の工程（重なりを詰める・本人の直しを当てる・手で触る）が
    位置.json を壊したときだけ（了承済み 140 答案で 0）。"""
    欄 = {e["欄ID"]: e for e in 読["欄"]}
    出 = []
    for x in 位置["指摘"]:
        e = 欄.get(x.get("欄ID"))
        if e is None:
            continue
        if x.get("ページ") is not None and x["ページ"] != e["ページ"]:
            出.append(f"{x['指摘ID']} ページ {x['ページ']} ≠ 欄 {e['ページ']}")
        for k in x.get("区間") or []:
            if "上の罫線" not in k:
                continue
            行 = 行位.get(x["欄ID"], {}).get("行", [])
            if not (0 <= k["行"] < len(行)):
                出.append(f"{x['指摘ID']} 行 {k['行']} が欄の行の数 {len(行)} の外"); continue
            if k["上の罫線"] != 行[k["行"]]["上"] or k["下の罫線"] != 行[k["行"]]["下"]:
                出.append(f"{x['指摘ID']} 行 {k['行']} の罫線が 行の位置.json と違う")
    return 出


def 行を並べる(top: float, n: int, 横線: list) -> list:
    """説明の字の行の基準線（y）を n 本。印刷の横線が字の行（基準線の上 字の大きさ〜下 3pt）にかかるときは、その線の下へずらす。"""
    out, y = [], top + 説明の字
    for _ in range(n):
        while any(y - 説明の字 - 1 <= q <= y + 3 for q in 横線):
            q = min(q for q in 横線 if y - 説明の字 - 1 <= q <= y + 3)
            y = q + 2 + 説明の字
        out.append(y)
        y += 説明の行送り
    return out


class ページの絵:
    """200dpi の灰色の画素。罫線（行の位置の上下の線）は筆跡に数えない。"""
    def __init__(self, page: fitz.Page, 罫線: list, マス目の行=()):
        self.g = 材料.灰色(page, DPI)
        self.W, self.H = page.rect.width, page.rect.height
        self.k = DPI / 72
        self.罫線 = 罫線
        self.縦線 = self.マスの縦線(マス目の行)
        self.筋 = self.スキャンの縦の筋() if 縦の筋を除く else []   # D-357
        for x in self.筋:
            self.縦線.setdefault(x, []).append((0, self.g.h))

    def スキャンの縦の筋(self) -> list:
        """D-357: ページの内側（左右の端から 12% より内）で、ページの高さの 6 割以上が黒い細い列（幅 4 画素まで）＝スキャナの縦の筋。
        筆跡に数えない（説明・記号の置き場の検査）。用紙の枠の縦の線は端の近くにあるので入らない（全部の答案 1222 ページで当たったのは稽古の写しの 3 ページだけ・本物の案件は 0）。"""
        g = self.g
        列 = [x for x in range(int(0.12 * g.w), int(0.88 * g.w)) if sum(1 for y in range(0, g.h, 3) if g(x, y) < 128) >= 0.6 * (g.h / 3)]
        塊, out = [], []
        for x in 列:
            if 塊 and x - 塊[-1][-1] <= 1:
                塊[-1].append(x)
            else:
                塊.append([x])
        for c in 塊:
            if len(c) <= 4:
                out += list(range(c[0] - 1, c[-1] + 2))
        return out

    def マスの縦線(self, マス目の行) -> dict:
        """マス目の欄（今週の不具合メモ 2・D-076）のマスの縦線も筆跡に数えない。行（上下の罫線の間）の高さの9割以上が黒い列を
        {x: [(y0, y1)]}（画素）で持つ。マス目の行 = [(枠, 行)]（行は 行の位置.json の1行）。"""
        g, out = self.g, {}
        for 枠, r in マス目の行:
            for x in range(max(0, int(枠[0] * g.w)), min(g.w, int(枠[2] * g.w))):
                xf = x / g.w
                t, b = int(材料.線のy(r["上"], xf) * g.h), int(材料.線のy(r["下"], xf) * g.h)
                y0, y1 = t + 4, b - 4
                if y1 > y0 and sum(1 for y in range(y0, y1) if g(x, y) < 128) >= 0.9 * (y1 - y0):
                    for xx in (x - 1, x, x + 1):
                        out.setdefault(xx, []).append((t - 2, b + 2))
        return out

    def 薄い鉛筆(self, r: fitz.Rect, 縁: int = 4, 近さ: int = 2) -> int:
        """箱の中の薄い鉛筆の画素（C5 案2・D-318）: 灰色 128〜199 で、罫線の ±縁 画素・マスの縦線の外、近さ 画素以内に濃い画素（128 未満）がない物。
        濃い字のまわりのにじみと罫線の縁は数えない。"""
        g = self.g
        x0, x1 = max(0, int(r.x0 * self.k)), min(g.w, int(r.x1 * self.k))
        y0, y1 = max(0, int(r.y0 * self.k)), min(g.h, int(r.y1 * self.k))
        n = 0
        for x in range(x0, x1):
            ry = [int(材料.線のy(L, x / g.w) * g.h) for L in self.罫線]
            縦 = self.縦線.get(x, ())
            for y in range(y0, y1):
                v = g(x, y)
                if not (128 <= v < 200) or any(abs(y - q) <= 縁 for q in ry) or any(a <= y <= b for a, b in 縦):
                    continue
                if any(g(xx, yy) < 128 for xx in range(max(0, x - 近さ), min(g.w, x + 近さ + 1)) for yy in range(max(0, y - 近さ), min(g.h, y + 近さ + 1))):
                    continue
                n += 1
        return n

    def 黒(self, r: fitz.Rect) -> int:
        x0, x1 = int(r.x0 * self.k), int(r.x1 * self.k)
        y0, y1 = int(r.y0 * self.k), int(r.y1 * self.k)
        if x0 < 0 or y0 < 0 or x1 >= self.g.w or y1 >= self.g.h:
            return 10 ** 9
        n = 0
        for x in range(x0, x1):
            ry = [int(材料.線のy(L, x / self.g.w) * self.g.h) for L in self.罫線]
            縦 = self.縦線.get(x, ())
            for y in range(y0, y1):
                if self.g(x, y) < 128 and all(abs(y - q) > 2 for q in ry) and not any(a <= y <= b for a, b in 縦):
                    n += 1
        return n

    def 横に接する(self, r: fitz.Rect, 幅: float = 2.0, 下限: int = 2) -> bool:
        """記号と点数の箱の左か右の端で、箱の外の字が箱の中まで入っている（今週の不具合メモ 31: 印刷の「60字」が「−10」に接して
        「−1060字」と読めた）。端の内側 幅 pt と外側 幅 pt の帯（上下は箱の高さの中ほど・罫線とマスの縦線は数えない）の両方に、
        下限 を超える筆跡があれば接すると見る。箱の上下から入る字の尾（下の候補に上の行の g・y が垂れる）は中ほどの帯に入らない。"""
        y0, y1 = r.y0 + 0.25 * r.height, r.y1 - 0.25 * r.height
        for 内, 外 in ((fitz.Rect(r.x1 - 幅, y0, r.x1, y1), fitz.Rect(r.x1, y0, r.x1 + 幅, y1)),
                       (fitz.Rect(r.x0, y0, r.x0 + 幅, y1), fitz.Rect(r.x0 - 幅, y0, r.x0, y1))):
            if self.黒(内) > 下限 and self.黒(外) > 下限:
                return True
        return 右の筆跡から離す and self.右に筆跡が近い(r, 下限=下限)

    def 右に筆跡が近い(self, r: fitz.Rect, 下限: int = 2) -> bool:
        """記号と点数の箱の右の外 右の筆跡の幅 pt（上下は箱の高さの中ほど）に、下限 を超える筆跡がある（D-176: 箱の中は空いていても、
        点数「−1」のすぐ右に生徒の g の尾があり「−10」に見えた・ベイシック英作文の予行演習の 6-3）。用紙の枠や欄の縦線（箱の上下へ箱の高さずつ
        広げた帯の9割以上が黒い列）は字でないので数えない（了承済みの答案で、点数の右に枠の線があっても読めている）。"""
        y0, y1 = r.y0 + 0.25 * r.height, r.y1 - 0.25 * r.height
        帯 = fitz.Rect(r.x1, y0, r.x1 + 右の筆跡の幅, y1)
        n = self.黒(帯)
        if n <= 下限:
            return False
        k = self.k
        t, b = max(0, int((r.y0 - r.height) * k)), min(self.g.h, int((r.y1 + r.height) * k))
        線 = 0
        for x in range(int(帯.x0 * k), int(帯.x1 * k)):
            if b > t and sum(1 for y in range(t, b) if any(self.g(xx, y) < 128 for xx in (x - 1, x, x + 1) if 0 <= xx < self.g.w)) >= 0.9 * (b - t):
                線 += sum(1 for y in range(int(y0 * k), int(y1 * k)) if self.g(x, y) < 128)
        return n - 線 > 下限

    def 左右の字(self, r: fitz.Rect, 番号: fitz.Rect, 幅: float = 15.0) -> list[int]:
        """検査用（今週の不具合メモ 23・28）: 印の左と右、それぞれ 幅 pt の帯の薄い字まで数えた画素。番号の側は番号の枠の外だけ。
        左右の両方に字があれば（少ない側も 4 画素より多く、片方は 20 画素より多く）、印は字の行の中（語の間・字の上）に置かれている。置き場を選ぶ 黒（濃さ 128・箱の中の画素の上限）とは別の物差し"""
        左 = fitz.Rect(max(r.x0 - 幅, 余白), r.y0, r.x0, r.y1)   # 1cm の余白の外（用紙の大きな枠の線など）は見ない
        右 = fitz.Rect(r.x1, r.y0, min(r.x1 + 幅, self.W - 余白), r.y1)
        if min(r.y1, 番号.y1) > max(r.y0, 番号.y0):   # 番号と同じ高さなら、番号の側は番号の枠から 3pt 先だけ（印刷の番号の字のはしが枠から少し出る）
            if 番号.x1 <= r.x0:
                左.x0 = max(左.x0, min(r.x0, 番号.x1 + 3))
            if r.x1 <= 番号.x0:
                右.x1 = min(右.x1, max(r.x1, 番号.x0 - 3))
        out = []
        for b in (左, 右):
            out.append(self.薄い字まで(b, 線を除く=True, 点を除く=小さな点を除く) if b.width > 0.5 else 0)
        return out

    def 薄い字まで(self, r: fitz.Rect, 閾: int = 200, 線を除く: bool = False, 点を除く: bool = False) -> int:
        """箱の中の、薄い鉛筆の線まで数えた画素（灰色 閾 未満）。罫線・マスの縦線は数えない。
        線を除く: 箱の上から下まで（9割）黒い列・左から右まで黒い行も数えない（用紙の大きな枠の線・欄の枠の線）"""
        x0, x1 = max(0, int(r.x0 * self.k)), min(self.g.w, int(r.x1 * self.k))
        y0, y1 = max(0, int(r.y0 * self.k)), min(self.g.h, int(r.y1 * self.k))
        黒い = set()
        for x in range(x0, x1):
            ry = [int(材料.線のy(L, x / self.g.w) * self.g.h) for L in self.罫線]
            縦 = self.縦線.get(x, ())
            for y in range(y0, y1):
                if self.g(x, y) < 閾 and all(abs(y - q) > 2 for q in ry) and not any(a <= y <= b for a, b in 縦):
                    黒い.add((x, y))
        if 線を除く and 黒い:
            # スキャンの傾きで1画素ずれる線も1本と見る（隣の列・行と合わせて9割）。線とその両隣を除く
            列 = {xx for x in range(x0, x1) if sum(1 for y in range(y0, y1) if any(self.g(c, y) < 閾 for c in (x - 1, x, x + 1) if x0 <= c < x1)) >= 0.9 * (y1 - y0)
                  for xx in (x - 1, x, x + 1)}
            行 = {yy for y in range(y0, y1) if sum(1 for x in range(x0, x1) if any(self.g(x, c) < 閾 for c in (y - 1, y, y + 1) if y0 <= c < y1)) >= 0.9 * (x1 - x0)
                  for yy in (y - 1, y, y + 1)}
            黒い = {(x, y) for x, y in 黒い if x not in 列 and y not in 行}
        if 点を除く and 黒い:
            # D-201: 帯の中に収まる小さな点（スキャンの汚れ・帯の端に触れず 点の画素 以下のかたまり）は字と数えない（京大英語 第3回・
            # 余白の点 6 画素で「ほめ言葉の印の左右の両方に字がある」と止まった）。帯の端に触れるかたまりは字の一部（字の尾・はし）なので数える
            残り, 見た = set(), set()
            for c in list(黒い):
                if c in 見た:
                    continue
                塊, 待ち = [], [c]
                見た.add(c)
                while 待ち:
                    a, b = 待ち.pop()
                    塊.append((a, b))
                    for da in (-1, 0, 1):
                        for db in (-1, 0, 1):
                            n = (a + da, b + db)
                            if n in 黒い and n not in 見た:
                                見た.add(n)
                                待ち.append(n)
                端 = any(a in (x0, x1 - 1) or b in (y0, y1 - 1) for a, b in 塊)
                if 端 or len(塊) > 点の画素:
                    残り.update(塊)
            黒い = 残り
        return len(黒い)

    def 大きな枠の右下(self) -> tuple[float, float]:
        """用紙の大きな枠の右の縦線と下の横線（pt）。右下の角の近くだけを見る（スキャンの傾きで遠くはずれる）。
        右は黒い縦線のうちいちばん右（番号がそろうと 1cm の余白に出る線＝スキャンの縁の線は枠と見ない・D-206）、下は黒い横線のうちいちばん下。見つからなければ 1cm の余白の角。"""
        g = self.g
        def 縦の黒(x):
            ys = range(int(g.h * 0.78), int(g.h * 0.95), 2)
            return sum(1 for y in ys if any(g(xx, y) < 128 for xx in (x - 1, x, x + 1))) / len(ys)
        def 横の黒(y):
            xs = range(int(g.w * 0.55), int(g.w * 0.85), 2)
            return sum(1 for x in xs if any(g(x, yy) < 128 for yy in (y - 1, y, y + 1))) / len(xs)
        端 = min(int(g.w * 0.985), int((self.W - 余白 + 3) * self.k)) if 縁の線を枠と見ない else int(g.w * 0.985)   # 3 = 線と番号の間
        右 = next((x / self.k for x in range(端, int(g.w * 0.8), -1) if 縦の黒(x) > 0.6), self.W - 余白)
        下 = next((y / self.k for y in range(int(g.h * 0.995), int(g.h * 0.85), -1) if 横の黒(y) > 0.6), self.H - 余白)
        return 右, 下

    def 角を測り直す(self, 右: float, 下: float) -> tuple[float, float]:
        """右下の角のすぐ近くで、右の線（角の上 15〜45pt の帯で、右−20〜右+3 のうちいちばん右の黒い縦線）と、
        下の線（その右の線の左 8〜80pt の帯で、下−20〜下+6 のうちいちばん下の黒い横線）を測り直す（pt）。見つからなければ元の値（D-078）。"""
        g, k = self.g, self.k
        def 縦(x):
            ys = range(max(0, int((下 - 45) * k)), min(g.h, int((下 - 15) * k)))
            return sum(1 for y in ys if g(x, y) < 128) / max(1, len(ys))
        xs = [x for x in range(min(g.w - 1, int((右 + 3) * k)), max(0, int((右 - 20) * k)), -1) if 縦(x) > 0.6]
        右2 = xs[0] / k if xs else 右
        def 横(y):
            xx = range(max(0, int((右2 - 80) * k)), int((右2 - 8) * k), 2)
            return sum(1 for x in xx if g(x, y) < 128) / max(1, len(xx))
        ys = [y for y in range(min(g.h - 1, int((下 + 6) * k)), max(0, int((下 - 20) * k)), -1) if 横(y) > 0.6]
        return (min(右2, self.W - 余白 + 3) if 縁の線を枠と見ない else 右2), (ys[0] / k if ys else 下)

    def 横線(self, r: fitz.Rect) -> list:
        """箱の中で、横に長く続く黒（行のない罫線などの印刷）の y（pt）。"""
        out = []
        xs = range(int(r.x0 * self.k), int(r.x1 * self.k), 2)
        for y in range(max(0, int(r.y0 * self.k)), min(self.g.h, int(r.y1 * self.k))):
            if sum(1 for x in xs if self.g(x, y) < 128) > 0.3 * len(xs):
                q = y / self.k
                if not out or q - out[-1] > 2:
                    out.append(q)
        return out

    def 行たちの黒(self, 行たち: list, x0: float, x1: float) -> tuple[int, float]:
        """行に黒 で黒とされた行（pt）だけの黒の画素の数と、黒のある列の割合（欄の幅・1画素ずつ）。A-10a: ごみと傾いた薄い罫線を見分ける"""
        xs = range(int(x0 * self.k), int(x1 * self.k))
        ys = sorted({yy for y in 行たち for yy in range(int(y * self.k), int((y + 1) * self.k)) if 0 <= yy < self.g.h})
        黒, 列 = 0, 0
        for x in xs:
            n = sum(1 for yy in ys if self.g(x, yy) < 128)
            黒 += n
            列 += n > 0
        return 黒, 列 / max(1, len(xs))

    def 行に黒(self, y_pt: float, x0: float, x1: float) -> bool:
        y = int(y_pt * self.k)
        if y >= self.g.h:
            return True
        ry = [int(材料.線のy(L, (x0 + x1) / 2 / self.W) * self.g.h) for L in self.罫線]
        if any(abs(y - q) <= 2 for q in ry):
            return False
        xs = range(int(x0 * self.k), int(x1 * self.k), 2)
        黒 = sum(1 for x in xs if self.g(x, y) < 128)
        if 黒 > 0.3 * len(xs):   # 横に長く続く黒は、行のない罫線（用紙の印刷・少し傾く）。筆跡ではない
            return False
        if any(sum(1 for x in xs if self.g(x, yy) < 128) > 0.3 * len(xs) for yy in (y - 2, y - 1, y + 1, y + 2) if 0 <= yy < self.g.h):
            return False
        return 黒 > 1


def 候補(end_x, start_x, under_y, top_end, w, h):
    below = under_y + 1.5
    above = top_end + 1.2
    yield "下・終わりにそろえる", fitz.Rect(end_x - w, below, end_x, below + h)
    yield "右・下線と同じ高さ", fitz.Rect(end_x + 1.5, under_y - h + 2, end_x + 1.5 + w, under_y + 2)
    yield "上・終わりにそろえる", fitz.Rect(end_x - w, above, end_x, above + h)
    xs, x = [], end_x - w - SLIDE_STEP
    while x >= start_x - 2:
        xs.append(x)
        x -= SLIDE_STEP
    for side, y in (("下", below), ("上", above)):
        for k, x in enumerate(xs, 1):
            yield f"{side}・下線の内側{k}", fitz.Rect(x, y, x + w, y + h)
    for side, y in (("下", below), ("上", above)):
        for k in range(1, SLIDE_MAX + 1):
            x = end_x - w + k * SLIDE_STEP
            yield f"{side}・右へ{k}", fitz.Rect(x, y, x + w, y + h)


_下げる元の候補 = 候補   # D-136: 下げて置く候補は、試しで 候補 を差し替えても元の形から作る
_上の空きの元の候補 = 候補   # D-320: 字の上の空きの候補も同じ


def 引き出し候補(end_x, under_y, top_end, w, h, reach=60):
    out = []
    for y in (under_y + 1.5, top_end + 1.2, under_y - h / 2):
        x = end_x - reach
        while x <= end_x + reach:
            r = fitz.Rect(x, y, x + w, y + h)
            out.append((abs((r.x0 + r.x1) / 2 - end_x) + abs((r.y0 + r.y1) / 2 - under_y), r))
            x += SLIDE_STEP
    for _, r in sorted(out, key=lambda t: t[0]):
        yield "引き出し線", r


def 左の候補(start_x, under_y, w, h):
    """下線の左（右・下・上・引き出し線のどこにも置けないときだけ・今週の不具合メモ 33 の続き）。
    下が字の尾で埋まり、上は上の行の下線のすぐ下になる行の頭の語で、行の左の空きに置く。同じ高さを先に、次に下を左へずらす。"""
    yield "左・下線と同じ高さ", fitz.Rect(start_x - 4 - w, under_y - h + 2, start_x - 4, under_y + 2)   # 語の頭の字とつながって読めないよう 4pt 空ける
    for k in range(1, SLIDE_MAX + 1):
        x = start_x - 2 - k * SLIDE_STEP
        yield f"下・左へ{k}", fitz.Rect(x, under_y + 1.5, x + w, under_y + 1.5 + h)


def 自分の下線が横切る(rect, segs, p) -> bool:
    """記号と点数の箱の字の帯（上下の PAD+1 の内）を、自分の指摘の下線（描く線分 segs）が横切るか（D-320）。横の重なりが 1pt 以下は見ない。"""
    for pp, a, b in segs:
        if pp != p:
            continue
        x0, x1 = max(rect.x0, min(a.x, b.x)), min(rect.x1, max(a.x, b.x))
        if x1 - x0 <= 1:
            continue
        cx = (x0 + x1) / 2
        y = a.y + (b.y - a.y) * ((cx - a.x) / (b.x - a.x) if b.x != a.x else 0)
        if rect.y0 + PAD + 1 < y < rect.y1 - PAD - 1:
            return True
    return False


def 左に終わる下線(rect, 区間たち, 指摘ID, p, 行の下の罫線, W, 間=8.0):
    """左の候補の箱のすぐ左（間 pt 以内）か箱の下で、同じ行のほかの指摘の下線が終わるか（そうなら、その下線の記号に見える）。"""
    return any(ib != 指摘ID and pb == p and kb["下の罫線"] == 行の下の罫線 and rect.x0 - 間 <= kb["x1"] * W <= rect.x1
               for ib, pb, kb in 区間たち)


def 上の下線との間(rect, 区間たち, 指摘ID, p, 行の下の罫線, W, H):
    """記号と点数の箱の上の端から、真上にあるほかの指摘の下線（上の行の物）までの距離（pt）。なければ None（今週の不具合メモ 33）。
    同じ行の隣の下線と、自分の指摘の下線（2行にまたがる物も）は見ない。"""
    間 = []
    for ib, pb, kb in 区間たち:
        if ib == 指摘ID or pb != p or kb["下の罫線"] == 行の下の罫線 or kb["x1"] * W <= rect.x0 or kb["x0"] * W >= rect.x1:
            continue
        cx = (max(rect.x0, kb["x0"] * W) + min(rect.x1, kb["x1"] * W)) / 2 / W
        yk = (材料.線のy(kb["下の罫線"], cx) + kb["下線の差"]) * H
        if yk <= rect.y0 + 1:
            間.append(rect.y0 - yk)
    return min(間) if 間 else None


def _下線までの距離(rect, kb: dict, W, H) -> float:
    x0, x1 = kb["x0"] * W, kb["x1"] * W
    cx = min(max((rect.x0 + rect.x1) / 2, x0), x1) / W
    y = (材料.線のy(kb["下の罫線"], cx) + kb.get("下線の差", 0)) * H
    return math.hypot(max(rect.x0 - x1, x0 - rect.x1, 0), max(rect.y0 - y, y - rect.y1, 0))


def ほかの行の下線のほうが近い(rect, 区間たち, 指摘ID, p, W, H) -> bool:
    """記号と点数の箱から、自分の下線より、ほかの行（下の罫線が違う）の指摘の下線のほうが近いか（C5 案5）。同じ行の隣の下線と、
    自分と同じ所の下線（同じ下線の仲間）は数えない。"""
    自 = [kb for ib, pb, kb in 区間たち if ib == 指摘ID and pb == p]
    if not 自:
        return False
    鍵 = {(round(k["x0"], 4), round(k["x1"], 4), tuple(k["下の罫線"])) for k in 自}
    行 = {tuple(k["下の罫線"]) for k in 自}
    他 = [kb for ib, pb, kb in 区間たち if ib != 指摘ID and pb == p and tuple(kb["下の罫線"]) not in 行
         and (round(kb["x0"], 4), round(kb["x1"], 4), tuple(kb["下の罫線"])) not in 鍵]
    return bool(他) and min(_下線までの距離(rect, k, W, H) for k in 他) < min(_下線までの距離(rect, k, W, H) for k in 自)


def 下の下線に近い(rect, 区間たち, 指摘ID, p, 行の下の罫線, W, H):
    """記号と点数の箱が、別の行のほかの指摘の下線のすぐ上（下の下線から pt 未満）にあり、横はその下線の上か、その終わりから箱の幅の内にあるか（㉒・D-115）。
    そうなら箱はその下線の記号に見える（名大英語の予行演習の答案03 の 1-6: 上の行の記号が下の行の「。」の下線のすぐ右に入り、「。」の記号が押し出された）。
    同じ行の下線と自分の指摘の下線は見ない。"""
    for ib, pb, kb in 区間たち:
        if ib == 指摘ID or pb != p or kb["下の罫線"] == 行の下の罫線:
            continue
        kx0, kx1 = kb["x0"] * W, kb["x1"] * W
        if rect.x1 <= kx0 or rect.x0 > kx1 + rect.width:
            continue
        cx = min(max((rect.x0 + rect.x1) / 2, kx0), kx1) / W
        yk = (材料.線のy(kb["下の罫線"], cx) + kb["下線の差"]) * H
        if rect.y1 - 1 <= yk < rect.y1 + 下の下線から:
            return True
    return False


def 線にかかる(絵: ページの絵, r: fitz.Rect, 割合: float = 0.8) -> str | None:
    """原本の箱 r の中に、箱の高さの 割合 以上が黒い列（縦の線）か、箱の幅の 割合 以上が黒い行（横の線）があれば、その名（⑬・D-114）。
    罫線も数える（講評欄の中の字が欄の線・印刷にかかるかを見るため）。"""
    g, k = 絵.g, 絵.k
    x0, x1 = max(0, int(r.x0 * k)), min(g.w, int(r.x1 * k))
    y0, y1 = max(0, int(r.y0 * k)), min(g.h, int(r.y1 * k))
    if x1 - x0 < 3 or y1 - y0 < 3:
        return None
    for x in range(x0, x1):
        if sum(1 for y in range(y0, y1) if g(x, y) < 128) >= 割合 * (y1 - y0):
            return "縦の線"
    for y in range(y0, y1):
        if sum(1 for x in range(x0, x1) if g(x, y) < 128) >= 割合 * (x1 - x0):
            return "横の線"
    return None


def 上に寄せる(絵: ページの絵, rect, top_pt, bottom_pt):
    x0, x1 = int(rect.x0 * 絵.k), int(rect.x1 * 絵.k)
    y0, y1 = int((top_pt + 4) * 絵.k), int((bottom_pt - 3) * 絵.k)
    tops = []
    for x in range(max(0, x0), min(絵.g.w, x1)):
        for y in range(y0, y1):
            if 絵.g(x, y) < 128:
                tops.append(y)
                break
    if not tops:
        return rect
    nb = min(tops) / 絵.k - 1.0
    if nb - rect.height < top_pt + 0.5:
        return rect
    return fitz.Rect(rect.x0, nb - rect.height, rect.x1, nb)


def 折り返す(s, 幅, size=説明の字):
    return 部品.折り返す(s, 部品.混ぜた字体(FONT), size, 幅)   # 発音記号は別の字体の幅で（D-132）


def 講評の行(読: dict, 赤: dict, W: float, H: float):
    """講評欄・字を置く箱・折り返した行・入る行の数（組版と 講評を測る で同じ物を使う）。"""
    講 = next(u for u in 読["用紙の欄"] if u["種類"] == "講評欄")
    箱 = 材料.講評の箱(講["枠"], W, H)   # 枠から 左 4・上 15（「●講評」の印刷）・右 4・下 4 pt
    文 = "".join(赤["講評"].get(k, "") for k in ("一言への応答", "よくできた点", "誤りやすい点", "改善方法", "次回へ"))
    return 講, 箱, 折り返す(文, 箱.width, 講評の字), int(箱.height // 講評の行送り)


def 講評を測る(答案: Path) -> tuple[int, int, int]:
    """組版の前に、講評が講評欄に何行で入るかを測る（手順書 05・2026-11-16 項目6）。（行・入る行・最後の行の字）。"""
    読 = json.loads((答案 / "読み取り.json").read_text(encoding="utf-8"))
    赤 = json.loads((答案 / "赤入れ.json").read_text(encoding="utf-8"))
    r = fitz.open(材料.原本(答案, 読))[0].rect
    _, _, 行, 入る = 講評の行(読, 赤, r.width, r.height)
    return len(行), 入る, (len(行[-1]) if 行 else 0)


def 刷った物の下の字(絵: ページの絵, 箱: fitz.Rect) -> bool:
    """C5 案1: 刷る字の箱の下に、薄い鉛筆の字（k200・欄の線と小さな点を除く）か線がある"""
    return 絵.薄い字まで(箱, 200, 線を除く=True, 点を除く=True) > INK_MAX or 線にかかる(絵, 箱) is not None


def 薄い字を見る(g, r: fitz.Rect, 名: str, 物: str, 記録: dict) -> int:
    """置いた箱の薄い鉛筆の画素（C5 案2・D-318）。INK_MAX より多ければ印。旗を切ると 0（白い縁は今までどおり）。"""
    if not 薄い鉛筆で白い縁を外す:
        return 0
    n = g.薄い鉛筆(r)
    if n > INK_MAX:
        記録["印"].append(f"{名}: {物}の下に薄い字（薄い鉛筆 {n} 画素・字が読めるか画像で見る・C5 案2）")
    return n


def 上下に字(g, r: fitz.Rect, 幅: float = 3.0, 下限: int = 2) -> bool:
    """箱の上と下の 幅 pt の帯に、字（濃さ 128 未満・罫線とマスの縦線・帯いっぱいの線・小さな点を除く）が 下限 より多いか（C5 案4）。"""
    return any(g.薄い字まで(b, 閾=128, 線を除く=True, 点を除く=True) > 下限
               for b in (fitz.Rect(r.x0, r.y0 - 幅, r.x1, r.y0), fitz.Rect(r.x0, r.y1, r.x1, r.y1 + 幅)))


def 上下を避けて置く(番号: fitz.Rect, w: float, h: float, g, 置いた: list, 右端: float, 近すぎる=None, 薄い字も=False):
    """部品.番号の横に置く と同じ。薄い字も: 候補の箱（まわり 1pt も）に薄い鉛筆の字があれば、それも後回し（まとめた形だけ・D-406）。候補の箱（w×h）の上下に字があれば後回し（埋まっていると見て探し、どこにもなければ今までどおり・C5 案4）。"""
    if 薄い字も:
        def 筆跡も薄い字も(c):   # 候補の箱だけ薄い字を見る（帯は今までどおり）
            同じ大きさ = abs(c.width - w) < 0.01 and abs(c.height - h) < 0.01
            return 10 ** 6 if 同じ大きさ and (上下に字を後回し and 上下に字(g, c) or g.薄い鉛筆(c + (-1, -1, 1, 1)) > INK_MAX) else g.黒(c)
        r = 部品.番号の横に置く(番号, w, h, 筆跡も薄い字も, 置いた, 右端=右端, 近すぎる=近すぎる)
        if r is not None:
            return r
    if 上下に字を後回し:
        def 筆跡(c):
            return 10 ** 6 if abs(c.width - w) < 0.01 and abs(c.height - h) < 0.01 and 上下に字(g, c) else g.黒(c)
        r = 部品.番号の横に置く(番号, w, h, 筆跡, 置いた, 右端=右端, 近すぎる=近すぎる)
        if r is not None:
            return r
    return 部品.番号の横に置く(番号, w, h, g.黒, 置いた, 右端=右端, 近すぎる=近すぎる)


def 欄の中の置き場(絵: ページの絵, 欄: fitz.Rect, 初め: fitz.Rect, 避ける: list | None = None) -> fitz.Rect | None:
    """C5 案1: 初めの箱の下に字がなければ初めの箱。あれば欄の中（内側 3pt）で、黒も薄い字もない所を初めに近い順に。なければ None"""
    if not 刷った物の下の字(絵, 初め):
        return 初め
    w, h = 初め.width, 初め.height
    内 = fitz.Rect(欄.x0 + 3, 欄.y0 + 3, 欄.x1 - 3, 欄.y1 - 3)
    候 = [fitz.Rect(x, y, x + w, y + h) for x in [内.x0 + 2 * k for k in range(int((内.width - w) / 2) + 1)]
         for y in [内.y0 + 2 * k for k in range(int((内.height - h) / 2) + 1)]]
    候.sort(key=lambda r: abs(r.x0 - 初め.x0) + abs(r.y0 - 初め.y0))
    for r in 候:
        if any(r.intersects(o) for o in (避ける or [])):
            continue
        if 絵.黒(r) == 0 and not 刷った物の下の字(絵, r):
            return r
    return None


def 組む(答案: Path, 姓: str | None, まとめ: dict | None = None) -> dict:
    """まとめ: まとめた形（D-404・道具/まとめた形.py）が呼ぶときだけ {"別紙": 枚数}。説明と続きのページを描かず、印・点・講評だけを刷る。None なら今の形。"""
    読 = json.loads((答案 / "読み取り.json").read_text(encoding="utf-8"))
    位置欄 = json.loads((答案 / "行の位置.json").read_text(encoding="utf-8"))["欄"]
    位置 = json.loads((答案 / "位置.json").read_text(encoding="utf-8"))
    赤 = json.loads((答案 / "赤入れ.json").read_text(encoding="utf-8"))
    if まとめ is not None:
        赤["講評"] = {k: _読み込む("まとめた形", "まとめた形.py").講評の言い方(v) if isinstance(v, str) else v for k, v in 赤["講評"].items()}
    得 = json.loads((答案 / "得点.json").read_text(encoding="utf-8"))
    基p = 得点道具.基準の場所(答案, None, 読["課題ID"])
    基 = json.loads(基p.read_text(encoding="utf-8"))
    原本 = 材料.原本(答案, 読)
    doc = 部品.回転をならす(fitz.open(原本))   # 回転の印のあるページはまっすぐに置き直してから描く（D-140）
    欄 = {e["欄ID"]: e for e in 読["欄"]}
    用紙 = 読["用紙の欄"]
    得点の設問 = {s["設問ID"]: s for s in 得["設問"]}
    短評 = {s["設問ID"]: s for s in 赤["短評"]}
    位置の指摘 = {x["指摘ID"]: x for x in 位置["指摘"]}
    続き道具 = _読み込む("続き", "続きのページを組む.py")
    白紙の設問たち = 続き道具.白紙の設問たち(読)   # 白紙の指摘の点数（欄の一部だけの白紙は項目の点・D-128）

    絵 = {}
    def 絵の(p):
        if p not in 絵:
            罫線 = [L for e in 読["欄"] if e["ページ"] == p for r in 位置欄.get(e["欄ID"], {}).get("行", []) for L in (r["上"], r["下"])]
            マス目の行 = [(e["枠"], r) for e in 読["欄"] if e["ページ"] == p and e.get("マス目") for r in 位置欄.get(e["欄ID"], {}).get("行", [])]
            絵[p] = ページの絵(doc[p - 1], 罫線, マス目の行)
            if 絵[p].筋:   # D-357: 本人に見えるように印（返却PDF には原本の筋がそのまま出る）
                記録["印"].append(f"{p} ページにスキャンの縦の筋（左から {絵[p].筋[0] / 絵[p].g.w:.2f}）があり、筆跡に数えずに組んだ（返却PDF のそのページを見る・D-357）")
        return 絵[p]

    W, H = doc[0].rect.width, doc[0].rect.height
    R = lambda b: fitz.Rect(b[0] * W, b[1] * H, b[2] * W, b[3] * H)
    置いた = {p: [R(u["枠"]) for u in 用紙 if u["ページ"] == p and u["種類"] not in ("記名欄",)] for p in range(1, len(doc) + 1)}
    記録 = {"指摘": [], "判定印": [], "小計": [], "説明": [], "講評": None, "総得点": None, "姓": None, "印": [], "検査": []}
    if 位置["入力"]["赤入れ"] != 得点道具.SHA(答案 / "赤入れ.json") or 位置["入力"]["読み取り"] != 得点道具.SHA(答案 / "読み取り.json"):
        raise 止める("位置.json が今の 赤入れ.json・読み取り.json から作った物でない（書き込み位置を求める.py をやり直す）")
    下げf = 答案 / "下線を下げる.json"
    if 位置["入力"].get("下線を下げる") != (得点道具.SHA(下げf) if 下げf.exists() else None):
        raise 止める("位置.json が今の 下線を下げる.json から作った物でない（書き込み位置を求める.py をやり直す）")
    違う = 区間の罫線とページ(位置, 位置欄, 読) if 罫線とページを照らす else []   # D-290
    if 違う:
        raise 止める("位置.json の区間の罫線かページが 行の位置.json・読み取り.json と合わない（" + "・".join(違う[:3]) + (f" ほか {len(違う) - 3}" if len(違う) > 3 else "") + "。位置.json を手で直さず、書き込み位置を求める.py をやり直す）")
    記録["入力"] = {名: 得点道具.SHA(答案 / f"{名}.json") for 名 in ("読み取り", "得点", "赤入れ", "位置")}

    # 1語に2つの指摘は同じ対象にする（本人 2026-11-21・D-097）。同じ対象の指摘は、最初の1つ（主）だけ下線を引き、
    # 記号と点数を1つの箱に並べる（「（ア）−1（イ）−1」）。2つ目からは置かない・描かない
    主 = {}
    仲間 = {}
    for x in 赤["指摘"]:
        t = x["対象"]
        if "始め" in t:
            鍵 = (t["欄ID"], tuple(t["始め"]), tuple(t["終わり"]))
            主[x["指摘ID"]] = 仲間.setdefault(鍵, [x["指摘ID"]])[0]
            if 主[x["指摘ID"]] != x["指摘ID"]:
                仲間[鍵].append(x["指摘ID"])
    同じ所の仲間 = {ids[0]: ids for ids in 仲間.values()}
    区間たち = [(x["指摘ID"], x["ページ"], k) for x in 位置["指摘"] if 主.get(x["指摘ID"], x["指摘ID"]) == x["指摘ID"] for k in x["区間"]]
    for a in range(len(区間たち)):
        for b2 in range(a + 1, len(区間たち)):
            (ia, pa, ka), (ib, pb, kb) = 区間たち[a], 区間たち[b2]
            重なり = min(ka["x1"], kb["x1"]) - max(ka["x0"], kb["x0"])
            if pa == pb and ka["下の罫線"] == kb["下の罫線"] and 重なり > 0.003:   # 隣り合う語句の端が少し触れるのはよい（下で間を空ける）
                # 対象は字を共有しない（赤入れの検査が止める）ので、ここの重なりは位置の見積もりの端のずれ。短いほうの3分の1までなら、
                # 重なりの真ん中で切って間を空け、印を出す（A-12 予行演習・D-097。読めない行で隣り合う語の端が数 pt 重なった）
                if 重なり <= min(ka["x1"] - ka["x0"], kb["x1"] - kb["x0"]) / 3 and not (ka["x0"] <= kb["x0"] and kb["x1"] <= ka["x1"]) and not (kb["x0"] <= ka["x0"] and ka["x1"] <= kb["x1"]):
                    記録["印"].append(f"{ia} と {ib}: 下線の端が {重なり * W:.1f}pt 重なったので、間で切った（どの語の下線か読めるか画像で見る）")
                    continue
                raise 止める(f"下線の重なり: {ia} と {ib} の下線が同じ行で重なる（対象を重ならないように選び直す・1つの記号で1つの直す所）")

    # ---- 配置 1: 下線と記号・点数（記号は仮の（ア）で幅を測る） ----
    指摘の配置 = {}
    下げの括弧 = {}
    def 欄全体の印(指, 位, 点数, w, h, g):
        """対象が欄全体の指摘（白紙・方針から誤りなど・D-069）。表現の表の 欄全体／空欄 の行に従う:
        かぎ括弧（欄の左の縦線と上下の短い横線）は 欄全体×得ていない・減点 だけ。白紙（空欄）と減点なしは記号と点数だけ。
        記号と点数は欄の中の行（罫線の上）の、左から筆跡のない所に置く。
        下げた指摘（位置.json の 下げた・A-10・D-094）: 語句の指摘だが、下線の代わりに対象の行だけの横にかぎ括弧を描く
        （結果によらず必ず描く。記号と点数の置き方は欄全体と同じで、行は対象の行だけ）。"""
        e = 欄[位["欄ID"]]
        下げ = 位.get("下げた")
        対象の種類 = "語句" if 下げ else "空欄" if e["種類"] == "空欄" else "欄全体"
        # 下げた指摘は結果によらずかぎ括弧を描くので、表は引かない（下線の道も表を引かない。結果が「裁量」の指摘もある）
        結果名 = 指["結果"]
        if 裁量も表を引く and 結果名 == "裁量":   # 欄全体を裁量で一部だけ引く・与える指摘（D-225 先回り。前は表に行がなくて止まった）
            結果名 = "減点" if 点数.startswith(("−", "－", "-")) or 点数 == "点なし" else "減点なし" if 点数 == "減点なし" else "得ていない"
        行 = {"表現": ["かぎ括弧"]} if 下げ else next((r for r in 得点道具.表現の表["選び方"] if r["教科"] == 基["教科"] and r["対象"] == 対象の種類 and r["結果"] == 結果名), None)
        if 行 is None:
            raise 止める(f"{指['指摘ID']}: 表現の表に {基['教科']}・{対象の種類}・{指['結果']} の行がない")
        if 表の止めを見る and "止める" in 行:   # D-200: 「英語・空欄・減点」などの止めの行（白紙に減点の印）を、止めの文を出さずに KeyError で落ちていた
            raise 止める(f"{指['指摘ID']}: {基['教科']}・{対象の種類}・{指['結果']} の指摘は付けない（表現の表: {行['止める']}）")
        p = 位["ページ"]
        rows = 位置欄.get(e["欄ID"], {}).get("行", [])
        if 下げ:
            l0, l1 = 下げ["行"]
            rows = rows[l0:l1 + 1]
            F = fitz.Rect(e["枠"][0] * W, 材料.線のy(rows[0]["上"], 0.5) * H, e["枠"][2] * W, 材料.線のy(rows[-1]["下"], 0.5) * H)
            全行 = 位置欄.get(e["欄ID"], {}).get("行", [])
            if 下げの括弧を整える and len(全行) >= 2:   # 上の端: 対象の最初の行の下の罫線から、欄のふつうの行の高さ（中央）まで
                高さ = sorted(材料.線のy(r["下"], 0.5) - 材料.線のy(r["上"], 0.5) for r in 全行)[len(全行) // 2] * H
                F.y0 = max(F.y0, 材料.線のy(rows[0]["下"], 0.5) * H - 高さ)
        else:
            F = R(位["欄全体"])
        括弧 = None
        if 下げ and (p, round(F.y0, 1), round(F.y1, 1)) in 下げの括弧:   # 同じ行の2つ目の下げた指摘は、1つ目のかぎ括弧を使う（2本並べない）
            括弧 = 下げの括弧[(p, round(F.y0, 1), round(F.y1, 1))]
        elif not 下げ and 下線のある欄は囲まない and 対象の種類 != "空欄" and any(q["欄ID"] == 位["欄ID"] and q["区間"] for q in 位置["指摘"]):
            # D-213（本人 2026-11-29「その行で数カ所は指摘していて、それなのに、こう囲まれていると、何が何だかわからない」）: 同じ欄に下線の指摘があるときは
            # 欄全体を囲まず、記号と点数を答えの終わりに置く（囲むのは「してよい」・R-18）
            記録["印"].append(f"{指['指摘ID']}: 欄全体の指摘だが、同じ欄に下線の指摘があるので、かぎ括弧で囲まずに記号と点数を答えの終わりに置いた")
        elif 下げ or "かぎ括弧" in 行["表現"]:
            y0, y1 = F.y0 + 5, F.y1 - 3
            for bx in [F.x0 - 2 - 2 * k for k in range(0, かぎ括弧の候補の数)]:   # 欄の左。筆跡にかかれば左へずらす（字のある欄）
                縦 = fitz.Rect(bx - 1, y0, bx + 1, y1)
                上下 = [fitz.Rect(bx, y0 - 1, bx + 6, y0 + 1), fitz.Rect(bx, y1 - 1, bx + 6, y1 + 1)]
                if bx - 1 < 余白:
                    break
                if g.黒(縦) <= INK_MAX and all(g.黒(r) <= INK_MAX for r in 上下) and not any(縦.intersects(o) for o in 置いた[p]):
                    括弧 = (bx, y0, y1)
                    break
            if 括弧 is None and 下げ:   # 下線もかぎ括弧もないと、どの語句の指摘か原本の上で分からない（続きのページの「あなたの答案」だけになる）
                raise 止める(f"{指['指摘ID']}: 下線を下げたが、対象の行の左にかぎ括弧の置き場がない（筆跡か印刷にかかる）")
            if 括弧 is None:   # 止めずに描かず、記号と点数だけ置いて印（R-18 は「囲んでよい」・A-9・D-093）
                記録["印"].append(f"{指['指摘ID']}: 欄の左にかぎ括弧の置き場がなく（筆跡か印刷にかかる）、かぎ括弧を描かずに記号と点数だけ置いた")
            else:
                置いた[p].append(fitz.Rect(括弧[0] - 1, 括弧[1] - 1, 括弧[0] + 7, 括弧[2] + 1))
                if 下げ:
                    下げの括弧[(p, round(F.y0, 1), round(F.y1, 1))] = 括弧
        # 記号と点数（設計 §7b-1: かぎ括弧に付けて置く）。候補の順に試し、筆跡・置いた物にかからない最初の所:
        # 字のある欄 → ①かぎ括弧の下の端のすぐ右（最後の罫線の下）②最後の行から上へ、行の字の終わりの右（罫線の上）
        # 白紙の欄 → 欄の中の行（印刷の横線）の上に、上の行から・左から
        下たち = [材料.線のy(r["下"], 0.5) * H for r in rows] if rows else (g.横線(F) or [F.y0 + h + 4])
        def 使える(r):
            return r.x0 >= 余白 and r.x1 <= W - 余白 and r.y0 >= F.y0 - 2 and not any(r.intersects(o) for o in 置いた[p]) and g.黒(r) <= INK_MAX
        def 候補たち():
            if 対象の種類 == "空欄":
                for yb in 下たち:
                    x = (括弧[0] + 8) if 括弧 else F.x0 + 4
                    while x + w <= F.x1:
                        yield "欄の中の行の上", fitz.Rect(x, yb - h - 1, x + w, yb - 1)
                        x += SLIDE_STEP
                return
            if 括弧:
                # 下げた指摘は同じ行に2つ以上ありうるので、行の右の端まで滑らせる（1つ目の箱を越えられるように）
                最後 = int((F.x1 - w - 括弧[0] - 8) / SLIDE_STEP) if 下げ else SLIDE_MAX
                for k in range(0, max(SLIDE_MAX, 最後) + 1):
                    x = 括弧[0] + 8 + k * SLIDE_STEP
                    yield "かぎ括弧の下の端", fitz.Rect(x, 下たち[-1] + 1.5, x + w, 下たち[-1] + 1.5 + h)
            for yb in (reversed(下たち) if 行の字の終わりを見る else []):
                終わり = next((x for x in range(int(F.x1), int(F.x0), -3) if g.黒(fitz.Rect(x - 3, yb - h - 1, x, yb - 1)) > 0), None)
                if 終わり is not None:
                    for k in range(0, SLIDE_MAX + 1):
                        x = 終わり + 2 + k * SLIDE_STEP
                        yield "行の字の終わり", fitz.Rect(x, yb - h - 1, x + w, yb - 1)
            if 括弧 is None and not 下げ and 括弧なしは罫線の下も:   # D-393: かぎ括弧がないときも、最後の罫線の下の空きを最後の候補にする
                for k in range(0, max(SLIDE_MAX, int((F.x1 - w - F.x0 - 4) / SLIDE_STEP)) + 1):   # 同じ欄の 2 つ目の箱も並べられるよう、欄の右の端まで滑らせる
                    x = F.x0 + 4 + k * SLIDE_STEP
                    yield "最後の罫線の下", fitz.Rect(x, 下たち[-1] + 1.5, x + w, 下たち[-1] + 1.5 + h)
        箱 = None
        for 名, r in 候補たち():
            if 使える(r):
                箱 = r
                break
        if 箱 is None:
            raise 止める(f"{指['指摘ID']}: 記号と点数の置き場がない（欄全体の指摘・欄の中に筆跡のない所がない）")
        置いた[p].append(箱)
        ink = g.黒(箱)
        置き方 = ("行のかぎ括弧（下線を下げた）・" if 下げ else "欄全体・") + ("かぎ括弧と" if 括弧 else "") + 名
        if 下げ:
            記録["印"].append(f"{指['指摘ID']}: 下線が対象の語句に合わず、下線をやめて対象の行の左にかぎ括弧を描いた（理由: {下げ['理由']}）")
        記録["指摘"].append({"指摘ID": 指["指摘ID"], "ページ": p, "置き方": 置き方, "筆跡の画素": ink, "箱": [round(v, 1) for v in 箱],
                          "下線の終わりからの距離": None, "かぎ括弧": [round(v, 1) for v in 括弧] if 括弧 else None})
        return {"ページ": p, "下線": [], "かぎ括弧": 括弧, "箱": 箱, "置き方": 置き方, "点数": 点数, "筆跡": ink,
                "白い縁": (薄い字を見る(g, 箱, 指["指摘ID"], "記号と点数", 記録) == 0) and ink == 0}
    for 指 in 赤["指摘"]:
        位 = 位置の指摘[指["指摘ID"]]
        点数 = 続き道具.指摘の点数(指, 得点の設問[指["設問ID"]], 指["設問ID"] in 白紙の設問たち)
        if 主.get(指["指摘ID"], 指["指摘ID"]) != 指["指摘ID"]:   # 同じ対象の2つ目: 主の箱に並べる（下の「同じ所」で配置を写す）
            continue
        仲間たち = 同じ所の仲間.get(指["指摘ID"], [指["指摘ID"]])
        label = "".join("（ア）" + 続き道具.指摘の点数(x, 得点の設問[x["設問ID"]], x["設問ID"] in 白紙の設問たち) for x in 赤["指摘"] if x["指摘ID"] in 仲間たち)
        w = 部品.字の幅(label, FONT) + 2 * PAD
        h = MARK * 1.15 + 2 * PAD
        p = 位["ページ"]
        g = 絵の(p)
        # 字数の減点の指摘（D-114・本人 2026-11-23）: 下線を引かず、答案の最後の字（位置.json の 字数の後ろ）の後ろに記号と点数だけ。
        # 置き場の探し方は語句の指摘と同じ（右・下・マス目の外 など）で、下線だけ描かない
        字数の後ろ = 位.get("字数の後ろ") if not 位["区間"] and 字数は下線なし else None
        if not 位["区間"] and not 字数の後ろ:
            if "欄全体" not in 位 and not 位.get("下げた"):
                raise 止める(f"{指['指摘ID']}: 位置に区間も欄全体もない（書き込み位置を求める.py をやり直す）")
            指摘の配置[指["指摘ID"]] = 欄全体の印(指, 位, 点数, w, h, g)
            continue
        segs = []
        for k in (字数の後ろ or 位["区間"]):
            y = lambda x, k=k: (材料.線のy(k["下の罫線"], x) + k["下線の差"]) * H
            x0, x1 = k["x0"], k["x1"]
            for ib, pb, kb in 区間たち:   # 隣の指摘の下線と触れる端は 1.5pt ずつ縮めて間を空ける（1本の線に見えないように）
                if ib != 指["指摘ID"] and pb == p and kb["下の罫線"] == k["下の罫線"]:
                    if kb["x0"] < k["x1"] < kb["x1"] and k["x0"] < kb["x0"]:   # 端が少し重なる（上の検査で許した物）: 重なりの真ん中で切る
                        x1 = min(x1, (kb["x0"] + k["x1"]) / 2 - 1.5 / W)
                    elif abs(kb["x0"] - x1) * W < 3:
                        x1 = min(x1, kb["x0"]) - 1.5 / W
                    if kb["x0"] < k["x0"] < kb["x1"] and kb["x1"] < k["x1"]:
                        x0 = max(x0, (k["x0"] + kb["x1"]) / 2 + 1.5 / W)
                    elif abs(kb["x1"] - x0) * W < 3:
                        x0 = max(x0, kb["x1"]) + 1.5 / W
            segs.append((p, fitz.Point(x0 * W, y(x0)), fitz.Point(x1 * W, y(x1))))
        last = (字数の後ろ or 位["区間"])[-1]
        end = segs[-1][2]
        start_x = last["x0"] * W
        top_end = 材料.線のy(last["上の罫線"], last["x1"]) * H
        rule_end = 材料.線のy(last["下の罫線"], last["x1"]) * H
        chosen = None
        罫線の下で決まらない = None
        自分の下線の上 = None   # D-320: 自分の下線が字を横切る候補（ほかのどの置き方もだめなときだけ・印を出す）
        横に接する = None   # 箱の左右の端で、外の字が箱の中まで入っている候補（今週の不具合メモ 31）。ほかに置き場がなければ印を出して使う
        上の下線に近い = None   # 上の行のほかの指摘の下線のすぐ下の候補（上の行の記号に見える・今週の不具合メモ 33）。ほかに置き場がなければ印を出して使う
        下の下線に近い候補 = None   # 別の行のほかの指摘の下線のすぐ上の候補（その下線の記号に見える・㉒・D-115）。マス目の外にも置けなければ印を出して使う
        左 = segs[-1][1]
        候補たち = list(候補(end.x, start_x, end.y, top_end, w, h))
        if 字数の後ろ:   # 字数の指摘は答案の最後の字の後ろ（右）を先に試す（本人 2026-11-23）。下線がないので引き出し線は使わない
            候補たち.sort(key=lambda c: not c[0].startswith("右"))
        席 = None   # C5 案5: ほかの行の下線のほうが近い候補（右・下・上）の最初の 1 つ
        候補の箱 = {tuple(round(v, 2) for v in r) for _, r in 候補たち}
        for name, rect in 候補たち + ([] if 字数の後ろ else list(引き出し候補(end.x, end.y, top_end, w, h))) + \
                list(左の候補(左.x, 左.y, w, h)):
            候補の中 = tuple(round(v, 2) for v in rect) in 候補の箱   # 右・下・上（同じ箱の引き出し線の候補も）
            if name.startswith("上"):
                rect = 上に寄せる(g, rect, top_end, rule_end)
            if rect.x0 < 余白 or rect.x1 > W - 余白 or any(rect.intersects(o) for o in 置いた[p]):
                continue
            if name.startswith(("左", "下・左へ")) and 左に終わる下線(rect, 区間たち, 指["指摘ID"], p, last["下の罫線"], W):
                continue
            if (d := 上の下線との間(rect, 区間たち, 指["指摘ID"], p, last["下の罫線"], W, H)) is not None and d < 上の下線から:   # 「上」の候補・引き出し線の候補とも
                ry0 = [材料.線のy(L, ((rect.x0 + rect.x1) / 2) / W) * H for L in g.罫線]
                if g.黒(rect) <= INK_MAX and not any(rect.y0 + PAD + 1 < q < rect.y1 - PAD - 1 for q in ry0) and not g.横に接する(rect):
                    上の下線に近い = 上の下線に近い or (name, rect, g.黒(rect), g.黒(rect) == 0)
                continue
            if ほかの行の下線のそばは席へ and 候補の中 and ほかの行の下線のほうが近い(rect, 区間たち, 指["指摘ID"], p, W, H):   # C5 案5
                ry0 = [材料.線のy(L, ((rect.x0 + rect.x1) / 2) / W) * H for L in g.罫線]
                if 席 is None and g.黒(rect) <= INK_MAX and not any(rect.y0 + PAD + 1 < q < rect.y1 - PAD - 1 for q in ry0) and not g.横に接する(rect):
                    席 = (name, rect, g.黒(rect), g.黒(rect) == 0)
                continue
            if ほかの行の下線のそばは席へ and not 候補の中 and 席 is not None:   # 席があれば引き出し線と左の候補は使わない（C5 案5）
                continue
            if 下の下線を見る and 下の下線に近い(rect, 区間たち, 指["指摘ID"], p, last["下の罫線"], W, H):
                ry0 = [材料.線のy(L, ((rect.x0 + rect.x1) / 2) / W) * H for L in g.罫線]
                if g.黒(rect) <= INK_MAX and not any(rect.y0 + PAD + 1 < q < rect.y1 - PAD - 1 for q in ry0) and not g.横に接する(rect):
                    下の下線に近い候補 = 下の下線に近い候補 or (name, rect, g.黒(rect), g.黒(rect) == 0)
                continue
            ink = g.黒(rect)
            if ink > INK_MAX:
                continue
            ry = [材料.線のy(L, ((rect.x0 + rect.x1) / 2) / W) * H for L in g.罫線]
            近い = [q for q in ry if rect.y0 + PAD + 1 < q < rect.y1 - PAD - 1]
            if not 近い:
                if g.横に接する(rect):
                    横に接する = 横に接する or (name, rect, ink, False)
                    continue
                chosen = (name, rect, ink, ink == 0)
                break
            # 罫線が字を横切る（取り消し線に見える・§7b-3）→ 罫線の下へ。だめなら筆跡がまったくない所だけ字の後ろを白く。どちらもだめなら次の候補
            q = 近い[0]
            down = fitz.Rect(rect.x0, q + 0.6, rect.x1, q + 0.6 + rect.height)
            ink2 = g.黒(down)
            if ink2 <= INK_MAX and not any(down.intersects(o) for o in 置いた[p]) and down.y1 < H - 余白:
                if not g.横に接する(down):
                    chosen = (name + "・罫線の下へ", down, ink2, ink2 == 0)
                    break
                横に接する = 横に接する or (name + "・罫線の下へ", down, ink2, False)
            if ink == 0:
                if 右の筆跡から離す and g.横に接する(rect):   # 罫線の下へも置けず、左右に字が接する（右の字の尾も・D-176。直しを外すと今までどおり白くして置く）: ほかに置き場がなければ印を出して使う
                    横に接する = 横に接する or (name + "・字の後ろを白く", rect, ink, False)
                    continue
                chosen = (name + "・字の後ろを白く", rect, ink, False)
                break
            if 自分の下線が横切るのは最後 and 自分の下線が横切る(rect, segs, p):   # D-320: 自分の下線が字を横切る（取り消し線に見える）妥協は最後に回す
                自分の下線の上 = 自分の下線の上 or (name + "・自分の下線が字を横切る", rect, ink, False)
                continue
            罫線の下で決まらない = 罫線の下で決まらない or (name + "・罫線が字を横切る", rect, ink, False)
        if chosen is None and 席:   # C5 案5
            chosen = 席
            記録["印"].append(f"{指['指摘ID']}: 記号と点数がほかの行の下線のそばにある（ほかに置き場がなかった・どの行の記号か読めるか画像で見る・C5 案5）")
        if chosen is None and 上の下線に近い:
            chosen = 上の下線に近い
            記録["印"].append(f"{指['指摘ID']}: 記号と点数が上の行の下線のすぐ下にある（ほかに置き場がなかった・どの行の記号か読めるか画像で見る）")
        if chosen is None and 横に接する:
            chosen = 横に接する
            記録["印"].append(f"{指['指摘ID']}: 記号と点数の左右に字が接する（ほかに置き場がなかった・読めるか画像で見る）")
        if chosen is None and 罫線の下で決まらない:
            chosen = 罫線の下で決まらない
            記録["印"].append(f"{指['指摘ID']}: 記号と点数を罫線が横切る（ほかに置き場がなかった）")
        対象の欄 = next((x for x in 読["欄"] if x["欄ID"] == 指["対象"].get("欄ID")), {})
        if chosen is None and マス目の外に置く and 対象の欄.get("マス目"):
            # 行の間にすき間のないマス目（字がマスいっぱい）は、下線の上も下もほかの行の字で、行の途中の指摘に置き場がない（名大英語の予行演習の
            # 50字・D-109）。マス目の外に置く: 1行目なら真上（マス目の上の線の上）、ほかの行はその行の高さでマス目の右の外。ほかの欄・用紙の欄・
            # 置いた箱・筆跡・罫線にかからない所だけ。妥協の置き方（上の下線のすぐ下・左右に字が接する・罫線が横切る）もないとき＝今まで止まっていた答案だけがここへ来るので、今までの置き場は変わらない
            gx1 = 対象の欄["枠"][2] * W
            壁m = 置いた[p] + [R(x["枠"]) for x in 読["欄"] if x["ページ"] == p and x is not 対象の欄] + [R(u["枠"]) for u in 用紙 if u["ページ"] == p]
            xs = [x for x in (end.x - w - k * SLIDE_STEP for k in range(0, int((end.x - w - start_x) / SLIDE_STEP) + 2)) if x >= start_x - 2] or [start_x]
            外 = [("上・マス目の外", fitz.Rect(x, top_end - 1.5 - h, x + w, top_end - 1.5)) for x in xs] + \
                 [("右・マス目の外", fitz.Rect(gx1 + 3 + k * SLIDE_STEP, end.y - h + 2, gx1 + 3 + k * SLIDE_STEP + w, end.y + 2)) for k in range(0, 2 * SLIDE_MAX + 1)]
            for name, rect in 外:
                if rect.x0 < 余白 or rect.x1 > W - 余白 or rect.y0 < 余白 or any(rect.intersects(o) for o in 壁m):
                    continue
                ink = g.黒(rect)
                ry = [材料.線のy(L, ((rect.x0 + rect.x1) / 2) / W) * H for L in g.罫線]
                if ink > INK_MAX or any(rect.y0 + PAD + 1 < q < rect.y1 - PAD - 1 for q in ry) or g.横に接する(rect):
                    continue
                chosen = (name, rect, ink, ink == 0)
                記録["印"].append(f"{指['指摘ID']}: 記号と点数をマス目の外（{name.split('・')[0]}）に置いた（行の間にすき間のないマス目・どの下線の記号か読めるか画像で見る）")
                break
        if chosen is None and 下の下線に近い候補:   # 今までの妥協とマス目の外の後（今までの置き場を変えない・D-115）
            chosen = 下の下線に近い候補
            記録["印"].append(f"{指['指摘ID']}: 記号と点数が別の行のほかの指摘の下線のすぐ上にある（ほかに置き場がなかった・どの下線の記号か読めるか画像で見る）")
        if chosen is None and 下げて置く and not 字数の後ろ:
            # 行の頭の短い語（医学部英語の予行演習の答案03・D-134 の止め・D-136）: 下線のすぐ下は語の字の尾（g・y）、右は次の語、上は上の行の
            # 下線のすぐ下で字の尾もかかり、左は余白の外で、どの候補も通らなかった。下線の下の箱（終わりにそろえる・下線の内側・右へ）を 1pt ずつ
            # 下げ、字の尾の下に空きがあれば置く（いちばん浅い所・印を出す）。妥協の置き方もマス目の外もないとき＝今まで止まっていた答案だけがここへ来るので、今までの置き場は変わらない
            下の候補 = [(n, r) for n, r in _下げる元の候補(end.x, start_x, end.y, top_end, w, h) if n.startswith("下・")]
            for 下げ in range(2, int(下げる上限) + 1):
                for name, rect in 下の候補:
                    rect = fitz.Rect(rect.x0, rect.y0 + 下げ, rect.x1, rect.y1 + 下げ)
                    if rect.x0 < 余白 or rect.x1 > W - 余白 or rect.y1 > H - 余白 or any(rect.intersects(o) for o in 置いた[p]):
                        continue
                    if 下の下線を見る and 下の下線に近い(rect, 区間たち, 指["指摘ID"], p, last["下の罫線"], W, H):
                        continue
                    ink = g.黒(rect)
                    ry = [材料.線のy(L, ((rect.x0 + rect.x1) / 2) / W) * H for L in g.罫線]
                    if ink > INK_MAX or any(rect.y0 + PAD + 1 < q < rect.y1 - PAD - 1 for q in ry) or g.横に接する(rect):
                        continue
                    chosen = (f"{name}・{下げ}pt 下げて", rect, ink, ink == 0)
                    記録["印"].append(f"{指['指摘ID']}: 記号と点数を下線の下に {下げ}pt 下げて置いた（すぐ下は字の尾・右・上・左に置き場がなかった・どの下線の記号か読めるか画像で見る）")
                    break
                if chosen:
                    break
        if chosen is None and 自分の下線の上 and 自分の下線が横切るのは最後:
            # D-320（2026-12-10 の案件の答案13 の 2-(2)-3）: 自分の下線の上に置くしかないとき（取り消し線に見える）、語の字の上の空き（上の罫線より上でも）に置く。
            # 「上」の候補は上の罫線と字の間に入らないと字の上に重なったまま落ちていた（長文の1行目の上は空いている）。字の上の端に寄せ（1pt 空ける）、
            # 上の罫線から 上の空きの上限 pt までだけ。筆跡 0・字の帯を罫線が横切らない・左右に字が接しない・置いた箱とほかの欄にかからない・
            # 上の行のほかの指摘の下線から離れ、ほかの行の下線のほうが近くない所だけ。ここへ来るのは今まで自分の下線の上に置いていた答案だけ（今までの置き場は変わらない）
            壁u = 置いた[p] + [R(x["枠"]) for x in 読["欄"] if x["ページ"] == p and x["欄ID"] != 指["対象"].get("欄ID")]
            for name, rect in _上の空きの元の候補(end.x, start_x, end.y, top_end, w, h):
                if not name.startswith("上"):
                    continue
                元 = rect
                rect = 上に寄せる(g, rect, top_end - 上の空きの上限, rule_end)
                if rect == 元:   # 字の上に寄せられなかった（字に重なったまま・字がない列は前の「上」の候補で見た）
                    continue
                if rect.x0 < 余白 or rect.x1 > W - 余白 or rect.y0 < 余白 or any(rect.intersects(o) for o in 壁u):
                    continue
                ry = [材料.線のy(L, ((rect.x0 + rect.x1) / 2) / W) * H for L in g.罫線]
                if g.黒(rect) > 0 or any(rect.y0 + PAD + 1 < q < rect.y1 - PAD - 1 for q in ry) or g.横に接する(rect) or 自分の下線が横切る(rect, segs, p):
                    continue
                if (d := 上の下線との間(rect, 区間たち, 指["指摘ID"], p, last["下の罫線"], W, H)) is not None and d < 上の下線から:
                    continue
                if ほかの行の下線のほうが近い(rect, 区間たち, 指["指摘ID"], p, W, H):
                    continue
                chosen = (name.split("・")[0] + "・字の上の空き・" + "・".join(name.split("・")[1:]), rect, 0, True)
                記録["印"].append(f"{指['指摘ID']}: 記号と点数を語の字の上の空きに置いた（下線の下・右・横は字か置いた物で、自分の下線が字を横切る所しかなかった・どの下線の記号か読めるか画像で見る）")
                break
        if chosen is None and 自分の下線の上:   # D-320: 今まで「罫線が横切る」で置いていた答案は、ここまでで置けなくても止めずに今までの所へ
            chosen = 自分の下線の上
            記録["印"].append(f"{指['指摘ID']}: 記号と点数を自分の下線が横切る（取り消し線に見える・ほかに置き場がなかった・画像で見る）")
        if chosen is None:
            raise 止める(f"{指['指摘ID']}: 記号と点数の置き場がない")
        name, rect, ink, 白 = chosen
        if name.startswith(("左", "下・左へ")):
            記録["印"].append(f"{指['指摘ID']}: 記号と点数を下線の左に置いた（右・下・上に置き場がなかった・どの下線の記号か読めるか画像で見る）")
        置いた[p].append(rect)
        if 字数の後ろ:
            if not name.startswith("右"):   # 最後の字の右に置けなかった（行いっぱい・右に筆跡など）。どの字の後ろの記号か画像で見る
                記録["印"].append(f"{指['指摘ID']}: 字数の記号と点数を最後の字の右に置けず、{name.split('・')[0]}に置いた（D-114・画像で見る）")
            segs, name = [], "字数・下線なし・" + name
        白 = (薄い字を見る(絵の(p), rect, 指["指摘ID"], "記号と点数", 記録) == 0) and 白   # C5 案2（白い縁が付かない箱も数えて印）
        指摘の配置[指["指摘ID"]] = {"ページ": p, "下線": segs, "箱": rect, "置き方": name, "点数": 点数, "筆跡": ink, "白い縁": 白}
        記録["指摘"].append({"指摘ID": 指["指摘ID"], "ページ": p, "置き方": name, "筆跡の画素": ink,
                          "箱": [round(v, 1) for v in rect], "下線の終わりからの距離": round(max(0, rect.x0 - end.x, end.x - rect.x1), 1)})
    for x in 位置["指摘"]:
        if x.get("塊で引いた"):
            記録["印"].append(f"{x['指摘ID']}: 下線を、AI が番号で選んだ筆跡の塊の下に引いた（理由: {x['塊で引いた']}・語の下にあるか画像で見る）")
    for x in 赤["指摘"]:   # 同じ対象の2つ目: 主の配置を写す（下線・箱は描かない）
        m = 主.get(x["指摘ID"], x["指摘ID"])
        if m != x["指摘ID"]:
            a = 指摘の配置[m]
            指摘の配置[x["指摘ID"]] = dict(a, 下線=[], 点数=続き道具.指摘の点数(x, 得点の設問[x["設問ID"]], x["設問ID"] in 白紙の設問たち), 同じ所=m)
            記録["指摘"].append({"指摘ID": x["指摘ID"], "ページ": a["ページ"], "置き方": f"同じ所（{m} の箱に並べた）", "筆跡の画素": a["筆跡"],
                              "箱": [round(v, 1) for v in a["箱"]], "下線の終わりからの距離": None})

    # ---- 配置 2: 判定印とほめ言葉の印（小問番号の横・条件は 表現の表.json の「ほめ言葉の条件」・本人決定 2026-11-16） ----
    判定 = {}
    ほめ = {}
    花の候補 = {}
    for s in 基["設問"]:   # はなまるは満点で良かった所を書いた問題。1ページに1つまで（多いときは配点の大きい問題）
        i = s["設問ID"]
        g = 得点の設問[i]
        if g["小計"] == g["満点"] and 短評.get(i, {}).get("満点"):
            p0 = next(u["ページ"] for u in 用紙 if u["種類"] == "小問番号" and u.get("設問ID") == i)
            if p0 not in 花の候補 or 基["設問"][[x["設問ID"] for x in 基["設問"]].index(花の候補[p0])]["満点"] < s["満点"]:
                花の候補[p0] = i
    花 = set(花の候補.values())
    白紙の設問 = _読み込む("受け渡し", "受け渡しを確かめる.py").空欄の設問(読)
    大問 = {}
    for s in 基["設問"]:
        大問.setdefault(s["設問ID"].split("-")[0], []).append(s["設問ID"])
    for s in 基["設問"]:
        i = s["設問ID"]
        g = 得点の設問[i]
        短 = 短評.get(i, {})
        # 白紙は設問の欄が全部空欄のとき（受け渡しの検査と同じ all・今週の不具合メモ 9。長文読解のカッコの欄は和訳の欄と同じ設問にある・A-11）。
        # 印刷の英文だけのカッコの欄（生徒のカッコがない）も空欄と同じ（受け渡しの検査の 字のない欄・今週の不具合メモ 19）
        白紙 = all(k["表示"] is not None and k["結果"] == "得ていない" for k in g["項目"][:1]) and g["小計"] == 0 and i in 白紙の設問
        落とした = sum(1 for k in g["項目"] if k["点"] < 0 or k["結果"] == "得ていない")
        一言 = bool(短.get("本文"))
        語 = None
        if 0 < g["小計"] < g["満点"] and 一言:
            語 = "おしい！" if 落とした == 1 else "Great!" if g["小計"] >= 0.8 * g["満点"] else ("よくできました" if 基["教科"] == "現代文" else "Good!") if g["小計"] >= 0.5 * g["満点"] else None
        elif g["小計"] == 0 and not 白紙 and 一言:
            語 = "Nice try!"
        ids = 大問[i.split("-")[0]]
        if len(ids) >= 2 and ids[0] == i and all(得点の設問[x]["小計"] == 得点の設問[x]["満点"] for x in ids):
            語 = 語 or "Excellent!"
        if 語:
            ほめ[i] = 語
        種類 = "花" if i in 花 else "○" if g["小計"] == g["満点"] else "×" if g["小計"] == 0 else "△"
        番号 = next((u for u in 用紙 if u["種類"] == "小問番号" and u.get("設問ID") == i), None)
        if 番号 is None:
            raise 止める(f"{i}: 小問番号の枠がない")
        size = 部品.判定印の大きさ[種類]
        p = 番号["ページ"]
        r = 上下を避けて置く(R(番号["枠"]), size, size, 絵の(p), 置いた[p], 右端=W - 余白, 薄い字も=まとめ is not None)
        離した = False
        if 判定印を離す and r is not None and r.x0 >= R(番号["枠"]).x1:
            # D-143: 番号のすぐ右から書き始める答案では、決まり（3pt 空ける）どおりでも印が1字目に触れて見える。
            # そのときだけ番号の左から置き直す（置けなければ今までの所のまま＝悪くはしない）
            g, b = 絵の(p), R(番号["枠"])
            def 帯(c, d):   # 番号と反対の側（番号の上下なら両側）の d pt の帯の筆跡。
                # 左の帯は余白の側なので、箱の高さいっぱいの縦の線（用紙の大きな枠・大問の枠の印刷の線）は数えない
                out = []
                if c.x1 > b.x0:
                    out.append(g.黒(fitz.Rect(c.x1, c.y0, c.x1 + d, c.y1)))
                if c.x0 < b.x1:
                    out.append(g.薄い字まで(fitz.Rect(c.x0 - d, c.y0, c.x0, c.y1), 閾=128, 線を除く=True))
                return max(out, default=0)
            def 近い(c):
                return 帯(c, 判定印の空き) > 2 or (g.黒(c) > 2 and 帯(c, 判定印の下の字の空き) > 2)
            def 置き直しに使わない(c):   # 置き直すときは、番号の右で番号と同じ高さ（答案の1行目の字の横）と、番号より下（次の行の字の横に見える）は使わない
                return 近い(c) or (c.x0 >= b.x1 and c.y1 > b.y0 and c.y0 < b.y1) or c.y0 >= b.y1
            if 近い(r):
                r2 = 上下を避けて置く(b, size, size, g, 置いた[p], 右端=W - 余白, 近すぎる=置き直しに使わない, 薄い字も=まとめ is not None)
                if r2 is not None:
                    r, 離した = r2, True
                else:
                    記録["印"].append(f"{i}: 判定印が答案の1字目に近いが、ほかに置き場がなく、そのまま置いた")
        if r is None:   # 止めずに判定印とほめ言葉の印を付けず、印（判定印は塾の手引きにない本人の決め U-2。点数と小計は刷る・A-9・D-093）
            記録["印"].append(f"{i}: 判定印の置き場が番号の横になく、判定印{'とほめ言葉の印' if i in ほめ else ''}を付けなかった")
            ほめ.pop(i, None)
            continue
        左右 = 絵の(p).左右の字(r, R(番号["枠"]))
        if 字の中の判定印を外す and 左右 and min(左右) > 4 and max(左右) > 20:   # 最後の検査（今週の不具合メモ 23・28）で止まる置き方 → 付けない
            記録["印"].append(f"{i}: 判定印の置き場が字の行の中しかなく、判定印{'とほめ言葉の印' if i in ほめ else ''}を付けなかった")
            ほめ.pop(i, None)
            continue
        置いた[p].append(r)
        判定[i] = (p, 種類, r)
        薄い字を見る(絵の(p), r, i, "判定印", 記録)   # C5 案2
        if i in ほめ:
            w, h = 部品.ほめ言葉の箱(ほめ[i], FONT)
            # まず判定印のすぐ右（下をそろえる）。番号 → 判定印 → ほめ言葉 と並ぶ（判定印は番号との間に字のない所にある・D-080）。
            # 箱の中に字がほぼない所だけ（右の帯 3pt も）。だめなら今までどおり番号の横を探す
            g = 絵の(p)
            隣 = [fitz.Rect(r.x1 + 3, r.y1 - h, r.x1 + 3 + w, r.y1), fitz.Rect(r.x1 + 3, (r.y0 + r.y1 - h) / 2, r.x1 + 3 + w, (r.y0 + r.y1 + h) / 2)] \
                if r.x0 >= R(番号["枠"]).x1 else []
            隣 += [fitz.Rect(r.x0, r.y0 - 2 - h, r.x0 + w, r.y0 - 2)]   # 判定印のすぐ上（左をそろえる）
            通る = [c for c in 隣
                   if 余白 <= c.x0 and c.x1 <= W - 余白 and not any(c.intersects(o) for o in 置いた[p]) and not c.intersects(R(番号["枠"]))
                   and g.黒(c) <= 2 and g.黒(fitz.Rect(c.x0 - 3, c.y0, c.x0, c.y1)) <= 2 and g.黒(fitz.Rect(c.x1, c.y0, c.x1 + 3, c.y1)) <= 2]
            r2 = 通る[0] if 通る else None
            if 上下に字を後回し and 通る:   # C5 案4: 上下に字のない 隣 の候補。ただし今の所が判定印のすぐ右で、上下に字のない物がすぐ上なら、今の所のまま（上を守る）
                n = next((c for c in 通る if not 上下に字(g, c)), None)
                右 = len(隣) == 3 and 通る[0] is not 隣[2]
                r2 = r2 if (n is 隣[-1] and 右) else n
            r2 = r2 or 上下を避けて置く(R(番号["枠"]), w, h, 絵の(p), 置いた[p], 右端=W - 余白) or (通る[0] if 通る else None)   # C5 案4: どこにもなければ今までの所
            if 字の中の判定印を外す and r2 is not None:
                左右 = g.左右の字(r2, R(番号["枠"]))
                if 左右 and min(左右) > 4 and max(左右) > 20:
                    r2 = None
            if r2 is None:   # 番号の横が字で埋まっている（精読の答案09 の 5-(1) など）: 止めずに付けず、本人に見せる警告の一覧に出す（D-080）
                記録["印"].append(f"{i}: ほめ言葉の印「{ほめ[i]}」の置き場が番号の横になく、付けなかった")
                del ほめ[i]
            else:
                置いた[p].append(r2)
                ほめ[i] = (p, ほめ[i], r2)
        記録["判定印"].append({"設問ID": i, "種類": 種類, "ページ": p, "箱": [round(v, 1) for v in r], **({"字から離した": True} if 離した else {}),
                          "左右の字": 絵の(p).左右の字(r, R(番号["枠"])),
                          "ほめ言葉の箱": [round(v, 1) for v in ほめ[i][2]] if i in ほめ else None,
                          "ほめ言葉の左右の字": 絵の(p).左右の字(ほめ[i][2], R(番号["枠"])) if i in ほめ else None})

    # ---- 配置 2b: 通しのページ番号の置き場（説明より先に決める・今週の不具合メモ 20・D-078） ----
    # ふだんは大きな枠の右下の角の内側（本人 2026-11-16）。角が空いていないときだけ:
    # ① 角のすぐ近くで右の線と下の線を測り直し（スキャンの傾きで、広い帯で測った線が角では数 pt ずれる・精読の答案07）、その角で試す。
    # ② だめなら、測り直した角から 1pt ずつ上げて空いた所に置く（長文読解2 の用紙は角の内側に印刷のページ表示がある）。
    #    表示・筆跡との間は下と左に 番号の間、上（印刷の線のことが多い）は 番号の上の間。欄と用紙の欄の枠には入れない。
    # ①②で置いた箱は 置いた に入れ、説明の空きがその上で止まるようにする。上げる上限までに空きがなければ止める（別の場所は探さない）
    番号の箱 = {}
    def 角の上に空きがある(g, 右, 下, p) -> bool:
        枠たち = [R(u["枠"]) for u in 用紙 if u["ページ"] == p] + [R(x["枠"]) for x in 読["欄"] if x["ページ"] == p]
        右, 下 = g.角を測り直す(右, 下)
        y0 = min(下 - 3, H - 余白)
        for d in range(1, 番号を上げる上限 + 1):
            r = 箱を(右, y0 - d, 番号の幅)
            周り = fitz.Rect(r.x0 - 番号の間, r.y0 - 番号の上の間, r.x1, r.y1 + 番号の間)
            if g.黒(周り) <= 番号の周りの黒 and not any((r & f).width > 0.5 and (r & f).height > 0.5 for f in 枠たち):
                return True
        return False
    def 番号の逃げ場(g, 右, y0, p, 枠たち):
        """右下の角に書き込みがあるとき（D-225）: 下の端を左へ、だめなら上の端を右から左へ、空いた所を探す。なければ None。"""
        for ys in ([y0 - d for d in range(0, 番号を上げる上限 + 1, 2)], [余白 + 10 + d for d in range(0, 30, 2)]):
            for x in range(int(右), int(余白 + 番号の幅 + 4), -6):
                for y1 in ys:
                    r = 箱を(x, y1, 番号の幅)
                    周り = fitz.Rect(r.x0 - 番号の間, r.y0 - 番号の上の間, r.x1 + 番号の間, r.y1 + 番号の間)
                    if g.黒(周り) == 0 and not any(r.intersects(f) for f in 枠たち) and r.y1 <= H - 余白 + 1:
                        return x, y1
        return None
    番号の幅 = fitz.Font(fontfile=FONT).text_length("88/88ページ", 8)   # 合計ページ数はまだ決まらないので、測り直した角と上げるときは2桁/2桁の幅で探す
    番号の短い幅 = fitz.Font(fontfile=FONT).text_length("1/1ページ", 8)
    箱を = lambda 右, y1, 幅: fitz.Rect(右 - 3 - 幅, y1 - 8, 右 - 3, y1 + 1)
    for p in range(1, len(doc) + 1):
        g = 絵の(p)
        右, 下 = g.大きな枠の右下()
        y1 = min(下 - 3, H - 余白)            # 1cm の余白（R-84）の内側
        短いと空く = g.黒(箱を(右, y1, 番号の短い幅)) <= INK_MAX
        if not 短いと空く or (番号の幅で角を見る and g.黒(箱を(右, y1, 番号の幅)) > INK_MAX and 角の上に空きがある(g, 右, 下, p)):
            # 角は最も短い番号の幅で見る（角が空いた答案は今までと同じ）。短い幅では空くが2桁/2桁の幅では角の内側の印刷にかかり、
            # 上へ上げれば空く所があるときだけ上げる（京大英語特講の「(4/4) ページ」は角の近くまで刷られ、描くときに止まった・D-120）
            枠たち = [R(u["枠"]) for u in 用紙 if u["ページ"] == p] + [R(x["枠"]) for x in 読["欄"] if x["ページ"] == p]
            右, 下 = g.角を測り直す(右, 下)
            y0 = min(下 - 3, H - 余白)
            for d in range(0, 番号を上げる上限 + 1):
                y1 = y0 - d
                r = 箱を(右, y1, 番号の幅)
                周り = fitz.Rect(r.x0 - 番号の間, r.y0 - 番号の上の間, r.x1, r.y1 + 番号の間)   # 右は枠の線から 3pt 空けてある（右へ広げると枠の線を数える）
                if (g.黒(r) <= INK_MAX if d == 0 else g.黒(周り) <= 番号の周りの黒) and \
                        not any((r & f).width > 0.5 and (r & f).height > 0.5 for f in 枠たち):
                    置いた[p].append(r)
                    記録.setdefault("通しの番号を動かした", {})[str(p)] = {"右": round(右, 1), "上げた": d}
                    break
            else:
                if not 番号をほかへ置く:
                    raise 止める(f"{p} ページ: 通しのページ番号の置き場（枠の右下）に筆跡か印刷がある（角を測り直し、上へ {番号を上げる上限}pt まで探しても空きがない）")
                逃 = 番号の逃げ場(g, 右, y0, p, 枠たち)
                if 逃 is None:
                    番号の箱[p] = None
                    記録["印"].append(f"{p} ページ: 通しのページ番号を刷る空きがなく、刷らなかった（続きのページの番号は刷る）")
                    continue
                右, y1 = 逃
                置いた[p].append(箱を(右, y1, 番号の幅))
                記録["印"].append(f"{p} ページ: 通しのページ番号を枠の右下でない空きに刷った（右下に筆跡か印刷がある）")
        番号の箱[p] = (右, y1)

    # ---- 配置 3: 説明の置き場（欄の最後の罫線の下の空き）と段 ----
    線 = {}
    越えた罫線 = {}   # A-10a: 欄の下の空いた罫線・ごみを越えて空きを伸ばした設問 → 越えた帯（pt）
    越えた = {}   # 欄の下の筆跡を越えて空きを取った設問 → 罫線から空きの始めまで（pt）
    得点欄の左から始めた = {}   # D-233
    得点欄で狭めた = {}   # D-201: 説明の空きを得点欄の左まで狭めた設問 → 狭めた幅（pt）
    マス目の下 = {}   # D-230: 空いたマスの行を越えて、欄の枠の下に空きを取った設問 → 書いた行の下から空きの始めまで（pt）
    越えた注記 = {}   # D-128: 生徒の注記（欄の外への書き足し）の枠の下に空きを取った設問 → 罫線から空きの始めまで（pt）
    def _注記の外(x0, x1, 注, yy):
        """行 yy の [x0, x1] のうち、その行にかかる注記の枠の外の区間（黒を見る所）。"""
        区 = [(x0, x1)]
        for o in 注:
            if o.y0 <= yy <= o.y1:
                区 = [q for a, b in 区 for q in ((a, min(b, o.x0)), (max(a, o.x1), b)) if q[1] - q[0] > 1]
        return 区
    広げた = {}   # D-106: 説明の箱を右へ広げた設問 → [元の右の端, 広げた右の端]（pt）
    def 最後の欄(i):
        # 説明は設問のいちばん下の欄の下に置く（1つの設問に欄が2つ: 長文読解のカッコの欄と和訳の欄・A-11、今週の不具合メモ 9 の a）。
        # 最初の欄の下は同じ設問の次の欄なので、置き場がないか次の欄に重なる。欄の並びの順には頼らない
        return max((x for x in 読["欄"] if x["設問ID"] == i), key=lambda x: (x["ページ"], x["枠"][3]))
    def 空き(i):
        e = 最後の欄(i)
        p = e["ページ"]
        g = 絵の(p)
        # 設問のいちばん下の行に、同じ設問の欄が横に並ぶとき（「補うべき語」「直前の1語」の2つの下線など）は、並んだ欄の幅を合わせて
        # 説明の空きにする（1つの欄の幅だけだと細い列に説明が詰まった・A-12 予行演習の3講座目・D-101）。欄が1つなら今までどおり
        並ぶ = [x for x in 読["欄"] if x["設問ID"] == i and x["ページ"] == p and x["枠"][1] < e["枠"][3] and x["枠"][3] > e["枠"][1]] \
            if 横に並ぶ欄をまとめる else [e]
        x0, x1 = min(x["枠"][0] for x in 並ぶ) * W + 4, max(x["枠"][2] for x in 並ぶ) * W - 4
        def 下の線(x):
            rows = 位置欄.get(x["欄ID"], {}).get("行", [])
            return 材料.線のy(rows[-1]["下"], 0.5) * H if rows else x["枠"][3] * H
        bottom_line = max(max(下の線(x) for x in 並ぶ), 0)
        食 = [R(u["枠"]) for u in 用紙 if u["ページ"] == p and u["種類"] == "得点欄" and x0 + (x1 - x0) * 0.4 < R(u["枠"]).x0 < x1
             and R(u["枠"]).y0 < bottom_line + 25 and R(u["枠"]).y1 > bottom_line + 20] if 得点欄の左から始める and any(x.get("マス目") for x in 並ぶ) else []
        if 食:   # D-233（岐阜大）: マス目の右の下に得点欄がある用紙は、説明を得点欄の下からでなく、得点欄の左の空きから始める
            得点欄の左から始めた[i] = round(x1 - (min(o.x0 for o in 食) - 4), 1)
            x1 = min(o.x0 for o in 食) - 4
        top = max([bottom_line] + [o.y1 for o in 置いた[p] if o.x0 < x1 and o.x1 > x0 and o.y1 > bottom_line - 2 and o.y0 < bottom_line + 25]) + 3
        limit = H - 余白 - 14   # 下の印刷（ページ番号）の上
        # ほかの欄の枠でも止める（白紙の欄は筆跡も行の位置もないので、上の欄の空きが白紙の欄を突き抜けていた・D-069）
        壁 = 置いた[p] + [R(x["枠"]) for x in 読["欄"] if x["ページ"] == p and x not in 並ぶ and x["枠"][1] * H > bottom_line - 2]
        def 壁に当たる(y):
            return any(o.intersects(fitz.Rect(x0, y, x1, y + 1)) for o in 壁)
        def 下へ(y):
            while y < limit and not g.行に黒(y, x0, x1) and not 壁に当たる(y):
                y += 1
            return y
        y = 下へ(top)
        箱 = fitz.Rect(x0, top, x1, y - 2)
        if 得点欄で狭める and 箱.height < 必要な高さ:
            # D-201（本人 2026-11-28「生徒答案上の余白を有効活用」）: 空きの右の端が得点欄（枠の印刷の線・刷った小計）に当たって止まったら、
            # 得点欄の左まで幅を狭めて下へ伸ばし直す（東大英語 第3回 問1 は空きが 12pt で止まり、下の半ページが空いたまま段3 になった）。
            # 空きが足りていた所は今までどおり（狭めない）
            当たる = [R(u["枠"]) for u in 用紙 if u["ページ"] == p and u["種類"] == "得点欄"
                    and R(u["枠"]).intersects(fitz.Rect(x0, y - 3, x1, y + 3)) and R(u["枠"]).x0 > x0 + (x1 - x0) * 0.4]
            if 当たる:
                元 = x1
                x1 = min(o.x0 for o in 当たる) - 4
                y2 = 下へ(top)
                if y2 - 2 - top > 箱.height:
                    y = y2
                    箱 = fitz.Rect(x0, top, x1, y - 2)
                    得点欄で狭めた[i] = round(元 - x1, 1)
                else:
                    x1 = 元
        if 箱.height < 必要な高さ and y < limit and not 壁に当たる(y):
            # 筆跡で止まった: 最後の行の字の下のはみ出し・欄の下の生徒のメモ（A-3 の答案01 の 9・答案05 の 4・D-069）。
            # 罫線の下 越える窓 pt までに、欄の幅で1行入る空きが始まれば、そこを空きにする。越えるのは最初の筆跡のかたまりだけ:
            # 1行入る空きがあればそこで止まるので、その先の2つ目のかたまり（次の欄の字）は越えない。ほかの欄の枠・置いた箱も越えない
            yy = y
            while yy < min(limit, bottom_line + 越える窓) and not 壁に当たる(yy):
                if not g.行に黒(yy, x0, x1):
                    y2 = 下へ(yy)
                    if y2 - 2 - yy >= 必要な高さ:
                        箱 = fitz.Rect(x0, yy + 1, x1, y2 - 2)
                        越えた.setdefault(i, round(yy - bottom_line, 1))
                        break
                    yy = y2
                yy += 1
            # 欄の外への書き足し（生徒の注記の矢印と字・D-067）で止まったら、注記の枠の下から空きを探す（形の表の 用紙-欄の外への書き足し・D-128。
            # 矢印が欄の下を斜めに横切ると、越える窓の中に1行の空きがなく、ページ下の空きも同じ欄の下なので止まった）。止めた所から注記の枠の下
            # までの黒が全部、この欄の注記の枠の中にあるときだけ越える（ほかの筆跡は越えない）
            if 注記を越える and 箱.height < 必要な高さ:
                注 = [R(n["枠"]) for n in 読.get("注記", []) if n.get("ページ") == p and n.get("欄ID") in {x["欄ID"] for x in 並ぶ}
                      and R(n["枠"]).x1 > x0 and R(n["枠"]).x0 < x1 and R(n["枠"]).y0 <= y + 2 < R(n["枠"]).y1 + 2]
                if 注:
                    下 = max(o.y1 for o in 注) + 3
                    外の黒 = any(g.行に黒(yy, a, b) for yy in range(int(y), int(下)) for a, b in _注記の外(x0, x1, 注, yy))
                    if not 外の黒 and 下 < limit and not any(壁に当たる(yy) for yy in range(int(y), int(下))):
                        y2 = 下へ(下)
                        if y2 - 2 - 下 >= 必要な高さ:
                            箱 = fitz.Rect(x0, 下, x1, y2 - 2)
                            越えた注記[i] = round(下 - bottom_line, 1)
        if マス目の下も見る and 箱.height < 必要な高さ and any(x.get("マス目") for x in 並ぶ):
            # マス目の欄で、書いた行の下に空いたマスの行が残り、その下の印刷（「150字」）や得点欄の角に当たって空きがない: 欄の枠の下から探す。
            # 欄の幅でだめなら、得点欄の左まで狭めて探す。ほかの欄・置いた物・筆跡は越えない（今までの道で空きがあった設問は変わらない）
            底 = max([R(x["枠"]).y1 for x in 並ぶ] + [R(q["枠"]).y1 for x in 並ぶ for q in x.get("印刷", [])])
            元 = x1
            得欄 = [R(u["枠"]) for u in 用紙 if u["ページ"] == p and u["種類"] == "得点欄" and R(u["枠"]).x0 > x0 + (元 - x0) * 0.4 and R(u["枠"]).x0 < 元 + 4 and R(u["枠"]).y1 > 底]
            for 右 in [元] + ([min(o.x0 for o in 得欄) - 4] if 得欄 else []):
                x1, yy = 右, 底 + 2
                while yy < min(limit, 底 + 越える窓) and not 壁に当たる(yy):
                    if not g.行に黒(yy, x0, x1):
                        y2 = 下へ(yy)
                        if y2 - 2 - yy >= 2 * 必要な高さ:
                            箱 = fitz.Rect(x0, yy + 1, x1, y2 - 2)
                            break
                        yy = y2
                    yy += 1
                if 箱.height >= 必要な高さ:
                    マス目の下[i] = round(箱.y0 - bottom_line, 1)
                    break
            else:
                x1 = 元
        # 欄の下の空いた罫線（傾いて薄いと「横に長い黒」に入らない）と消しゴムのごみで空きが止まったら、越えて下へ伸ばす
        # （本人 2026-11-22「少し空きすぎ。正直入るじゃん」・A-10a・D-100）。越えるのは、黒がごく少ないかたまり（ごみ）か、
        # 薄くて欄の幅いっぱいに続くかたまり（線）だけ。筆跡（字の下のはみ出し・次の欄の字）は越えない。越えた所は 線 に足し、
        # 説明の字の行がかからないようにする。始めは今までどおりなので、今までの空きに入っていた説明の置き場は変わらない
        越えた帯 = []
        y = 箱.y1 + 2
        while 越えて伸ばす and y < limit and not 壁に当たる(y):
            行たち, c1, 空 = [], y, 0
            while c1 < limit and 空 < 説明の行送り and not 壁に当たる(c1):   # 1行分より狭い間で続くかたまりはまとめる
                if g.行に黒(c1, x0, x1):
                    行たち.append(c1)
                    空 = 0
                else:
                    空 += 1
                c1 += 1
            if not 行たち or c1 >= limit or 壁に当たる(c1):
                break
            # かたまりを続いた行（run）に分け、薄くて欄の幅いっぱいの run は線、残りの行の黒の合計がごく少なければごみ
            runs = []
            for yy in 行たち:
                if runs and yy - runs[-1][-1] <= 1:
                    runs[-1].append(yy)
                else:
                    runs.append([yy])
            残り = []
            for run in runs:
                if not (len(run) <= 線の高さ and g.行たちの黒([run[0] + d for d in range(-2, len(run) + 2)], x0, x1)[1] >= 線の列):   # 傾いた線は上下の行にも続く
                    残り += run
            if 残り and g.行たちの黒(残り, x0, x1)[0] > ごみの黒:
                break
            越えた帯.append((行たち[0], 行たち[-1] + 1))
            y = 下へ(行たち[-1] + 1)
            箱 = fitz.Rect(箱.x0, 箱.y0, 箱.x1, y - 2)
        if 越えた帯:
            越えた罫線[i] = [[round(a, 1), round(b, 1)] for a, b in 越えた帯]
        # 1行目の字の帯に筆跡（英字の下のはみ出しの細い線）が残れば、帯が空くまで下げる。行に黒 は1つおきに見るので細い線を見落とし、
        # 説明が筆跡に重なって止まった（A-12 予行演習・D-097）。帯に筆跡がなければ今までどおり（了承済みの答案の置き場は変わらない）
        y0 = 箱.y0
        while y0 < 箱.y1 - 必要な高さ and g.黒(fitz.Rect(箱.x0, y0, 箱.x1, y0 + 説明の字 + 3)) > INK_MAX:
            y0 += 1
        if y0 != 箱.y0 and y0 < 箱.y1 - 必要な高さ:
            箱 = fitz.Rect(箱.x0, y0, 箱.x1, 箱.y1)
        # 設問のいちばん下の欄が短く（左の細い下線・広げた幅の 2/3 以下）、同じ設問の上の欄がもっと右まであるとき、下の空きが右へ空いていれば
        # 説明の箱を同じ設問の欄の右の端まで広げる（細い列で説明が折り返した・本人 2026-11-22・D-106）。広げた帯の全部の高さに
        # 筆跡も置いた箱・ほかの欄の枠もないときだけ（少しでもあれば今までどおり）。空いた罫線を越えた設問は広げない
        if 下の空きを右へ広げる and not 越えた帯:
            右 = max(x["枠"][2] for x in 読["欄"] if x["設問ID"] == i and x["ページ"] == p) * W - 4
            帯の壁 = 壁
            if 欄が1つでも右へ広げる and 右 - 箱.x1 < 説明の字 * 4:
                # 同じ設問にもっと右まである欄がない（欄が1つだけの記号の欄など）ときは、そのページのいちばん右まである欄の右の端まで
                # （得点欄の手前・本人 2026-11-22・D-108）。ほかの設問の列に入るので、ほかの欄の枠（上にある物も）と用紙の欄（得点欄など）も壁にする
                右 = max(x["枠"][2] for x in 読["欄"] if x["ページ"] == p) * W - 4
                得点欄の左 = [u["枠"][0] * W - 4 for u in 用紙 if u["ページ"] == p and u["種類"] == "得点欄"]
                右 = min([右] + 得点欄の左)   # 広い欄の枠が得点欄の列に食い込む用紙（11-19 の写し）でも、得点欄の列の下へは入れない
                帯の壁 = 置いた[p] + [R(x["枠"]) for x in 読["欄"] if x["ページ"] == p and x not in 並ぶ] + [R(u["枠"]) for u in 用紙 if u["ページ"] == p]
            if 右 - 箱.x1 >= 説明の字 * 4 and 箱.width <= (右 - 箱.x0) * 2 / 3:   # 細い列だけ（ほぼ同じ幅の欄は広げない。了承済みの写しの和訳の欄が得点欄の下まで広がった）
                帯 = fitz.Rect(箱.x1, 箱.y0, 右, 箱.y1)
                if not any(o.intersects(帯) for o in 帯の壁) and not any(g.行に黒(yy, 箱.x1, 右) for yy in range(int(箱.y0), int(箱.y1) + 1)) \
                        and (not 帯は黒で見る or g.黒(帯) <= INK_MAX):   # ㉜: 行に黒 は1つおきの画素なので細い筆跡を見落とす
                    広げた.setdefault(i, [round(箱.x1, 1), round(右, 1)])
                    箱 = fitz.Rect(箱.x0, 箱.y0, 右, 箱.y1)
        線[(p, tuple(round(v, 1) for v in 箱))] = sorted(g.横線(箱) + [c0 + 0.5 * k for c0, c1 in 越えた帯 for k in range(-2, int((c1 - c0) * 2) + 3)])
        return p, 箱

    段 = {}
    説明 = {}
    場所 = {}   # (ページ, 箱) → 使った高さ。欄の下が狭いときは、そのページのいちばん下の欄の下（共有の空き）に積む
    下の欄 = {}
    for e in 読["欄"]:
        if e["ページ"] not in 下の欄 or e["枠"][3] > 下の欄[e["ページ"]]["枠"][3]:
            下の欄[e["ページ"]] = e
    def 下限(p, i):
        # 共有の空きは「いちばん下の欄の自分の空き」なので、その欄の書いた最後の行の下から始まり、欄の枠の中（空いた罫線）を含む。
        # ほかの設問がそこを使うときは、下の欄の枠の下から（A-3 の答案01 の 19 ページ・問14 の説明が問15 の枠に入った・A-4b・D-074）
        e = 下の欄[p]
        return e["枠"][3] * H + 3 if i != e["設問ID"] else 0
    def 説明の1行(指ID, t, 記, 点数=True):
        # 描くときと同じ書き方（「減点なし」は「−2」より長い・2026-11-16 項目6）。欄ごとに置く設問（㉝）は点数を刷らない
        # （点数は下線の横にある・本人が了承した見本 D-110 の形）
        return 記 + 指摘の配置[指ID]["点数"] + "　" + t if 点数 else 記 + t
    def 最後の行(段の値, 指たち, 幅, 点数):
        t = None
        for 指 in 指たち:
            x = (指.get("誤り") or 指.get("答案の上")) if 段の値 == 2 else None
            if x:
                t = 折り返す(説明の1行(指["指摘ID"], x, "（ア）", 点数), 幅)[-1]
        return t
    def 続くを同じ行に(段の値, 指たち, 幅, 点数):
        # ㉝: 欄ごとに置く設問の最後の欄の1文は、「→○ページに続く」が同じ行に入れば同じ行に（本人が了承した見本 D-110 の形）。2桁のページで測る
        t = 最後の行(段の値, 指たち, 幅, 点数)
        return t is not None and len(折り返す(t + "　→99ページに続く", 幅)) == 1
    def 行数(段の値, 指たち, 短, 幅, 頭, 続く=None, 点数=True, 同じ行=False):
        n = 0
        for 指 in 指たち:
            t = 指.get("答案の上") if 段の値 == 1 else (指.get("誤り") or 指.get("答案の上")) if 段の値 == 2 else ""
            if t:
                n += len(折り返す(説明の1行(指["指摘ID"], t, "（ア）", 点数), 幅))
        本文 = 短.get("本文") if 段の値 == 1 else None
        if 本文:
            n += len(折り返す(本文, 幅))
        if 頭 and n:
            n += 1   # 共有の空きでは、先頭に「問○」の行
        if 続く is None:
            続く = bool(指たち or 短.get("満点"))
        if 続く and 同じ行 and 続くを同じ行に(段の値, 指たち, 幅, 点数):
            return n
        return n + (1 if 続く else 0)
    順 = sorted(基["設問"], key=lambda s: (0 if any(x["設問ID"] == s["設問ID"] for x in 赤["指摘"]) else 1))   # 指摘のある設問から空きを使う
    仮の記号 = 続き道具.記号を振る(読, 赤, 基)   # 続きのページと同じ鍵（欄の順・始めの行・始めの字）
    読む順 = {k: n for n, k in enumerate(仮の記号)}
    残り = []
    欄ごと = {}   # ㉝（D-110）: 設問ID → 欄の近くに置いた誤りの1文 [{"単位", "置き方", "箱", "行", "指摘"}]

    def 試して置く(i, p, own, 試す順, 指たち, 続く=None, 点数=True):
        for 段の値, 短x, 箱, 共有 in 試す順:
            key = (p, tuple(round(v, 1) for v in 箱))
            使 = 場所.get(key, 0)
            頭 = f"{部品.問の名(i)}：" if 共有 and own != 箱 else ""
            n = 行数(段の値, 指たち, 短x, 箱.width, 頭, 続く, 点数, 同じ行=not 点数)
            始め = max(箱.y0 + 使, 下限(p, i) if 共有 else 0)
            ys = 行を並べる(始め, n, 線.get(key, []))
            if not ys or ys[-1] + 3 <= 箱.y1:
                return (段の値, 短x, 箱, key, 始め, 頭, n, ys)
        return None

    def 右の空きに置く(i, p, 段たち, 指たち, 短なし, 続く=None, 点数=True):
        # 最後の欄の下にもページ下にも入らないとき（欄がページの下の印刷のすぐ上にある・縮んだ写り）だけ、最後の欄の右の空き
        # （欄の上から下の線まで・得点欄・ほかの欄・置いた物の手前まで・筆跡のない所）に段2・段3 で置く（A-12 予行演習の5講座目・D-105。
        # 名大英語特講の答案02 の大問2 問5 (c)）。止まらなかった答案はここへ来ないので、今までの置き場は変わらない
        e = 最後の欄(i)
        g = 絵の(p)
        rows = 位置欄.get(e["欄ID"], {}).get("行", [])
        ex1, ey0 = e["枠"][2] * W + 8, e["枠"][1] * H
        ey1 = min(H - 余白 - 14, (材料.線のy(rows[-1]["下"], 0.5) * H if rows else e["枠"][3] * H) - 1)   # 欄の下の線まで（下の印刷にかからない）
        全壁 = 置いた[p] + [R(x["枠"]) for x in 読["欄"] if x["ページ"] == p] + [R(u["枠"]) for u in 用紙 if u["ページ"] == p]
        # 欄ごとに置く設問（㉝・続く を渡す）は、ほかの欄の近くに置いた1文が右の空きの上にかかるとき、その下から始めてもよい
        始めたち = [ey0] + (sorted(o.y1 + 1 for o in 全壁 if o.x0 >= ex1 - 2 and ey0 < o.y1 < ey1) if 続く else [])
        for y0 in 始めたち:
            壁x = [o.x0 for o in 全壁 if o.x0 >= ex1 - 2 and o.y0 < ey1 and o.y1 > y0]
            右 = fitz.Rect(ex1, y0, min(壁x + [W - 余白]) - 6, ey1)
            if 右の空きを狭める and 続く is None and 右.height > 0 and 右.width >= 120:   # 欄ごとの道（続く あり）は今までどおり＝止まっていた所だけ
                # D-225（東大英語A 2023 の 3-(C)）: 欄の中から右へはみ出した記号と点数の箱の右から始め、用紙の大枠の右の縦線・字にかかるなら右の端を手前へ縮める。
                # 直す前はどちらもここで止まるか、最後の検査の 重なり で止まった
                はみ = [o.x1 + 4 for o in 置いた[p] if o.x0 < ex1 - 2 and o.x1 > ex1 and o.y0 < ey1 and o.y1 > y0]
                if はみ:
                    右 = fitz.Rect(max(はみ), 右.y0, 右.x1, 右.y1)
                while 右.width >= 120 and g.黒(右) > INK_MAX:
                    右 = fitz.Rect(右.x0, 右.y0, 右.x1 - 2, 右.y1)
            if 右.width >= 120 and 右.height > 0 and g.黒(右) <= INK_MAX:
                key = (p, tuple(round(v, 1) for v in 右))
                線[key] = []
                for 段の値 in 段たち:
                    n = 行数(段の値, 指たち, 短なし, 右.width, "", 続く, 点数, 同じ行=not 点数)
                    始め = 右.y0
                    if 続く and n:   # ㉝: 欄の字の行にそろえる（下の線の上へ寄せる。上の欄の近くの1文と離れる・見本 D-110）
                        始め = max(右.y0, 右.y1 - 3 - (n - 1) * 説明の行送り - 説明の字)
                    ys = 行を並べる(始め, n, [])
                    if not ys or ys[-1] + 3 <= 右.y1:
                        記録["印"].append(f"{i}: 欄の下に説明の置き場がなく、最後の欄の右の空きに段{段の値}で置いた（画像で見る）")
                        return (段の値, 短なし, 右, key, 始め, "", n, ys)
        return None

    def 欄の近くの箱(p, es, 文たち):
        """㉝: 1つの欄（小問）es の近くに、誤りの1文たち（描く形の字）が入る箱。欄の下（下の線から、筆跡・ほかの欄の枠・置いた物の手前まで。
        横は同じ行の次の欄の手前まで）、だめなら欄の右（欄の上から下の線まで）。字の行の帯は1画素ずつ見て筆跡がない所だけ（最後の検査より厳しく）。
        → (置き方, 箱, ys) か None"""
        g = 絵の(p)
        ex0, ex1 = min(e["枠"][0] for e in es) * W, max(e["枠"][2] for e in es) * W
        ey0, ey1 = min(e["枠"][1] for e in es) * H, max(e["枠"][3] for e in es) * H
        def 下の線(x):
            rows = 位置欄.get(x["欄ID"], {}).get("行", [])
            return 材料.線のy(rows[-1]["下"], 0.5) * H if rows else x["枠"][3] * H
        bottom_line = max(下の線(x) for x in es)
        limit = H - 余白 - 14
        # 同じ設問のほかの欄の枠は、上の端を 同じ設問の枠の遊び だけ下げて壁にする（読み取りの枠は字の上に広く取る。最後の検査も同じ設問の枠は見ない。
        # 名大英語特講の答案02 の問5 (a) の下は、(c) の枠の上の端に 2〜5pt かかる・本人が了承した見本 D-110 は (a) の下に置いた）。字の帯の筆跡は厳しく見る
        # 決まったほかの設問の説明の箱も壁（説明どうしは最後の検査が見ないので、ここで避ける・D-106/D-109 で右へ広げた説明の列など）
        説明の壁 = [fitz.Rect(d["全体"].x0, d["箱"].y0, d["全体"].x1, max(d["行"]) + 3) for d in 説明.values() if d["ページ"] == p and d["行"]]
        壁 = 置いた[p] + 説明の壁 + [R(x["枠"]) + (0, 同じ設問の枠の遊び if x["設問ID"] == es[0]["設問ID"] else 0, 0, 0)
                         for x in 読["欄"] if x["ページ"] == p and x not in es] + [R(u["枠"]) for u in 用紙 if u["ページ"] == p]
        def 入る(箱, ys):
            if not ys or ys[-1] + 3 > 箱.y1:
                return False
            for y in ys:
                帯 = fitz.Rect(箱.x0, y - 説明の字 + 1, 箱.x1, y + 2)
                if g.黒(帯) > INK_MAX or any((帯 & o).width > 0.5 and (帯 & o).height > 0.5 for o in 壁):
                    return False
            return True
        # 下
        同じ行の右 = [x["枠"][0] * W for x in 読["欄"] if x["ページ"] == p and x not in es
                    and x["枠"][1] * H < ey1 and x["枠"][3] * H > ey0 and x["枠"][0] * W >= ex1 - 2]
        x0 = ex0 + 4
        # 横は同じ行の次の欄の手前まで。右に次の欄がなければ、まず得点欄の手前（なければページの右の余白）まで広げて試し（細い欄で1文が折り返さないように）、
        # 入らなければ欄の右の端まで
        if 同じ行の右:
            幅たち = [min(同じ行の右) - 8]
        else:
            得点欄の左 = [u["枠"][0] * W - 4 for u in 用紙 if u["ページ"] == p and u["種類"] == "得点欄"]
            幅たち = [min(得点欄の左 + [W - 余白]), ex1 - 4]
        for x1 in 幅たち:
            if x1 <= x0:
                continue
            top = max([bottom_line] + [o.y1 for o in 置いた[p] if o.x0 < x1 and o.x1 > x0 and o.y1 > bottom_line - 2 and o.y0 < bottom_line + 25]) + 3
            def 壁に当たる(y):
                return any(o.intersects(fitz.Rect(x0, y, x1, y + 1)) for o in 壁)
            def 下へ(y):
                while y < limit and not g.行に黒(y, x0, x1) and not 壁に当たる(y):
                    y += 1
                return y
            y = 下へ(top)
            箱 = fitz.Rect(x0, top, x1, y - 2)
            if 箱.height < 説明の行送り and y < limit and not 壁に当たる(y):
                # 最後の行の字の下のはみ出し（g・y など）で止まった: 罫線の下 20pt までに1行入る空きが始まれば、そこ（空き の 越える窓 と同じ考え・狭く）
                yy = y
                while yy < min(limit, bottom_line + 20) and not 壁に当たる(yy):
                    if not g.行に黒(yy, x0, x1):
                        y2 = 下へ(yy)
                        if y2 - 2 - yy >= 説明の行送り:
                            箱 = fitz.Rect(x0, yy + 1, x1, y2 - 2)
                            break
                        yy = y2
                    yy += 1
            top = 箱.y0
            if 箱.width > 説明の字 * 4 and 箱.height > 0:
                n = sum(len(折り返す(t, 箱.width)) for t in 文たち)
                ys = 行を並べる(top, n, g.横線(箱))
                if 入る(箱, ys):
                    return "下", 箱, ys
        # 右
        rx0 = ex1 + 8
        ry1 = min(limit, bottom_line - 1)
        壁x = [o.x0 for o in 壁 if o.x0 >= rx0 - 2 and o.y0 < ry1 and o.y1 > ey0]
        箱 = fitz.Rect(rx0, ey0, min(壁x + [W - 余白]) - 6, ry1)
        if 箱.width > 説明の字 * 4 and 箱.height > 0 and g.黒(箱) <= INK_MAX:
            n = sum(len(折り返す(t, 箱.width)) for t in 文たち)
            ys = 行を並べる(箱.y0, n, g.横線(箱))
            if 入る(箱, ys):
                return "右", 箱, ys
        return None

    def 欄ごとに置く(i, p, 指たち):
        """㉝（本人の答え D-108・D-110「案・イ」）: 欄が分かれた設問（(a)(b)(c) など）で、段1 がどこにも入らないとき、
        最後の欄でない欄（小問）の誤りの1文をそれぞれの欄の近くに置く。入らない欄の分は続きのページだけ（その設問の全文は続きのページ）。
        置いた箱は 置いた[p] に仮に足す（最後の欄の分と「→続く」が入らなければ戻す）。→ (置いた物, 最後の欄の指摘) か None"""
        if not 欄ごとに説明を置く or not 指たち:
            return None
        単位 = lambda e: 続き道具.小問の名(e) or e["欄ID"]   # 1つの得点欄を小問で分け合う欄（3-(a)-1・3-(a)-2）は1つ（D-102）
        指の単位 = {}
        for 指 in 指たち:
            e = 欄.get(指["対象"].get("欄ID"))
            if not e or e["設問ID"] != i or e["ページ"] != p:
                return None
            指の単位[指["指摘ID"]] = 単位(e)
        最後 = 単位(最後の欄(i))
        if len(set(指の単位.values())) < 2:
            return None
        単位の欄 = {}
        for e in 読["欄"]:
            if e["設問ID"] == i and e["ページ"] == p:
                単位の欄.setdefault(単位(e), []).append(e)
        置いた物 = []
        for u in dict.fromkeys(指の単位[x["指摘ID"]] for x in 指たち):   # 読む順
            if u == 最後:
                continue
            # 誤りも答案の上もない指摘（理由だけの減点なし・D-359）は近くに書く1文がない: 書かず、続きのページだけに書く（ふつうの道と同じ）
            fs = [x for x in 指たち if 指の単位[x["指摘ID"]] == u and (x.get("誤り") or x.get("答案の上"))]
            if not fs:
                continue
            文たち = [説明の1行(x["指摘ID"], x.get("誤り") or x.get("答案の上"), "（ア）", False) for x in fs]
            r = 欄の近くの箱(p, 単位の欄[u], 文たち)
            if r:
                置き方, 箱, ys = r
                使った = fitz.Rect(箱.x0, ys[0] - 説明の字 - 1, 箱.x1, ys[-1] + 3)
                置いた[p].append(使った)
                置いた物.append({"単位": u, "置き方": 置き方, "箱": 箱, "行": ys, "使った": 使った,
                             "指摘": [(x["指摘ID"], x.get("誤り") or x.get("答案の上")) for x in fs]})
        if not 置いた物:
            return None
        return 置いた物, [x for x in 指たち if 指の単位[x["指摘ID"]] == 最後]

    for 回 in (1, 2):   # 1回目は自分の欄の下だけ（段1）。入らなかった設問を2回目に、ページ下の共有の空きも使って置く
      if 回 == 2:   # 共有の空き（ページのいちばん下の欄の下）は、その欄の設問を先に置く。前の設問が先に埋めて、持ち主の設問の「→続く」も
          # 入らなかった（名大英語の予行演習・答案03 の1ページ目・D-103）。持ち主のほかは今までどおりの順（stable）
          持ち主 = {e["設問ID"] for e in 下の欄.values()}
          残り.sort(key=lambda s: 0 if s["設問ID"] in 持ち主 else 1)
      for s in (順 if 回 == 1 else 残り):
        i = s["設問ID"]
        p, own = 空き(i)
        _, shared = 空き(下の欄[p]["設問ID"])
        指たち = sorted([x for x in 赤["指摘"] if x["設問ID"] == i], key=lambda x: 読む順[x["指摘ID"]])
        短 = 短評.get(i, {})
        短なし = dict(短, 本文=None)
        試す順 = [(1, 短, own, False), (1, 短なし, own, False)] if 回 == 1 else \
                [(1, 短, shared, True), (1, 短なし, shared, True), (2, 短なし, own, False), (2, 短なし, shared, True), (3, 短なし, own, False), (3, 短なし, shared, True)]
        近く = None   # ㉝: 欄の近くに置いた誤りの1文
        残す指 = 指たち   # 説明の箱（最後の欄の下など）に書く指摘
        if 回 == 1:
            決 = 試して置く(i, p, own, 試す順, 指たち)
        else:
            決 = 試して置く(i, p, own, 試す順[:2], 指たち)   # 段1（共有の空き）
            if not 決:
                r = 欄ごとに置く(i, p, 指たち)
                if r:
                    近く, 最後の指 = r
                    _, own2 = 空き(i)   # 仮に置いた箱を壁にして測り直す
                    _, shared2 = 空き(下の欄[p]["設問ID"])
                    # 測り直して箱が変わったら（仮に置いた1文がかかる）その箱は使わない（場所 の積んだ高さは前の箱の鍵なので）
                    箱たち = [(b, c) for b, c, 前 in ((own2, False, own), (shared2, True, shared)) if b == 前]
                    for 段たち in ((2,), (3,)):   # 最後の欄の1文と「→続く」: 下・共有の空き → 右の空き（段2 を段3 より先に）
                        決 = 試して置く(i, p, own, [(d, 短なし, b, c) for d in 段たち for b, c in 箱たち], 最後の指, True, False) \
                            or (右の空きを使う and 右の空きに置く(i, p, 段たち, 最後の指, 短なし, True, False)) or None
                        if 決:
                            break
                    if 決:
                        残す指 = 最後の指
                    else:   # 戻す（今の置き方）
                        for x in 近く:
                            置いた[p].remove(x["使った"])
                        近く = None
            if not 決:
                決 = 試して置く(i, p, own, 試す順[2:], 指たち) or (右の空きを使う and 右の空きに置く(i, p, (2, 3), 指たち, 短なし)) or None
        if not 決:
            if 回 == 1:
                残り.append(s)
                continue
            if not 説明なしで組む:
                raise 止める(f"{i}: 説明の置き場がない（段3でも「→○ページに続く」が入らない）")
            段[i] = 3   # 続きのページに全部載せる（一言も）
            if 短.get("本文"):
                段.setdefault("本文を続きへ", []).append(i)
            記録["印"].append(f"{i}: 説明の空きがなく、答案のページには記号と点数だけを刷った（説明は全部続きのページ・「→続く」もない）")
            continue
        段の値, 短x, 箱, key, 始め, 頭, n, ys = 決
        場所[key] = (ys[-1] - 説明の字 - 箱.y0 + 説明の行送り * 1.4) if ys else 場所.get(key, 0)
        段[i] = 2 if 近く else 段の値
        if 短.get("本文") and not 短x.get("本文"):
            段.setdefault("本文を続きへ", []).append(i)
        文 = [(x["指摘ID"], x.get("答案の上") if 段の値 == 1 else (x.get("誤り") or x.get("答案の上")) if 段の値 == 2 else "") for x in 残す指]
        説明[i] = {"ページ": p, "箱": fitz.Rect(箱.x0, 始め, 箱.x1, 箱.y1), "指摘": 文, "行": ys,
                 "本文": 短x["本文"] if 短x.get("本文") else None,
                 "頭": 頭, "続く": bool(指たち) or bool(短.get("満点")),
                 "段の値": 段の値, "短x": 短x, "指たち": 残す指, "鍵": key, "全体": 箱,
                 "数える続く": True if 近く else None, "点数": not 近く, "同じ行": bool(近く)}
        記録["説明"].append({"設問ID": i, "段": 段の値, "ページ": p, "共有の空き": bool(頭), "空き": [round(v, 1) for v in 箱], "数えた行": n})
        if 近く:
            欄ごと[i] = 近く
            記録["説明"][-1]["欄ごと"] = [{"欄": x["単位"], "置き方": x["置き方"], "空き": [round(v, 1) for v in x["箱"]], "数えた行": len(x["行"])} for x in 近く]
            置けた = {x["単位"] for x in 近く}
            最後の単位 = 続き道具.小問の名(最後の欄(i)) or 最後の欄(i)["欄ID"]
            入らない = [u for u in dict.fromkeys(続き道具.小問の名(欄[x["対象"]["欄ID"]]) or x["対象"]["欄ID"] for x in 指たち) if u not in 置けた and u != 最後の単位]
            記録["印"].append(f"{i}: 欄が分かれた設問の誤りの1文を欄の近くに置いた（{'・'.join(x['単位'] + '＝' + x['置き方'] for x in 近く)}"
                            f"・最後の欄 {最後の単位} の分と→続くは説明の箱・近くに入らない欄 {'・'.join(入らない) or 'なし'} は続きのページだけ。画像で見る）")
    記録["空いた罫線を越えた空き"] = 越えた罫線
    記録["右へ広げた空き"] = 広げた
    記録["得点欄で狭めた空き"] = 得点欄で狭めた
    記録["得点欄の左から始めた"] = 得点欄の左から始めた
    if マス目の下:
        記録["マス目の下の空き"] = マス目の下
        記録["印"] += [f"{i}: 空いたマスの行を越えて、欄の枠の下（書いた行の {w}pt 下）に説明を置いた（画像で見る・D-230）" for i, w in マス目の下.items()]
    記録["印"] += [f"{i}: 説明の空きが得点欄に当たったので、得点欄の左まで幅を {w}pt 狭めて下へ伸ばした（画像で見る・D-201）" for i, w in 得点欄で狭めた.items()]
    記録["筆跡を越えた空き"] = 越えた   # 英語の g・y などの下のはみ出し（10pt ほど）はよくあるので、印は生徒のメモらしい大きな飛び越しだけ
    if 越えた注記:   # D-128（ないときは書かない＝今までの配置.json は変わらない）
        記録["注記を越えた空き"] = 越えた注記
        for i, d in sorted(越えた注記.items()):
            記録["印"].append(f"{i}: 欄の外への書き足し（生徒の注記の矢印と字）の下に説明を置いた（罫線の {d}pt 下から）。作業/返却_p<n>.png で、説明がどの設問の物か読めるか見る")
    for i, d in sorted(越えた.items()):
        if d >= 越えたら印:
            記録["印"].append(f"{i}: 欄の下の筆跡（生徒のメモなど）を越えて説明の空きを取った（罫線の {d}pt 下から）。作業/返却_p<n>.png で、説明が筆跡から離れて読めるか見る")
    # 同じ空きに積んだ説明は設問の順に並べ直す（いちばん下の欄の設問が先に自分の欄の下を使うと、上の設問が後に来て
    # 「→10ページに続く」が「→9ページに続く」より先に出る・2026-11-16 項目6）。並べ直すと入らないときは元の順のまま印
    設問の順 = {s["設問ID"]: n for n, s in enumerate(基["設問"])}
    組 = {}
    for i, d in 説明.items():
        組.setdefault(d["鍵"], []).append(i)
    for key, ids in 組.items():
        新 = sorted(ids, key=設問の順.get)
        if len(ids) < 2 or 新 == ids:
            continue
        箱 = 説明[ids[0]]["全体"]
        使 = 0
        案 = {}
        for k, i in enumerate(新):
            d = 説明[i]
            頭 = "" if (k == 0 and i == 下の欄[d["ページ"]]["設問ID"]) else f"{部品.問の名(i)}："
            n = 行数(d["段の値"], d["指たち"], d["短x"], 箱.width, 頭, d.get("数える続く"), d.get("点数", True), d.get("同じ行", False))
            始め = max(箱.y0 + 使, 下限(d["ページ"], i))   # 並べ直しでも、下の欄の設問以外は下の欄の枠の下から（答案01 はここで枠に入った）
            ys = 行を並べる(始め, n, 線.get(key, []))
            if ys and ys[-1] + 3 > 箱.y1:
                案 = None
                break
            案[i] = (fitz.Rect(箱.x0, 始め, 箱.x1, 箱.y1), ys, 頭, n)
            使 = (ys[-1] - 説明の字 - 箱.y0 + 説明の行送り * 1.4) if ys else 使
        if not 案:
            記録["印"].append(f"{'・'.join(ids)}: 同じ空きの説明を設問の順に並べ直すと入らないので、元の順のまま")
            continue
        for i, (b, ys, 頭, n) in 案.items():
            説明[i].update(箱=b, 行=ys, 頭=頭)
            next(x for x in 記録["説明"] if x["設問ID"] == i).update(共有の空き=bool(頭), 数えた行=n)

    # ---- 配置 3c: 空いているのに段が下がった設問だけ、置き直す（D-212・本人 2026-11-29「生徒答案上の余白を有効活用できていない」） ----
    # 上の置き方は空きを止めた物（字の尾・空いた罫線・ごみ・得点欄・注記）を1回ずつしか越えない。2つ続くと（尾＋傾いた罫線、尾＋得点欄）下の半ページが
    # 空いたまま段3 になった。ここでは欄の最後の罫線の下から、1行ずつ「筆跡も線もない帯」に置く。行と行の間に残る物は、上と同じ決まりで越えてよい物
    # （空いた罫線・ごみ・欄のすぐ下の字の尾・自分の注記の枠の中）だけ。ほかの設問の説明・欄の枠・用紙の欄・置いた箱は越えず、動かさない。
    # 段が上がる向きだけ（段1 全文 → 本文なし → 段2 → 一部＝点の大きい指摘から入る分だけ）。置けなければ今までのまま
    def 傾きの幅(i, x0, x1):
        rows = 位置欄.get(最後の欄(i)["欄ID"], {}).get("行", [])
        return abs(材料.線のy(rows[-1]["下"], x1 / W) - 材料.線のy(rows[-1]["下"], x0 / W)) * H if rows else 0
    def 使った箱(j):
        d = 説明[j]
        n = sum(len(折り返す(説明の1行(k, s, "（ア）", d.get("点数", True)), d["箱"].width)) for k, s in d["指摘"] if s)
        return fitz.Rect(d["全体"].x0 - 2, d["行"][0] - 説明の字, d["全体"].x1 + 2, d["行"][-1] + 4) if d["行"] else None
    def 越えてよい(i, p, g, x0, x1, ya, yb, 尾まで):
        """行と行の間（ya〜yb）に残る黒が、全部越えてよい物か。"""
        注 = [R(n["枠"]) + (-3, -3, 3, 3) for n in 読.get("注記", []) if n.get("ページ") == p and n.get("欄ID") in {x["欄ID"] for x in 読["欄"] if x["設問ID"] == i}]
        外の区間 = lambda y: _注記の外(x0, x1, 注, y)
        黒行 = [y for y in range(int(ya), int(yb) + 1) if y > 尾まで and any(g.行に黒(y, u, v) for u, v in 外の区間(y))]   # 自分の注記の枠の中と、欄のすぐ下の字の尾は見ない
        runs = []
        for y in 黒行:
            if runs and y - runs[-1][-1] <= 1:
                runs[-1].append(y)
            else:
                runs.append([y])
        for run in runs:
            if len(run) <= 線の高さ + 傾きの幅(i, x0, x1) and g.行たちの黒([run[0] + d for d in range(-2, len(run) + 2)], x0, x1)[1] >= 線の列:
                continue
            if sum(g.行たちの黒([y], u, v)[0] for y in run for u, v in 外の区間(y)) <= ごみの黒:
                continue
            if 最後の欄(i).get("マス目") and run[-1] <= 尾まで + 40:   # マス目のすぐ下の印刷（「60字」）: 狭く、欄の中の同じ設問の物
                xs = [x for x in range(int(x0), int(x1)) if g.黒(fitz.Rect(x, run[0], x + 1, run[-1] + 1)) > 0]
                if xs and xs[-1] - xs[0] <= 45:
                    continue
            return False
        return True
    def 行を帯に置く(i, p, x0, x1, n, 始, 尾から, 限):
        """n 行の基準線。どの行の帯にも筆跡（1画素ずつ）・罫線・置いた物・ほかの説明がない。行の間に残る物は越えてよい物だけ。置けなければ None。"""
        g = 絵の(p)
        壁 = 置いた[p] + [R(x["枠"]) for x in 読["欄"] if x["ページ"] == p and x["設問ID"] != i] + [R(u["枠"]) for u in 用紙 if u["ページ"] == p] \
            + [b for j in 説明 if j != i and 説明[j]["ページ"] == p for b in [使った箱(j)] if b] \
            + [fitz.Rect(x["箱"]) for j, 近 in 欄ごと.items() if j != i and 説明[j]["ページ"] == p for x in 近]
        線y = g.横線(fitz.Rect(x0, 始, x1, 限))
        ys, 前 = [], 始
        y = 始 + 説明の字
        while len(ys) < n:
            if y + 3 > 限:
                return None
            帯 = fitz.Rect(x0, y - 説明の字 + 0.5, x1, y + 2.5)
            当 = any(o.intersects(帯) for o in 壁)
            if 当 or any(帯.y0 - 1 <= q <= 帯.y1 + 1 for q in 線y) or any(g.行に黒(v, x0, x1) for v in range(int(帯.y0), int(帯.y1) + 1)) or g.黒(帯) > 2:
                y += 1
                continue
            if any(o.intersects(fitz.Rect(x0, 前, x1, 帯.y0)) for o in 壁) and 帯.y0 - 前 > 1:   # 壁の向こうへは行かない
                return None
            if 帯.y0 - 前 > 1 and not 越えてよい(i, p, g, x0, x1, 前, 帯.y0, 尾から + 20 if not ys else 0):
                return None
            if ys and 帯.y0 - 前 > 越える窓:
                return None
            ys.append(y)
            前 = 帯.y1
            y += 説明の行送り
        return ys
    置き直した = {}
    for s in (基["設問"] if 余白を使い切る else []):
        i = s["設問ID"]
        d = 説明.get(i)
        無い = 説明なしも置き直す and not d and any(x.startswith(f"{i}: 説明の空きがなく") for x in 記録["印"])
        if 無い:
            d = {"ページ": 最後の欄(i)["ページ"], "行": [0], "段の値": 3}
        if not d or i in 欄ごと or not d["行"]:
            continue
        短 = 短評.get(i, {})
        短なし = dict(短, 本文=None)
        今の段, 本文なし = d["段の値"], i in 段.get("本文を続きへ", [])
        if 今の段 == 1 and not 本文なし:
            continue
        p = d["ページ"]
        e = 最後の欄(i)
        if e["ページ"] != p:
            continue
        rows = 位置欄.get(e["欄ID"], {}).get("行", [])
        罫下 = max(材料.線のy(rows[-1]["下"], 0.5) * H if rows else e["枠"][3] * H, 0)
        同じ設問 = [x for x in 読["欄"] if x["設問ID"] == i and x["ページ"] == p] if (e["枠"][2] - e["枠"][0]) * W < 200 else [e]   # 最後の欄が狭い（空所の下線）なら、同じ設問の欄の幅を合わせる
        x0, x1 = min(x["枠"][0] for x in 同じ設問) * W + 4, max(x["枠"][2] for x in 同じ設問) * W - 4
        限 = H - 余白 - 14
        得左 = [R(u["枠"]).x0 - 4 for u in 用紙 if u["ページ"] == p and u["種類"] == "得点欄" and R(u["枠"]).x0 > x0 + (x1 - x0) * 0.4 and R(u["枠"]).x0 < x1]
        指たち = sorted([x for x in 赤["指摘"] if x["設問ID"] == i], key=lambda x: 読む順[x["指摘ID"]])
        後段 = max([o.y1 for o in 置いた[p] if o.x0 < x1 and o.x1 > x0 and o.y1 > 罫下 - 2 and o.y0 < 罫下 + 25] + [罫下]) + 1
        狙い = [(1, 短, 指たち, None), (1, 短なし, 指たち, None)] if 今の段 > 1 else [(1, 短, 指たち, None)]
        if 今の段 == 3:
            狙い.append((2, 短なし, 指たち, None))
            重い順 = sorted(指たち, key=lambda x: (0 if x.get("重く書く") else 1, -abs(float(re.sub(r"[^0-9.]", "", 指摘の配置[x["指摘ID"]]["点数"].split("/")[-1]) or 0)) if 一部も書く else 0, 読む順[x["指摘ID"]]))
            if 一部も書く:
                for m in range(len(指たち) - 1, 0, -1):
                    残 = {x["指摘ID"] for x in 重い順[:m]}
                    for 欄名 in ("答案の上", "誤り"):
                        狙い.append((2, 短なし, [dict(x, 誤り=None, 答案の上=(x.get(欄名) or x.get("答案の上"))) if x["指摘ID"] in 残 else dict(x, 誤り=None, 答案の上=None) for x in 指たち], m))
            if 無い:
                狙い.append((3, 短なし, 指たち, None))
        # 判定印・ほめ言葉の印の右の端が説明の左の端に少しかぶるだけで、下の空き全部が壁になっていた（答案02 の「おしい！」が 6pt・D-397）。印のすぐ右からも試す
        かぶる = [o.x1 for o in 置いた[p] if 無い and o.x0 < x0 < o.x1 < x0 + 40 and o.y1 > 罫下 and o.y0 < 罫下 + 60]
        印の右 = [max(かぶる) + 3] if かぶる else []
        決 = None
        for 段の値, 短x, 指, 一部 in 狙い:
            for 左, 幅右 in [(左, 右) for 左 in [x0] + 印の右 for 右 in [x1] + ([min(得左)] if 得左 else [])]:
                n = 行数(段の値, 指, 短x, 幅右 - 左, "", True if 一部 else None)
                ys = 行を帯に置く(i, p, 左, 幅右, n, max(罫下 + 1, 後段), 罫下, 限)
                if ys:
                    決 = (段の値, 短x, 指, 一部, 左, 幅右, ys)
                    break
            if 決:
                break
        if not 決:
            continue
        段の値, 短x, 指, 一部, 左, 幅右, ys = 決
        箱 = fitz.Rect(左, ys[0] - 説明の字, 幅右, ys[-1] + 4)
        置き直した[i] = {"前": f"段{今の段}" + ("・本文なし" if 本文なし else ""), "後": f"段{段の値}" + (f"・一部{一部}/{len(指たち)}" if 一部 else "" if 短x.get("本文") or not 短.get("本文") else "・本文なし"),
                      "罫線から": round(ys[0] - 罫下, 1), "行": len(ys)}
        段[i] = 段の値
        外 = [x for x in 段.get("本文を続きへ", []) if x != i]
        if 短.get("本文") and not 短x.get("本文"):
            外.append(i)
        段.pop("本文を続きへ", None)
        if 外:
            段["本文を続きへ"] = 外
        文 = [(x["指摘ID"], x.get("答案の上") if 段の値 == 1 else (x.get("誤り") or x.get("答案の上")) if 段の値 == 2 else "") for x in 指]
        if 無い:
            記録["印"] = [x for x in 記録["印"] if not x.startswith(f"{i}: 説明の空きがなく")]
            記録["説明"].append({"設問ID": i, "ページ": p})
        説明[i] = {"ページ": p, "箱": 箱, "指摘": 文, "行": ys, "本文": 短x["本文"] if 短x.get("本文") else None, "頭": "",
                 "続く": bool(指たち) or bool(短.get("満点")), "段の値": 段の値, "短x": 短x, "指たち": 指, "鍵": (p, ("置き直し", i)), "全体": 箱,
                 "数える続く": True if 一部 else None, "点数": True, "同じ行": False}
        next(x for x in 記録["説明"] if x["設問ID"] == i).update(段=段の値, 共有の空き=False, 空き=[round(v, 1) for v in 箱], 数えた行=len(ys), 置き直し=置き直した[i])
    記録["余白へ置き直した"] = 置き直した

    # ---- 続きのページ（段を渡す）→ 記号・続く ----
    (答案 / "段.json").write_text(json.dumps(段, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    if まとめ is None:
        r = subprocess.run([sys.executable, str(ここ / "道具" / "続きのページを組む.py"), str(答案), "--段", str(答案 / "段.json")] + (["--姓", 姓] if 姓 else []),
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise 止める("続きのページ: " + (r.stdout + r.stderr).strip().splitlines()[-1])
        続 = json.loads((答案 / "続き.json").read_text(encoding="utf-8"))
    else:   # D-404: 続きは まとめた形.py が後で書き直す
        続 = {"記号": 仮の記号, "合計ページ数": len(doc) + まとめ["別紙"], "ページ": [], "続く": {}, "置き換えた字": []}
        (答案 / "続き.json").write_text(json.dumps(続, ensure_ascii=False), encoding="utf-8")
        記録["点"] = {k: v["点数"] for k, v in 指摘の配置.items()}
        記録["印の箱"] = {i: [p] + list(r) for i, (p, _, r) in 判定.items()}
        記録["印"] = [x for x in 記録["印"] if "説明" not in x]   # 今の形の説明の置き場の印は当てはまらない
        説明, 欄ごと, 段 = {}, {}, {}
    記号 = 続["記号"]
    合計 = 続["合計ページ数"]

    # ---- 描く ----
    for u in 用紙:   # 講評欄のページの絵は描く前の原本から作っておく（講評の字が線にかかるかを原本で見る・⑬）
        if u["種類"] == "講評欄":
            絵の(u["ページ"])
    描いた = [("記号 " + k, v["ページ"], v["箱"]) for k, v in 指摘の配置.items() if not v.get("同じ所")] + [("判定印 " + i, p, r) for i, (p, _, r) in 判定.items()]
    for p in range(1, len(doc) + 1):
        doc[p - 1].insert_font(fontname="zen", fontfile=FONT)
    font = 部品.混ぜた字体(FONT)   # 発音記号だけ別の字体（Inter）で測る・刷る（D-132）。has_glyph も発音記号は「ある」
    for 指 in 赤["指摘"]:
        a = 指摘の配置[指["指摘ID"]]
        if a.get("同じ所"):   # 主の箱に並べて刷る
            continue
        page = doc[a["ページ"] - 1]
        if a["下線"]:
            部品.下線([(page, p0, p1) for _, p0, p1 in a["下線"]])
        if a.get("かぎ括弧"):   # 欄全体: 欄の左の縦線と上下の短い横線（表現の表 かぎ括弧）
            bx, y0, y1 = a["かぎ括弧"]
            page.draw_polyline([(bx + 6, y0), (bx, y0), (bx, y1), (bx + 6, y1)], color=RED, width=部品.LINE_W)
            描いた.append(("かぎ括弧 " + 指["指摘ID"], a["ページ"], fitz.Rect(bx - 1, y0 - 1, bx + 7, y1 + 1)))
        label = "".join(記号[x] + 指摘の配置[x]["点数"] for x in 同じ所の仲間.get(指["指摘ID"], [指["指摘ID"]]))
        rect = a["箱"]
        if a["置き方"] == "引き出し線":
            end = a["下線"][-1][2]
            corner = min((rect.tl, rect.tr, rect.bl, rect.br), key=lambda c: abs(c.x - end.x) + abs(c.y - end.y))
            page.draw_line(end, corner, color=RED, width=0.6)
        if a["置き方"].endswith("字の後ろを白く"):
            page.draw_rect(fitz.Rect(rect.x0 + PAD - 0.5, rect.y0 + PAD + 0.5, rect.x1 - PAD + 0.5, rect.y1 - PAD), color=None, fill=(1, 1, 1))
        部品.字(page, fitz.Point(rect.x0 + PAD, rect.y1 - PAD - MARK * 0.15), label, FONT, 白い縁=a["白い縁"])
    for i, (p, 種類, r) in 判定.items():
        部品.判定印(doc[p - 1], 種類, (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2, 部品.判定印の大きさ[種類])
    for i, (p, 語, r) in ほめ.items():
        部品.ほめ言葉(doc[p - 1], r.x0 + 3.5, r.y1 - 3.5, 語, FONT)
        描いた.append(("ほめ言葉 " + i, p, r))
        記録["ほめ言葉"] = 記録.get("ほめ言葉", {}) | {i: 語}
    for u in 用紙:   # 小計（得点欄）
        if u["種類"] == "得点欄":
            g = 得点の設問[u["設問ID"]]
            b = R(u["枠"])
            s = str(g["小計"])
            size = 14
            tw = font.text_length(s, size)
            内 = fitz.Rect(b.x0 + 3, b.y0 + 2, b.x1 - 3, b.y1 - 2)
            置き, 下に字 = None, False
            for dy in (0.15, 0.05, 0.25):
                目 = 内.width * 0.3 - tw / 2   # 枠の左寄り（右下は「／満点」の印刷）。目に近い所から試す
                for k in sorted(range(0, int(内.width - tw)), key=lambda k: abs(k - 目)):
                    r = fitz.Rect(内.x0 + k, 内.y0 + 内.height * dy, 内.x0 + k + tw, 内.y0 + 内.height * dy + size)
                    if 絵の(u["ページ"]).黒(r) == 0:
                        if 刷った物の下を見る and 刷った物の下の字(絵の(u["ページ"]), r):   # C5 案1
                            下に字 = True
                            continue
                        置き = r
                        break
                if 置き:
                    break
            if 置き is not None and 下に字:
                記録["印"].append(f"{u['設問ID']}: 得点欄の小計を刷る所の下に薄い字か線があり、得点欄の中のほかの所に刷った（画像で見る・C5 案1）")
            if 置き is None and 小計を外へ置く:
                s = f"得点 {g['小計']}"   # 得点欄の外では何の数か分かるように
                tw = font.text_length(s, size)
                g絵, 壁 = 絵の(u["ページ"]), [R(x["枠"]) for x in 読["欄"] if x["ページ"] == u["ページ"]] + [R(x["枠"]) for x in 用紙 if x["ページ"] == u["ページ"] and x is not u] + [r for _, q, r in 描いた if q == u["ページ"]] + [x["箱"] for x in 説明.values() if x["ページ"] == u["ページ"]]
                候 = [fitz.Rect(x, y, x + tw, y + size) for d in range(3, 60, 2) for x in (b.x0, b.x0 - tw - d, b.x1 + d, b.x1 - tw)
                     for y in ((b.y0 - d - size, b.y1 + d) if x in (b.x0, b.x1 - tw) else (b.y0 + 2, b.y1 - size - 2, b.y0 - d, b.y1 + d - size))]
                置き = next((r for r in 候 if r.x0 >= 余白 and r.x1 <= W - 余白 and r.y0 >= 余白 and r.y1 <= H - 余白
                           and g絵.黒(fitz.Rect(r.x0 - 2, r.y0 - 1, r.x1 + 2, r.y1 + 1)) == 0 and not any(r.intersects(o) for o in 壁)
                           and not (刷った物の下を見る and 刷った物の下の字(g絵, r))), None)
                if 置き is not None:
                    記録["印"].append(f"{u['設問ID']}: 得点欄の中に小計を刷る空きがなく（生徒の字か線）、得点欄のすぐ外に「{s}」と刷った（どの設問の点か画像で見る）")
            if 置き is None:
                raise 止める(f"{u['設問ID']}: 得点欄の中に小計の字の置き場がない（枠の線か印刷にかかる）")
            部品.字(doc[u["ページ"] - 1], fitz.Point(置き.x0, 置き.y1 - 2), s, FONT, size=size, 白い縁=False)
            描いた.append(("小計 " + u["設問ID"], u["ページ"], 置き))
            記録["小計"].append({"設問ID": u["設問ID"], "字": s, "ページ": u["ページ"]})
    if 得点欄なしに小計 and not any(u["種類"] == "得点欄" for u in 用紙) and any(u["種類"] == "総得点欄" for u in 用紙):
        # D-236: 得点欄のない用紙（大学別の過去問）。生徒が答案のページで設問ごとの点を見られるように「13/15点」を刷る。
        # 判定印・ほめ言葉のすぐ右 → 欄の右の外 → 最後の行の下の右 → 欄の上の右。筆跡・印刷・置いた物に触れない所だけ。なければ刷らず印（小計は続きの見出しにある）
        説明の帯 = [(d["ページ"], fitz.Rect(d["箱"].x0, d["箱"].y0, d["箱"].x1, max([d["箱"].y0] + list(d["行"])) + 6)) for d in 説明.values()]
        for i in dict.fromkeys(e["設問ID"] for e in 読["欄"]):
            if i not in 得点の設問:
                continue
            s, size = f"{得点の設問[i]['小計']}/{得点の設問[i]['満点']}点", 11
            tw = font.text_length(s, size)
            e = 最後の欄(i)
            頭 = next(x for x in 読["欄"] if x["設問ID"] == i)
            rows = 位置欄.get(e["欄ID"], {}).get("行", [])
            底 = 材料.線のy(rows[-1]["下"], 0.5) * H if rows else R(e["枠"]).y1
            b, t = R(e["枠"]), R(頭["枠"])
            候 = []
            for p, r in [(p, r) for k, (p, *_, r) in list(ほめ.items()) + list(判定.items()) if k == i]:
                候 += [(p, r.x1 + d, r.y1 - size - 1) for d in (4, 8, 14)]
            候 += [(e["ページ"], b.x1 + d, 底 - size - k) for k in (1, 8, 15) for d in (4, 10, 18)]
            候 += [(e["ページ"], b.x1 - tw - d, 底 + k) for k in range(3, 42, 3) for d in (2, 20, 40)]
            候 += [(頭["ページ"], t.x1 - tw - d, t.y0 - size - k) for k in (1, 5, 9) for d in (2, 20, 40)]
            置き = None
            for p, x, y in 候:
                r = fitz.Rect(x, y, x + tw, y + size)
                外 = fitz.Rect(r.x0 - 3, r.y0 - 2, r.x1 + 3, r.y1 + 2)
                ほかの枠 = [R(q["枠"]) for q in 読["欄"] if q["ページ"] == p and q["設問ID"] != i] + [R(q["枠"]) for q in 用紙 if q["ページ"] == p and q["種類"] != "小問番号"]
                if r.x0 >= 余白 and r.x1 <= W - 余白 - 8 and r.y0 >= 余白 and r.y1 <= H - 余白 and 絵の(p).黒(外) <= 小計のごみ and 絵の(p).黒(r) <= 小計のごみ \
                        and not any(外.intersects(o) for _, q, o in 描いた if q == p) and not any(外.intersects(o) for q, o in 説明の帯 if q == p) \
                        and not any(外.intersects(o) for o in ほかの枠):
                    置き = (p, r)
                    break
            if 置き is None:
                記録["印"].append(f"{i}: 得点欄のない用紙で、小計「{s}」を刷る空きがなく、刷らなかった（小計は続きのページの見出しにある）")
                continue
            p, r = 置き
            部品.字(doc[p - 1], fitz.Point(r.x0, r.y1 - 2), s, FONT, size=size, 白い縁=False)
            描いた.append(("小計 " + i, p, r))
            記録["小計"].append({"設問ID": i, "字": s, "ページ": p, "箱": [round(v, 1) for v in r]})
    for i, d in 説明.items():
        page = doc[d["ページ"] - 1]
        行たち = []
        if d["頭"] and (d["本文"] or any(t for _, t in d["指摘"])):
            行たち.append(d["頭"].rstrip("："))
        for 指ID, t in d["指摘"]:
            if t:
                行たち += 折り返す(説明の1行(指ID, t, 記号[指ID], d.get("点数", True)), d["箱"].width)
        if d["本文"]:
            行たち += 折り返す(d["本文"], d["箱"].width)
        if d["続く"]:
            n = 続["続く"].get(i)
            if n is None:
                raise 止める(f"{i}: 続き.json に続く先がない")
            同じ = d.get("同じ行") and 行たち and 続くを同じ行に(d["段の値"], d["指たち"], d["箱"].width, d.get("点数", True))
            前 = ""
            if 前を指す矢印に印 and n < (矢印のページの番号 or 続き道具.原本の番号)(d["ページ"], 続["ページ"]):   # C5 案6
                入る = not 同じ and len(折り返す((d["頭"] if d["頭"] and not 行たち else "") + f"→{n}ページ（前）に続く", d["箱"].width)) == 1
                前 = "（前）" if 入る else ""
                記録["印"].append(f"{i}: 「→{n}ページに続く」が前のページを指す（{'字を「（前）」にした' if 入る else '「（前）」は入らず今の字'}・続きのページで見る・C5 案6）")
            if 同じ:
                行たち[-1] += f"　→{n}ページに続く"   # ㉝: 最後の欄の1文と同じ行（数えた時と同じ決め方）
            else:
                行たち.append((d["頭"] if d["頭"] and not 行たち else "") + f"→{n}ページ{前}に続く")
        next(x for x in 記録["説明"] if x["設問ID"] == i).update(描いた行=len(行たち), 始めのy=round(d["行"][0], 1) if d["行"] else None,
                                                             終わりのy=round(d["行"][len(行たち) - 1], 1) if 行たち else None)
        if len(行たち) > len(d["行"]):
            raise 止める(f"{i}: 説明の行が数えたより多い（{len(行たち)} > {len(d['行'])}）")
        for 行, y in zip(行たち, d["行"]):
            欠け = sorted({c for c in 行 if not c.isspace() and not font.has_glyph(ord(c))})
            if 欠け:   # フォントにない字は空白で刷られる（「～」U+FF5E は無く「〜」U+301C はある・A-11 の作り話で見つけた）
                raise 止める(f"{i}: 説明の字 {'・'.join(f'「{c}」(U+{ord(c):04X})' for c in 欠け)} が Zen Maru Gothic にない（「～」なら「〜」に書き直す）")
            部品.刷る(page, (d["箱"].x0, y), 行, 説明の字, color=RED)
            描いた.append((f"説明 {i}", d["ページ"], fitz.Rect(d["箱"].x0, y - 説明の字 + 1, d["箱"].x0 + font.text_length(行, 説明の字), y + 2)))
        d["使った"] = (d["行"][len(行たち) - 1] if 行たち else d["箱"].y0) - d["箱"].y0
    for i, 近く in 欄ごと.items():   # ㉝: 欄の近くに置いた誤りの1文（点数は刷らない・数えたのと同じ書き方）
        p = 説明[i]["ページ"]
        page = doc[p - 1]
        for x in 近く:
            行たち = [t for 指ID, s in x["指摘"] for t in 折り返す(説明の1行(指ID, s, 記号[指ID], False), x["箱"].width)]
            if len(行たち) > len(x["行"]):
                raise 止める(f"{i}: 欄 {x['単位']} の近くの説明の行が数えたより多い（{len(行たち)} > {len(x['行'])}）")
            for 行, y in zip(行たち, x["行"]):
                欠け = sorted({c for c in 行 if not c.isspace() and not font.has_glyph(ord(c))})
                if 欠け:
                    raise 止める(f"{i}: 説明の字 {'・'.join(f'「{c}」(U+{ord(c):04X})' for c in 欠け)} が Zen Maru Gothic にない（「～」なら「〜」に書き直す）")
                部品.刷る(page, (x["箱"].x0, y), 行, 説明の字, color=RED)
                描いた.append((f"説明 {i}", p, fitz.Rect(x["箱"].x0, y - 説明の字 + 1, x["箱"].x0 + font.text_length(行, 説明の字), y + 2)))
    # 講評
    講, 箱, 行, 入る = 講評の行(読, 赤, W, H)
    if len(行) > 入る:
        raise 止める(f"講評が欄に入らない: {len(行)} 行（入るのは {入る} 行）。講評を書き直す（字を小さくしない・切らない）")
    page = doc[講["ページ"] - 1]
    y = 箱.y0 + 講評の字
    for t in 行:
        if any(not c.isspace() and not font.has_glyph(ord(c)) for c in t):
            raise 止める(f"講評の字 {'・'.join(sorted({c for c in t if not c.isspace() and not font.has_glyph(ord(c))}))} が Zen Maru Gothic にない（「～」なら「〜」に書き直す）")
        部品.刷る(page, (箱.x0, y), t, 講評の字, color=RED)
        描いた.append(("講評", 講["ページ"], fitz.Rect(箱.x0, y - 講評の字 + 1, 箱.x0 + font.text_length(t, 講評の字), y + 2)))
        y += 講評の行送り
    記録["講評"] = {"行": len(行), "入る行": 入る, "最後の行の字": len(行[-1]) if 行 else 0, "1行の字": len(行[0]) if 行 else 0}
    if len(行) < 入る:
        記録["印"].append(f"講評欄が {入る - len(行)} 行余っている（欄はめいっぱい埋める・D-033）")
    if 講評の線を見る:   # 読み取りの講評欄の枠が広すぎると、講評の字が欄の線・印刷にかかる（最後の検査が見ていなかった・A-12 の ⑬・D-114）
        for 名, pp, r in [x for x in 描いた if x[0] == "講評"]:
            if (線 := 線にかかる(絵の(pp), fitz.Rect(r.x0, r.y0 + 1, r.x1, r.y1 - 3))):   # 字の体の高さだけ（下の端は欄の下の線に触れてよい）
                記録["検査"].append(("止める", f"講評の字が{線}にかかる（{pp} ページ・y {r.y0:.0f}）。読み取りの講評欄の枠が広すぎないか見て、"
                                           "枠を欄の線の内側に直して組み直す（講評を測り直す）"))
                break
    # 総得点・姓
    総 = next(u for u in 用紙 if u["種類"] == "総得点欄")
    b = R(総["枠"])
    s = str(得["合計"])
    at = fitz.Point(b.x0 + b.width * 0.55 - font.text_length(s, 16), b.y0 + b.height * 0.62)
    if 刷った物の下を見る:   # C5 案1
        初め = fitz.Rect(at.x, at.y - 13, at.x + font.text_length(s, 16), at.y + 2)
        pw, ph = 部品.ほめ言葉の箱("Perfect!", FONT)
        避 = [fitz.Rect(b.x1 - pw - 2, b.y0 + 2, b.x1 - 2, b.y0 + 2 + ph)] if 得["合計"] == 得["満点"] else []
        r = 欄の中の置き場(絵の(総["ページ"]), b, 初め, 避)
        if r is None:
            記録["検査"].append(("止める", "総得点の下に字（薄い鉛筆か線）があり、総得点欄の中に置き場がない。原本を切り抜いて見て、不具合メモに書き、本人に聞く（C5 案1）"))
        elif r != 初め:
            at = fitz.Point(r.x0, r.y1 - 2)
            記録["印"].append("総得点の下に字（薄い鉛筆か線）があり、総得点欄の中のほかの所に刷った（画像で見る・C5 案1）")
    部品.字(doc[総["ページ"] - 1], at, s, FONT, size=16, 白い縁=False)
    描いた.append(("総得点", 総["ページ"], fitz.Rect(at.x, at.y - 13, at.x + font.text_length(s, 16), at.y + 2)))
    記録["総得点"] = s
    if 得["合計"] == 得["満点"]:   # 答案全体が満点: 最終ページの合計の横に Perfect!
        w, h = 部品.ほめ言葉の箱("Perfect!", FONT)
        r = fitz.Rect(b.x1 - w - 2, b.y0 + 2, b.x1 - 2, b.y0 + 2 + h)
        部品.ほめ言葉(doc[総["ページ"] - 1], r.x0 + 3.5, r.y1 - 3.5, "Perfect!", FONT)
        記録["ほめ言葉"] = 記録.get("ほめ言葉", {}) | {"合計": "Perfect!"}
    添 = next((u for u in 用紙 if u["種類"] == "添削者欄"), None)
    if 姓 and 添:
        b = R(添["枠"])
        at = fitz.Point(b.x0 + (b.width - font.text_length(姓, 12)) / 2, b.y0 + b.height * 0.65)
        if 刷った物の下を見る:   # C5 案1
            初め = fitz.Rect(at.x, at.y - 10, at.x + font.text_length(姓, 12), at.y + 2)
            r = 欄の中の置き場(絵の(添["ページ"]), b, 初め)
            if r is None:
                記録["検査"].append(("止める", "添削者の姓の下に字（薄い鉛筆か線）があり、添削者欄の中に置き場がない。原本を切り抜いて見て、不具合メモに書き、本人に聞く（C5 案1）"))
            elif r != 初め:
                at = fitz.Point(r.x0, r.y1 - 2)
                記録["印"].append("添削者の姓の下に字（薄い鉛筆か線）があり、添削者欄の中のほかの所に刷った（画像で見る・C5 案1）")
        部品.字(doc[添["ページ"] - 1], at, 姓, FONT, size=12, 白い縁=False)
        描いた.append(("姓", 添["ページ"], fitz.Rect(at.x, at.y - 10, at.x + font.text_length(姓, 12), at.y + 2)))
        記録["姓"] = 姓
    else:
        記録["印"].append("添削者の姓がない（--姓。R-43）")
    # 通しのページ番号（答案のページの右下・印刷のページ番号は触らない・D-033）
    for p in range(1, len(doc) + 1):
        n = 続き道具.原本の番号(p, 続["ページ"])
        s = f"{n}/{合計}ページ"   # 続きのページの見出しと同じ書き方
        page = doc[p - 1]
        if 番号の箱[p] is None:   # 刷る空きがない（印・D-225）
            continue
        右, y1 = 番号の箱[p]                  # 大きな枠の右下の角にそろえる（本人 2026-11-16）。角に印刷があれば上げた所（配置 2b）
        tw = font.text_length(s, 8)
        r = fitz.Rect(右 - 3 - tw, y1 - 8, 右 - 3, y1 + 1)
        if 絵の(p).黒(r) > INK_MAX:
            raise 止める(f"{p} ページ: 通しのページ番号の置き場（枠の右下）に筆跡か印刷がある")
        page.insert_text((r.x0, y1 - 1), s, fontsize=8, fontname="zen", color=(0.2, 0.2, 0.2))
        描いた.append(("通しの番号", p, r))
        if r.x1 > W - 余白 + 0.5 or r.y1 > H - 余白 + 1.5:   # 箱の下は字の下より 1pt 低い
            記録["検査"].append(("止める", f"{p} ページ: 通しのページ番号が 1cm の余白に出る（右 {r.x1:.0f}・下 {r.y1:.0f}。用紙の枠の線の測り違いを見る・R-84）"))

    欄の枠 = [(x["ページ"], x["設問ID"], R(x["枠"])) for x in 読["欄"]]
    for a in range(len(描いた)):
        na, pa, ra = 描いた[a]
        if na.startswith("説明") and 絵の(pa).黒(ra) > INK_MAX:
            記録["検査"].append(("止める", f"{na}: 説明の字の行に筆跡がかかる（{絵の(pa).黒(ra)} 画素）"))
        if na.startswith("説明"):   # 説明はほかの設問の欄の枠に入れない（D-069 の壁・A-4b・D-074）
            for pp, s, f in 欄の枠:
                inter = fitz.Rect(ra) & f
                if pp == pa and s != na.split()[1] and inter.width > 0.5 and inter.height > 0.5:
                    記録["検査"].append(("止める", f"{na}: 説明が{部品.問の名(s)} の欄の枠に入る（{pa} ページ）"))
                    break
        for b2 in range(a + 1, len(描いた)):
            nb, pb, rb = 描いた[b2]
            if pa == pb and ra.intersects(rb) and na.split()[0] != nb.split()[0] or (pa == pb and na == nb and False):
                inter = fitz.Rect(ra) & rb
                if inter.width > 0.5 and inter.height > 0.5:
                    記録["検査"].append(("止める", f"重なり: {na} と {nb}（{pa} ページ）"))
    for 指ID, a in 指摘の配置.items():   # 下線が筆跡にかかる割合（試しの 重ね書き.py の検査）
        g = 絵の(a["ページ"])
        hit = n = 0
        for _, p0, p1 in a["下線"]:
            for xx in range(int(p0.x * g.k), int(p1.x * g.k)):
                t = (xx / g.k - p0.x) / max(0.01, p1.x - p0.x)
                yy = int((p0.y + t * (p1.y - p0.y)) * g.k)
                n += 1
                ry = [int(材料.線のy(L, xx / g.g.w) * g.g.h) for L in g.罫線]
                if any(g.g(xx, y2) < 128 for y2 in range(yy - 1, yy + 2) if all(abs(y2 - q) > 2 for q in ry)):
                    hit += 1
        割合 = hit / max(1, n)
        if 割合 > 0.15:
            記録["検査"].append(("印", f"{指ID}: 下線が筆跡にかかる（列の {割合:.0%}）"))
        記録["下線と筆跡"] = 記録.get("下線と筆跡", {}) | {指ID: round(割合, 3)}

    # ---- 合体 ----
    if まとめ is not None:   # 字の埋め込みは、説明を置いた後に まとめた形.py が 1 回だけ絞る
        doc.save(答案 / "返却.pdf", garbage=4, deflate=True)
        記録.update(形="まとめた形", 記号=記号, 段={}, 合計ページ数=合計, 説明の使った高さ={})
        return 記録
    続doc = fitz.open(答案 / "続き.pdf")
    out = fitz.open()
    k = 0
    for p in range(1, len(doc) + 1):
        out.insert_pdf(doc, from_page=p - 1, to_page=p - 1)
        for pg in 続["ページ"]:
            if pg["原本ページ"] == p:
                out.insert_pdf(続doc, from_page=k, to_page=k)
                k += 1
    if out.page_count != 合計:
        raise 止める(f"合体したページ数 {out.page_count} ≠ 合計 {合計}")
    out.subset_fonts()   # 埋め込みのフォントを使った字だけにする（容量・R-03）
    部品.足した字体を仕上げる(out)   # 3 つ目の字体の写しの表（D-182）
    out.save(答案 / "返却.pdf", garbage=4, deflate=True)
    記録["記号"] = 記号
    記録["段"] = 段
    記録["合計ページ数"] = 合計
    記録["説明の使った高さ"] = {i: round(d["使った"], 1) for i, d in 説明.items()}
    return 記録


def 確かめる(答案: Path, 記録: dict) -> list[tuple[str, str]]:
    """返却.pdf を開き直して見る（止める／印）。"""
    出 = []
    p = 答案 / "返却.pdf"
    大きさ = p.stat().st_size
    if 大きさ >= 4 * 1024 * 1024:
        出.append(("止める", f"容量 {大きさ / 1e6:.1f}MB（4MB 未満・R-03）"))
    for x in 記録["指摘"]:
        if x["筆跡の画素"] > INK_MAX:
            出.append(("止める", f"{x['指摘ID']}: 記号の箱に筆跡 {x['筆跡の画素']}"))
        if x["置き方"] == "引き出し線":
            出.append(("印", f"{x['指摘ID']}: 引き出し線で置いた"))
    for 指ID, a in ((x["指摘ID"], x) for x in 記録["指摘"]):
        pass
    得 = json.loads((答案 / "得点.json").read_text(encoding="utf-8"))
    doc = fitz.open(p)
    全文 = "".join(pg.get_text() for pg in doc).replace("\n", "")
    if str(得["合計"]) not in 全文:
        出.append(("止める", "総得点が返却.pdf にない"))
    # 短評の一言は答案のページか続きのページのどこかに刷られる（今週の不具合メモ 29: 部分点の設問の一言が「続きへ」と言いながら消えた）。
    # 段.json の「本文を続きへ」は当てにせず、全部の一言を刷った文から探す（空白・改行は除いて比べる）
    詰めた全文 = re.sub(r"\s", "", 全文)
    for 短 in json.loads((答案 / "赤入れ.json").read_text(encoding="utf-8"))["短評"]:
        if 短.get("本文") and re.sub(r"\s", "", 読めない字.刷る形(短["本文"])[0]) not in 詰めた全文:
            出.append(("止める", f"{短['設問ID']}: 短評の一言が返却.pdf のどこにも刷られていない"))
    for k, pg in enumerate(doc):   # 確認の時の読めない字の印は生徒に見せない（A-5・D-071）
        for m in 読めない字.残り(pg.get_text().replace("\n", "")):
            出.append(("止める", f"{k + 1}ページ: 読めない字の印「{m}」が刷られている（生徒向けの言い方「{読めない字.生徒向け}」で刷る）"))
    続 = json.loads((答案 / "続き.json").read_text(encoding="utf-8"))
    if 続["ページ"] and 続["ページ"][-1]["番号"] == len(doc):   # R-43（D-204）: 本当の最後のページが続きのときも、合計得点と添削者名がある
        末 = "".join(doc[-1].get_text().split())
        for 要る, 名 in ((f"合計得点{記録['総得点']}/", "合計得点"), (f"添削者：{記録['姓']}" if 記録.get("姓") else "", "添削者の姓")):
            if 要る not in 末:
                出.append(("止める", f"最終ページ（続き）に{名}がない（R-43）"))
    for 指ID, 記 in 記録["記号"].items():
        if 記 not in 全文:
            出.append(("止める", f"{指ID}: 記号 {記} が返却.pdf にない"))
    for x in 記録["小計"]:
        if x["字"] not in 全文:
            出.append(("止める", f"{x['設問ID']}: 小計が返却.pdf にない"))
    出 += 記録["検査"]
    記録["返却のSHA256"] = 得点道具.SHA(p)
    for i, d in 記録["段"].items():
        if i == "本文を続きへ":
            出.append(("印", f"短評の本文が答案のページに入らず、続きのページに載せた: {'・'.join(d)}"))
        elif d >= 2:
            出.append(("印", f"{i}: 段{d}（答案のページに答案の上の全文が入らない）"))
    出 += [("印", x) for x in 記録["印"]]
    出 += [("印", f"置き換えて刷った字（フォントにない原本の字）: {x}") for x in 続.get("置き換えた字", [])]
    出 += [("印", f"{x}: 刷った減点の和が失点より多い（区分の満点で止めた）。続きのページの小計の横に「（区分の満点まで）」と刷った（C5 案3）")
          for x in 続.get("区分の満点まで", [])]   # 今週の不具合メモ 35・手順書 06 の表
    # 判定印・ほめ言葉が字の行の中（左右の両方に字）に置かれていないか（今週の不具合メモ 23・28。置き場を選ぶ物差しとは別に測った値）
    for x in 記録["判定印"]:
        for 名, v in (("判定印", x.get("左右の字")), ("ほめ言葉の印", x.get("ほめ言葉の左右の字"))):
            if v and min(v) > 4 and max(v) > 20:   # 弱い側は 4 画素までのごみを許す（答案02 の × は右が 6 画素で、余裕は小さい）
                出.append(("止める", f"{x['設問ID']}: {名}の左右の両方に字がある（字の行の中に置いた・左 {v[0]}・右 {v[1]} 画素）"))
    # はみ出し: 置いた箱がページの1cm の内側
    for x in 記録["指摘"] + 記録["判定印"]:
        b = x["箱"]
        if b[0] < 余白 - 0.5 or b[2] > 595 - 余白 + 0.5:
            出.append(("止める", f"{x.get('指摘ID') or x.get('設問ID')}: 1cm の余白の外"))
    return 出


def 見る(答案: Path):
    doc = fitz.open(答案 / "返却.pdf")
    (答案 / "作業").mkdir(exist_ok=True)
    for i, pg in enumerate(doc):
        pg.get_pixmap(dpi=90).save(答案 / "作業" / f"返却_p{i + 1}.png")


def 二回目で止める(答案: Path) -> bool:
    """D-154（A-13 ①）: 2回目（手順書 05 の 10）が済んでいない答案は組まない（True を返す）。予行演習と写しは印の1行を出して通す。"""
    if not 二回目を見る:
        return False
    止め二, 印二 = _読み込む("二回目", "確認画面/二回目.py").組版の前に(答案)
    if 印二:
        print(印二)
    for s in 止め二:
        print("止め:", s)
    if 止め二:
        print("止める: 2回目の確認が済んでいないので組まない（手順書 05 の 10・止めの理由のとおりにしてから組む）")
    return bool(止め二)


def まとめた形の見た目を試す() -> bool:
    """D-406: ①判定印の候補に薄い鉛筆の字があれば後回し ②短い文が印刷の行をはさんで割れない。どちらも、直しを外すと前の置き方に戻ること。"""
    紙 = fitz.open()
    pg = 紙.new_page(width=595, height=842)
    pg.draw_rect(fitz.Rect(74, 148, 84, 158), color=None, fill=(0.7, 0.7, 0.7))   # 番号の右の薄い鉛筆（灰色 178）
    絵, 番 = ページの絵(pg, []), fitz.Rect(58, 146, 70, 160)
    前 = 上下を避けて置く(番, 13, 13, 絵, [], 右端=595 - 余白)
    後 = 上下を避けて置く(番, 13, 13, 絵, [], 右端=595 - 余白, 薄い字も=True)
    当1 = 前 is not None and 後 is not None and 絵.薄い鉛筆(前) > INK_MAX and 絵.薄い鉛筆(後) == 0
    print(f"  {'○' if 当1 else '×'} 判定印の候補に薄い鉛筆の字があれば後回し（{後}）・直しを外すと字の上（{前}）（D-406）")
    import types
    ま = _読み込む("まとめた形", "まとめた形.py")
    ま.用意(types.SimpleNamespace(**globals()))
    pg.insert_text((100, 325), "for his birthday.", fontsize=11)   # 欄の下 300 の 1 行分だけ下にある印刷の行
    g = ま.絵(pg)
    行 = ま.行に([("文", "作り話の短評です。" * 6)], 300)
    割, 続 = (ま.置く(g, 100, 400, 300, 500, 行, 割らない=x) for x in (False, True))
    当2 = 1 < len(行) <= 3 and ま.文の割れ(行, 割, ま.LH) == 1 and ま.文の割れ(行, 続, ま.LH) == 0 and 続[0] > 325
    print(f"  {'○' if 当2 else '×'} 短い文が印刷の行をはさんで割れない（{続}）・直しを外すと割れる（{割}）（D-406）")
    return 当1 and 当2


形たち = ("今の形", "まとめた形")


def 返却の形(答案: Path | None = None) -> str:
    """道具/設定.json の「返却の形」（なければ今の形・D-404）。案件に版の記録があればその版の形（D-408）。"""
    版 = _読み込む("版", "版.py")
    if 答案 is not None and (v := 版.案件の版(版.答案の案件(答案))):
        return 版.版たち[v]["返却の形"]
    return json.loads((ここ / "道具" / "設定.json").read_text(encoding="utf-8")).get("返却の形", 形たち[0])


def 形を選んで組む(答案: Path, 姓: str | None, 形: str) -> tuple[dict, list]:
    """（配置の記録, 検査の結果）。まとめた形で組めないか検査で止まるときは、止めずに今の形で組み直して印を出す（D-404）。"""
    訳 = None
    if 形 == "まとめた形":
        import types
        ま = _読み込む("まとめた形", "まとめた形.py")
        try:
            ま.用意(types.SimpleNamespace(**globals()))
            記録 = ま.組む(答案, 姓)
            出 = 確かめる(答案, 記録)
            止 = [x[1] for x in 出 if x[0] == "止める"]
            if not 止:
                return 記録, 出
            訳 = 止[0]
        except Exception as e:   # どんな失敗でも今の形へ戻る（今の形が止まれば今までどおり止まる）
            訳 = f"{type(e).__name__}: {e}"
    記録 = 組む(答案, 姓)
    if 訳:
        記録["印"].append(f"まとめた形で組めず、今の形で組んだ（{訳}・D-404）")
    return 記録, 確かめる(答案, 記録)


def main() -> int:
    引数 = sys.argv[1:]
    if 引数 == ["--試す"]:
        return 試す()
    if len(引数) == 2 and 引数[0] == "--講評を測る":   # 組版の前に講評の行を測る（手順書 05）
        n, 入る, 最後 = 講評を測る(Path(引数[1]))
        print(f"講評: {n} 行（欄に入るのは {入る} 行・最後の行は {最後} 字）。" +
              ("入らない → 書き直す" if n > 入る else "ぴったり" if n == 入る else f"{入る - n} 行余る → 書き足す（欄はめいっぱい埋める）"))
        return 1 if n > 入る else 0
    姓 = None
    if "--姓" in 引数:
        i = 引数.index("--姓")
        姓 = 引数[i + 1]
        del 引数[i:i + 2]
    形 = None
    if "--形" in 引数:   # この答案だけ変える（今の形 ↔ まとめた形・D-404）
        i = 引数.index("--形")
        形 = 引数[i + 1] if i + 1 < len(引数) else ""
        del 引数[i:i + 2]
    if 形 is None:
        形 = 返却の形(Path(引数[0]) if len(引数) == 1 else None)
    if 形 not in 形たち:
        print(f"止める: 返却の形「{形}」は {'・'.join(形たち)} のどちらかにする（道具/設定.json か --形）")
        return 1
    if len(引数) != 1:
        print(__doc__)
        return 2
    答案 = Path(引数[0])
    if 姓 is None:   # いつもの姓（道具/設定.json・本人 2026-11-16）
        姓 = json.loads((ここ / "道具" / "設定.json").read_text(encoding="utf-8")).get("添削者の姓")
    # 組む前に受け渡しの検査（基準・採点・得点・赤入れ）を通す。古い基準のまま組んで、問題の英文の漏れなどが返却PDF に出ないように（本人 2026-11-18「by all の文がない」）
    受 = _読み込む("受け渡し", "受け渡しを確かめる.py")
    r受 = 受.確かめる(答案)
    if r受.止めた決まり():
        受.表示(r受, str(答案))
        print("止める: 受け渡しの検査が通らないので組まない（上の止めを直してから組む）")
        return 1
    if 二回目で止める(答案):
        return 1
    止め凍, 印凍 = 受.赤入れの凍結を見る(答案)   # D-380: 赤入れの凍結と 8b の意味の点検・8c の書き込みの質問の記録（手順書 05 の 8b・9）
    if 印凍:
        print(印凍)
    if 止め凍:
        for x in 止め凍:
            print("止め:", x)
        print("止める: 赤入れの凍結と意味の点検（手順書 05 の 8b・9）が済んでいないので組まない")
        return 1
    try:
        記録, 出 = 形を選んで組む(答案, 姓, 形)
    except 止める as e:
        print(f"止める: {e}")
        return 1
    見る(答案)
    記録["検査の結果"] = 出
    (答案 / "配置.json").write_text(json.dumps(記録, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for 重, 中 in 出:
        print(f"  {重} {中}")
    止 = any(x[0] == "止める" for x in 出)
    print(f"返却.pdf: {記録['合計ページ数']} ページ・段 {記録['段']}・講評 {記録['講評']['行']}/{記録['講評']['入る行']} 行。"
          f"{'止める' if 止 else '合格'}（印 {sum(1 for x in 出 if x[0] == '印')}）。作業/返却_p<n>.png を自分で見る")
    return 1 if 止 else 0



# ---------- 試す（作り話の用紙で、書き込み位置から返却PDFまで） ----------
# 形 "カッコ" の作り話（自作の英文・A-11）。カッコの書き込みは (行, 字の位置, カッコ)。字の位置はその字の前（開き）か後ろ（閉じ）
分かれた欄の線 = [(80, 240, 200), (300, 480, 200), (80, 240, 262)]   # 作り話の「分かれた欄」: (a)(b)(c) の下線（左・右・y）
分かれた欄の字 = ["作り話の答え", "彼は本を読んだ", "駅で会いました"]
カッコの英文 = ["After the long meeting, the members decided that they would walk",
              "to the station together because the rain had stopped."]
カッコの左, カッコの行 = 80, (104, 124)
カッコの書き込み = [(0, 0, "("), (0, 22, ")"), (0, 44, "("), (1, 0, "("), (1, 14, ")"), (1, 14, ")"), (1, 24, "("), (1, 52, ")")]
カッコの読み = ["(After the long meeting), the members decided (that they would walk",
              "(to the station)) together (because the rain had stopped)."]   # that 節をマルカッコで開き、station の後ろで二重に閉じた


def 作り話の案件(根: Path, 赤入れを変える=None, 下の欄=700, 二問=False, 形=()) -> Path:
    """1ページの作り話の答案（活字で書いた答え・罫線・小問番号・得点欄・大きな枠・最終の欄）と、読み取りから赤入れまでのファイル。答案フォルダを返す。
    形（A-3 の答案で止まった形・D-069）: "はみ出し"＝設問1の最後の行の字が罫線の下へ出る／"メモ"＝設問1の欄の下の右に生徒のメモと矢印／
    "白紙"＝設問2（二問）を白紙の欄にする／"下まで字"＝設問1の欄の下を最終の欄の上まで字で埋める（本当に置き場がない）／
    "番号を左へ"＝設問2の小問番号を左へ（設問2の判定印が設問1の欄の下の空きを先に止めないように）／
    "空いた罫線"＝設問2（二問）の欄の罫線を1本多く刷り、生徒は上の2行だけに書く（枠の下は 406pt・A-4b）／
    "右下に印刷"＝ページ表示が枠の右の線まで続き角の内側にかかる（長文読解2・不具合メモ 20）／"右下も塞ぐ"＝その上も生徒の字で塞がる／"傾いた枠"＝角の近くの右の線が上より 7pt 左（と右下に印刷）／
    "カッコ白紙"（"カッコ" "和訳白紙" と一緒に）＝カッコの欄は印刷の英文だけで和訳も白紙＝設問の白紙（不具合メモ 19）"""
    import hashlib
    (根 / "受領").mkdir(parents=True, exist_ok=True)
    答案 = 根 / "答案" / "答案01"
    課題 = 根 / "課題" / "英語_作り話_01"
    答案.mkdir(parents=True, exist_ok=True)
    課題.mkdir(parents=True, exist_ok=True)
    pdf = 根 / "受領" / "答案01.pdf"
    doc = fitz.open()
    pg = doc.new_page(width=595, height=842)
    pg.insert_font(fontname="zen", fontfile=FONT)
    if "傾いた枠" in 形:   # スキャンの傾きで、角の近くの右の線が上の右の線より左にある（精読の答案07・D-078）。右の線は 760pt で 566 → 559 にずれる
        for a, b in (((34, 80), (566, 80)), ((34, 80), (34, 818)), ((34, 818), (559, 818)), ((566, 80), (566, 760)), ((559, 760), (559, 818))):
            pg.draw_line(a, b, color=(0, 0, 0), width=1.0)
    elif "縁の線" in 形:   # 右の線は 780pt まで（番号が枠の外へ出ても枠の線にかからない形・D-206）
        for a, b in (((34, 80), (560, 80)), ((34, 80), (34, 818)), ((34, 818), (560, 818)), ((560, 80), (560, 780))):
            pg.draw_line(a, b, color=(0, 0, 0), width=1.0)
    else:
        pg.draw_rect(fitz.Rect(34, 80, 560, 818), color=(0, 0, 0), width=1.0)      # 大きな枠
    if "縁の線" in 形:   # スキャンの縁の細い線（用紙の枠の外・紙の端近く）を枠の右の線と取り違える（D-206）
        pg.draw_line((585, 30), (585, 835), color=(0, 0, 0), width=0.9)
    if "右下に印刷" in 形 or "右下も塞ぐ" in 形 or "傾いた枠" in 形:   # 長文読解2 の用紙: ページ表示が枠の右の線まで続き、角の内側にかかる（今週の不具合メモ 20）
        表示 = "作り話の講座の長い名前／作り話の先生／第1回（1/1）ページ"
        pg.insert_text((558 - fitz.Font(fontfile=FONT).text_length(表示, 9), 811), 表示, fontsize=9, fontname="zen")
        if "右下も塞ぐ" in 形:   # 表示の上も上げる上限まで生徒の字で埋まる → 止める
            for yy in (790, 800):
                pg.insert_text((470, yy), "めもめもめも", fontsize=9, fontname="zen")
    elif "角の近くに印刷" in 形:   # 京大英語特講の用紙: ページ表示が角の少し手前で終わり、短い番号は右に入るが2桁/2桁の番号はかかる（D-120）
        f = fitz.Font(fontfile=FONT)
        終わり = 557 - (f.text_length("1/1ページ", 8) + f.text_length("88/88ページ", 8)) / 2
        表示 = "作り話の講座／第1回（1/1）ページ"
        pg.insert_text((終わり - f.text_length(表示, 9), 813), 表示, fontsize=9, fontname="zen")
    else:
        pg.insert_text((240, 806), "作り話の講座（1/1）ページ", fontsize=10, fontname="zen")
    行 = ["作り話の答えはここにあります。", "彼はその本を読んだことがない。", "私たちは昨日駅で会いました。"]
    if "字数で行いっぱい" in 形:   # 最後の行がマス目の右の端まで（字数の記号を最後の字の右に置けない・D-114）
        行[2] = "私たちは昨日駅で会いました。あい"
    if "下の行の下線" in 形:   # 2行目（誤りの所の下の行）が短く、その終わりに別の指摘の下線（名大英語の予行演習の答案03 の 1-6 の形・㉒・D-115）
        行[2] = "私たちは駅で"
    if "読めない字" in 形:   # 確定した読み取りに読めない字の印（答案03 の 7・A-5）。位置の見積もりを合わせるため、作り話では用紙にも同じ字を書く
        行[1] = "彼はその[読めません]だことがない。"
    y = 160
    pg.draw_rect(fitz.Rect(56, 146, 70, 160), color=(0, 0, 0), width=0.8)      # 小問番号
    pg.insert_text((59, 157), "1", fontsize=10, fontname="zen")
    if "番号の右に字" in 形:   # 番号のすぐ右から書き始める（ハイレベル国公立大英語の答案03・D-143）: 番号の高さの右に字の画（縦の線）。
        # 判定印（△ 13pt）の今までの置き場 73〜86 から 3.4pt（決まりの 3pt は空いているが、触れて見える）
        for x in (90, 96, 104, 112, 120):
            pg.draw_line((x, 147), (x, 159), color=(0, 0, 0), width=1.2)
    if "下が短い" in 形:   # 設問のいちばん下の欄が短い（左の細い下線に1語・語を別々の欄に書く抜き出し・D-106）
        行[2] = "駅で。"
    for j in range(0 if "分かれた欄" in 形 else len(行) + 1):
        pg.draw_line((80, y + 34 * j), (200 if "下が短い" in 形 and j == len(行) else 480, y + 34 * j + (8 if "尾と傾いた罫線" in 形 else 0)), color=(0, 0, 0), width=1.0)
    if "分かれた欄" in 形:   # 欄が分かれた設問（(a)(b) が同じ行・(c) が下の行・名大英語特講の問5 の形・D-110）。語は作り話
        for (x0, x1, yy), t in zip(分かれた欄の線, 分かれた欄の字):
            pg.draw_line((x0, yy), (x1, yy), color=(0, 0, 0), width=1.0)
            pg.insert_text((x0 + 10, yy - 6), t, fontsize=18, fontname="zen")
        if "上の欄の下に字" in 形 or "上の欄の下に字2" in 形:   # (a) の下に生徒のメモ（(a) の近くに入らない）
            pg.insert_text((90, 224), "めもめもめも", fontsize=12, fontname="zen")
        if "最後の欄の右に線" in 形:   # 右の端の近くに用紙の縦の線（東大英語A 2023 の 3-(C)・D-225）
            pg.draw_line((492, 226), (492, 290), color=(0, 0, 0), width=1.5)
            pg.insert_text((90, 282), "めもめもめもめもめもめもめも", fontsize=12, fontname="zen")   # (c) の下
            pg.insert_text((90, 224), "めもめもめも", fontsize=12, fontname="zen")
        if "最後の欄の右に字" in 形:   # (c) の右を生徒の字で塞ぐ（最後の欄の1文と→続くの置き場がない → 仮に置いた1文を戻して今の置き方）
            for yy in (244, 258):
                pg.insert_text((275, yy), "めもめもめもめもめもめもめもめも", fontsize=12, fontname="zen")
            pg.insert_text((90, 282), "めもめもめもめもめもめもめも", fontsize=12, fontname="zen")   # (c) の下も
        if "上の欄の下に字2" in 形:   # (b) の下と右も塞ぐ（どの欄の近くにも入らない）
            for yy in range(216, 296, 14):
                pg.insert_text((300, yy), "めもめもめもめもめも", fontsize=12, fontname="zen")
    if "マス目" in 形:   # 字数指定のマス目（1行16マス・25pt・1マス1字）と、最後の行の下の右に印刷「48字」（今週の不具合メモ 2・D-076）
        for k in range(17):
            pg.draw_line((80 + 25 * k, y), (80 + 25 * k, y + 34 * len(行)), color=(0, 0, 0), width=0.8)
        for j, t in enumerate(行):
            for k, c in enumerate(t):
                if "詰めたマス目" in 形:   # 行の間にすき間のないマス目（字がマスの上下いっぱい・名大英語の 50字・D-109）
                    pg.insert_text((80 + 25 * k + 1, y + 34 * j + 32), c, fontsize=23, fontname="zen")
                    for dx in (5, 19):   # 手書きの字はマスの上下いっぱい（上と下の2本に分け、マスの縦線には数えない）
                        pg.draw_line((80 + 25 * k + dx, y + 34 * j + 2), (80 + 25 * k + dx, y + 34 * j + 13), color=(0, 0, 0), width=1.2)
                        pg.draw_line((80 + 25 * k + dx, y + 34 * j + 20), (80 + 25 * k + dx, y + 34 * j + 32), color=(0, 0, 0), width=1.2)
                else:
                    pg.insert_text((80 + 25 * k + 3.5, y + 34 * j + 26), c, fontsize=18, fontname="zen")
        if "空いたマス" not in 形:
            pg.insert_text((455, y + 34 * len(行) + 6), "48字", fontsize=5, fontname="zen")
    elif "和訳白紙" not in 形 and "分かれた欄" not in 形:   # 和訳白紙: カッコは書いたが和訳の欄は白紙（答案13 の 1-(4)・A-11）
        for j, t in enumerate(行):
            if "消し線" in 形 and j == 1:   # 2行目の「その」と「本」の間に、生徒が線で消した字「見」が残る（読み取りは消した字を写さない・手順書 02 の 4・想定の表 D-176）
                t = t[:4] + "見" + t[4:]
                x消 = 90 + fitz.Font(fontfile=FONT).text_length(t[:4], 18)
                pg.draw_line((x消 - 1, y + 34 * j + 19), (x消 + 19, y + 34 * j + 19), color=(0, 0, 0), width=1.6)
            pg.insert_text((90, y + 34 * j + 26), t, fontsize=18, fontname="zen")
    if "カッコ" in 形:   # 長文読解: 設問1の和訳の欄の上に印刷の英文があり、生徒がカッコを書き込む（今週の不具合メモ 10・A-11）。英文は自作
        for j, t in enumerate(カッコの英文):
            pg.insert_text((カッコの左, カッコの行[j]), t, fontsize=11, fontname="helv")
        済み = []
        for j, k, c in ([] if "カッコ白紙" in 形 else カッコの書き込み):   # カッコ白紙: 生徒はカッコも和訳も書いていない（答案13 の 1-(4)・不具合メモ 19）   # 手書きらしいカッコ（字の上下へ 1.5 倍ほどはみ出す）。同じ所の2つ目は 4pt ずらす
            bx = カッコの左 + fitz.get_text_length(カッコの英文[j][:k], fontname="helv", fontsize=11) + (-3.5 if c in "([<" else 1.5) + 4 * 済み.count((j, k))
            済み.append((j, k))
            yb = カッコの行[j]
            if c in "()":
                d = 1 if c == "(" else -1
                pg.draw_bezier((bx + 2 * d, yb - 12), (bx - 2 * d, yb - 7), (bx - 2 * d, yb + 1), (bx + 2 * d, yb + 5), color=(0, 0, 0), width=1.1)
            elif c in "[]":
                d = 1 if c == "[" else -1
                pg.draw_polyline([(bx + 3 * d, yb - 12), (bx, yb - 12), (bx, yb + 5), (bx + 3 * d, yb + 5)], color=(0, 0, 0), width=1.1)
            else:
                d = 1 if c == "<" else -1
                pg.draw_polyline([(bx + 4 * d, yb - 12), (bx, yb - 4), (bx + 4 * d, yb + 5)], color=(0, 0, 0), width=1.1)
        pg.insert_text((90, 140), "【(  ) 3つ ＋ [  ] 1つ】", fontsize=8, fontname="zen")
    下 = y + 34 * len(行)   # 設問1の最後の罫線
    if "空いたマス" in 形:   # 書いた行の下に、空いたマスの行（1行16マス・すき間 6pt）と印刷「64字」が残り、そのすぐ下の右に得点欄（一橋大 2-問3・D-230）
        for yy in (下 + 6, 下 + 40):
            pg.draw_line((80, yy), (480, yy), color=(0, 0, 0), width=0.8)
        for k in range(17):
            pg.draw_line((80 + 25 * k, 下 + 6), (80 + 25 * k, 下 + 40), color=(0, 0, 0), width=0.8)
        pg.insert_text((455, 下 + 47), "64字", fontsize=5, fontname="zen")
    if "はみ出し" in 形:   # 英語の g・y の下の線が罫線より下へ 10pt ほど出る（答案01 の 9）
        for x in (200, 330):
            pg.draw_bezier((x, 下 - 8), (x + 2, 下 + 4), (x - 1, 下 + 10), (x - 7, 下 + 9), color=(0, 0, 0), width=1.6)
    if "メモ" in 形:   # 欄の下の右に、生徒のメモ（字）と矢印が 45pt ほど続く（答案05 の 4）
        pg.draw_line((450, 下 - 4), (446, 下 + 30), color=(0, 0, 0), width=1.4)
        pg.draw_polyline([(441, 下 + 24), (446, 下 + 31), (452, 下 + 24)], color=(0, 0, 0), width=1.4)
        pg.insert_text((432, 下 + 44), "めも", fontsize=14, fontname="zen")
    if "空いた罫線とごみ" in 形 or "空いた罫線の下に字" in 形:   # 欄の下に空いた罫線2本（傾いて薄く、横に長い黒に入らない）と消しゴムのごみ（予行演習の自由英作文・A-10a）
        for j in (1, 2):
            pg.draw_line((80, 下 + 34 * j), (480, 下 + 34 * j + 4), color=(0.3, 0.3, 0.3), width=0.7)
        for cx, cy in ((200, 下 + 18), (330, 下 + 26), (260, 下 + 52)):
            pg.draw_circle((cx, cy), 0.7, color=(0, 0, 0), fill=(0, 0, 0))
        if "空いた罫線の下に字" in 形:   # 2本目の空いた罫線の下に生徒の字（越えない）
            pg.insert_text((200, 下 + 100), "めもめも", fontsize=14, fontname="zen")
    if "書き足し" in 形:   # 欄の外への書き足し（D-128）: 最後の行の終わりから矢印が欄の下を斜めに横切り、右下の余白の字へ（生徒の注記）
        pg.draw_line((430, 下 - 12), (470, 下 + 44), color=(0, 0, 0), width=1.2)
        pg.insert_text((440, 下 + 62), "かきたし", fontsize=14, fontname="zen")
    if "点数の右に字の尾" in 形:   # 1-1 の記号と点数のいつもの箱（下・終わりにそろえる・右の端 255.2）の右 1.8pt に、上の行の字の尾が垂れる（ベイシック英作文の予行演習の 6-3・D-176）
        pg.draw_line((257.0, 下 - 33), (256.0, 下 - 22), color=(0, 0, 0), width=1.4)
    if "行の間の書き込み" in 形:   # 3行目の字の上（2行目の罫線のすぐ下）に、生徒が小さく書き足した語（挿入の矢印の先・注記）。1-1 の記号と点数のいつもの箱の所（想定の表・D-176）
        pg.insert_text((214, 236), "そうにゅうご", fontsize=7, fontname="zen")
        pg.draw_polyline([(250, 238), (254, 243), (258, 238)], color=(0, 0, 0), width=0.8)
    if "尾と傾いた罫線" in 形:   # 最後の行の字の尾が罫線の下へ垂れ、その下に傾いて太く写った空いた罫線が2本（浜医・精読Ⅰ の形・行の罫線も同じだけ傾く・D-212）
        for x in range(330, 470, 12):
            pg.draw_line((x, 下 - 4), (x, 下 + 9), color=(0, 0, 0), width=1.2)
        for j in (1, 2):
            pg.draw_line((80, 下 + 36 * j), (480, 下 + 36 * j + 8), color=(0, 0, 0), width=1.2)
    if "尾と罫線と書き込み" in 形:   # 尾・空いた罫線・その下に生徒の書き込み（語数など・注記）
        for x in range(330, 470, 12):
            pg.draw_line((x, 下 - 4), (x, 下 + 9), color=(0, 0, 0), width=1.2)
        pg.draw_line((80, 下 + 36), (480, 下 + 41), color=(0, 0, 0), width=1.2)
        pg.insert_text((400, 下 + 58), "（32 words）", fontsize=12, fontname="zen")
    if "下まで字" in 形:   # 欄の下から最終の欄の上まで、字の行で埋まる
        for yy in range(int(下) + 28, 下の欄 - 4, 14):
            pg.insert_text((90, yy), "あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほ", fontsize=12, fontname="zen")
    得1 = (440, 下 + 52, 488, 下 + 82) if "空いたマス" in 形 else (420, 下 + 10, 480, 下 + 40) if "得点欄がすぐ下" in 形 else (420, 292, 480, 322) if "得点欄が下" in 形 else (505, 240, 545, 270)   # D-201: 得点欄が欄の右下のすぐ下（東大英語のマス目の形）
    pg.draw_rect(fitz.Rect(*得1), color=(0, 0, 0), width=0.8)    # 得点欄
    pg.insert_text((520, 267), "／10点", fontsize=6, fontname="zen")
    行2 = ["二つ目の答えをここに書きます。", "作り話の二問目の文です。"]
    番号2 = (36, 286, 50, 300) if "番号を左へ" in 形 else (56, 286, 70, 300)   # 左へ: 設問2の判定印が設問1の空きにかからない
    if 二問:   # 設問1の欄のすぐ下に設問2（設問1の欄の下は狭く、説明はページ下の空きに回る）
        pg.draw_rect(fitz.Rect(*番号2), color=(0, 0, 0), width=0.8)
        pg.insert_text((番号2[0] + 3, 297), "2", fontsize=10, fontname="zen")
        if "白紙" in 形:   # 白紙の欄: 罫線2本だけ（答案02 の 15）
            for j in (1, 2):
                pg.draw_line((80, 300 + 34 * j), (480, 300 + 34 * j), color=(0, 0, 0), width=1.0)
        else:   # 空いた罫線: 罫線を1本多く刷り、生徒は上の2行だけに書く（答案01 の 19 ページの問15・A-4b）
            for j in range(len(行2) + (2 if "空いた罫線" in 形 else 1)):
                pg.draw_line((80, 300 + 34 * j), (480, 300 + 34 * j), color=(0, 0, 0), width=1.0)
            for j, t in enumerate(行2):
                pg.insert_text((90, 300 + 34 * j + 26), t, fontsize=18, fontname="zen")
        pg.draw_rect(fitz.Rect(505, 340, 545, 370), color=(0, 0, 0), width=0.8)
        pg.insert_text((520, 367), "／10点", fontsize=6, fontname="zen")
    u = 下の欄
    最終 = ((40, u, 240, u + 90), (242, u, 300, u + 45), (242, u + 47, 300, u + 90), (302, u, 555, u + 90))
    for b in 最終:
        pg.draw_rect(fitz.Rect(*b), color=(0, 0, 0), width=0.8)
    pg.insert_text((306, u + 10), "●講評", fontsize=7, fontname="zen")
    if "読めない字" in 形:   # 本物の答案は画像（字の層がない）。用紙に書いた印の字が返却PDF の字として拾われないよう、画像にしてから使う
        画 = pg.get_pixmap(dpi=200)
        doc = fitz.open()
        doc.new_page(width=595, height=842).insert_image(fitz.Rect(0, 0, 595, 842), pixmap=画)
    if "余分なページ" in 形:   # 答案の後ろに、欄も枠もない白紙のページ（生徒が白紙を1枚多く送った・想定の表・D-176）
        doc.new_page(width=595, height=842)
    if "小計の所にごみ" in 形:   # 判定印の横に紙の小さなごみ（1画素ほどの点・D-237）
        pg.draw_rect(fitz.Rect(150, 153, 150.7, 153.7), color=None, fill=(0, 0, 0))   # 黒い画素 3 ほど
    if "総得点の下に薄い字" in 形 or "総得点欄が薄い字で一杯" in 形:   # C5 案1: 総得点を刷る所に薄い鉛筆（灰 0.7・k128 では見えない）
        一杯 = "総得点欄が薄い字で一杯" in 形
        if 一杯:   # 斜めに引く（ほぼ縦の線や網の目は 線を除く が欄の線と見て数えない）。欄の左の端（244）より外は切る
            for k in range(19):
                xa, ya, xb, yb = 234 + 3 * k, 下の欄 + 4, 244 + 3 * k, 下の欄 + 42
                if xa < 244:
                    ya, xa = ya + (244 - xa) * (yb - ya) / (xb - xa), 244
                pg.draw_line((xa, ya), (min(xb, 297), yb if xb <= 297 else ya + (297 - xa) * (yb - ya) / (xb - xa)), color=(0.7, 0.7, 0.7), width=1.0)
        else:
            for k in range(10):
                pg.draw_line((252 + 3 * k, 下の欄 + 16), (254 + 3 * k, 下の欄 + 30), color=(0.7, 0.7, 0.7), width=1.0)
    if "記号の下に薄い字" in 形:   # C5 案2（D-318）: 1-2 の記号と点数の箱（罫線の下）に薄い鉛筆と、濃い点 1 つ（筆跡 > 0 で白い縁がもともと付かない箱）
        for k in range(12):
            pg.draw_line((170 + 5 * k, 266), (172 + 5 * k, 273), color=(0.7, 0.7, 0.7), width=1.0)
        pg.draw_rect(fitz.Rect(232, 264, 232.8, 264.8), color=None, fill=(0, 0, 0))
    if "得点欄に字" in 形:   # 生徒が得点欄の中に字を書いた（D-225 先回り）
        for k in range(3):
            pg.draw_line((得1[0] + 3, 得1[1] + 6 + 8 * k), (得1[2] - 3, 得1[1] + 9 + 8 * k), color=(0, 0, 0), width=1.5)
    doc.save(pdf)
    W, H = 595, 842
    f = lambda *b: [round(b[0] / W, 4), round(b[1] / H, 4), round(b[2] / W, 4), round(b[3] / H, 4)]
    読 = {"答案ID": "答案01", "課題ID": "英語_作り話_01", "道具": "作り話",
         "原本": {"ファイル": "受領/答案01.pdf", "SHA256": hashlib.sha256(pdf.read_bytes()).hexdigest(), "ページ数": 2 if "余分なページ" in 形 else 1},
         "欄": [{"欄ID": "1", "設問ID": "1", "ページ": 1, "枠": f(78, 158 if "番号の右に字" in 形 else 150, 482, 270), "向き": "横", "種類": "文", "行": 行}],   # D-309
         "用紙の欄": [{"種類": "得点欄", "ページ": 1, "枠": f(*得1), "設問ID": "1"},
                    {"種類": "小問番号", "ページ": 1, "枠": f(56, 146, 70, 160), "設問ID": "1"},
                    {"種類": "一言欄", "ページ": 1, "枠": f(*最終[0])}, {"種類": "総得点欄", "ページ": 1, "枠": f(*最終[1])},
                    {"種類": "添削者欄", "ページ": 1, "枠": f(*最終[2])}, {"種類": "講評欄", "ページ": 1, "枠": f(*((最終[3][0] - 10,) + 最終[3][1:]) if "講評欄が広い" in 形 else 最終[3])}],
         "あなたからの一言": "", "記名": {"氏名": "見本 花子", "講座": "作り話の講座（第1回）"}}
    if "書き足し" in 形:
        読["注記"] = [{"注記ID": "注1", "ページ": 1, "枠": f(420, 下 - 18, 500, 下 + 68), "欄ID": "1", "種類": "直し", "文": "かきたし［矢印: 欄の外の「かきたし」を3行目の後ろへ］"}]
    if "行の間の書き込み" in 形:
        読["注記"] = [{"注記ID": "注1", "ページ": 1, "枠": f(212, 228.5, 260, 244), "欄ID": "1", "種類": "書き込み", "文": "そうにゅうご［矢印］"}]
    if "左右の欄" in 形:   # 設問1の欄を左右2つに分ける（同じ行に同じ設問の欄が横に並ぶ・「補うべき語」「直前の1語」の形・D-101）
        読["欄"][0].update(枠=f(78, 150, 271, 270), 行=[t[:10] for t in 行])
        読["欄"].append({"欄ID": "1-右", "設問ID": "1", "ページ": 1, "枠": f(271, 150, 482, 270), "向き": "横", "種類": "文", "行": [t[10:] for t in 行]})
    if "下が短い" in 形:   # 上の欄は2行（広い）、いちばん下の欄は左の短い下線だけ（D-106）
        読["欄"][0].update(枠=f(78, 150, 482, 236), 行=行[:2])
        読["欄"].append({"欄ID": "1-下", "設問ID": "1", "ページ": 1, "枠": f(78, 236, 202, 270), "向き": "横", "種類": "文", "行": [行[2]]})
        if "欄が1つで短い" in 形:   # 設問1の欄は左の短い下線1つだけ（上の2行は欄でない印刷の扱い）。右まである欄はほかの設問（二問）だけ（D-109・㉛）
            del 読["欄"][0]
    if "分かれた欄" in 形:
        読["欄"] = [{"欄ID": f"1-{n}", "設問ID": "1", "ページ": 1, "枠": f(x0 - 2, yy - 30, x1 + 2, yy + 4), "向き": "横", "種類": "文", "行": [t]}
                   for n, (x0, x1, yy), t in zip(("(a)", "(b)", "(c)"), 分かれた欄の線, 分かれた欄の字)]
    if "尾と罫線と書き込み" in 形:
        読["注記"] = [{"注記ID": "注1", "ページ": 1, "枠": f(396, 下 + 44, 476, 下 + 62), "欄ID": "1", "種類": "書き込み", "文": "（32 words）"}]
    if "マス目" in 形:
        読["欄"][0].update(マス目=True, 印刷=[{"枠": f(453, 下 + 1, 478, 下 + 7.5), "文": "48字"}])
        if "空いたマス" in 形:
            読["欄"][0].update(枠=f(78, 150, 482, 下 + 44), 印刷=[{"枠": f(453, 下 + 41, 478, 下 + 48.5), "文": "64字"}])
    if "カッコ" in 形:   # カッコの欄は和訳の欄の上（欄の並びも先）。説明は和訳の欄の下に置く（A-11）
        読["欄"].insert(0, {"欄ID": "1-カッコ", "設問ID": "1", "ページ": 1, "枠": f(74, 88, 482, 131), "向き": "横", "種類": "文",
                           "行": list(カッコの英文 if "カッコ白紙" in 形 else カッコの読み), "カッコ": True})
    if "和訳白紙" in 形:
        読["欄"][-1].update(種類="空欄", 行=[])
    if 二問:
        読["欄"].append({"欄ID": "2", "設問ID": "2", "ページ": 1, "枠": f(78, 290, 482, 406 if "空いた罫線" in 形 else 372), "向き": "横"} |
                       ({"種類": "空欄", "行": []} if "白紙" in 形 else {"種類": "文", "行": 行2}))
        読["用紙の欄"] += [{"種類": "得点欄", "ページ": 1, "枠": f(505, 340, 545, 370), "設問ID": "2"},
                         {"種類": "小問番号", "ページ": 1, "枠": f(*番号2), "設問ID": "2"}]
    if "得点欄なし" in 形:
        読["用紙の欄"] = [u for u in 読["用紙の欄"] if u["種類"] != "得点欄"]
    for 名 in ("読み取り.json", "読み取り_下書き.json"):   # 行の位置は下書きから作る道具なので、作り話では同じ物を置く
        (答案 / 名).write_text(json.dumps(読, ensure_ascii=False, indent=1), encoding="utf-8")
    import contextlib, io
    with contextlib.redirect_stdout(io.StringIO()):
        材料.行の位置を作る(答案)
    基 = {"課題ID": "英語_作り話_01", "教科": "英語", "講座": "作り話", "回": 1, "満点": 10, "出典": [{"ファイル": "作り話", "SHA256": "0" * 64}], "道具": "作り話",
         "設問": [{"設問ID": "1", "満点": 10, "方式": "減点", "模範解答": "作り話の模範解答", "問題": {"ページ": 1, "文字列": "This is a made-up question."},
                  "配点の根拠": {"ページ": 1, "文字列": "（10点）"},
                  "項目": [{"項目ID": "1-a", "内容": "作り話の項目a", "点": 2, "根拠": {"ページ": 1, "文字列": "a"}},
                         {"項目ID": "1-b", "内容": "作り話の項目b", "点": 2, "根拠": {"ページ": 1, "文字列": "b"}}]}]}
    場 = lambda r, a, b, t, 欄="1": {"欄ID": 欄, "始め": [r, a], "終わり": [r, b], "文字列": t}
    k0, k1 = カッコの読み[0].index("(that"), カッコの読み[1].index("))") + 2   # 行をまたぐ対象（that 節の開きから二重の閉じまで）
    カッコの誤り = {"欄ID": "1-カッコ", "始め": [0, k0], "終わり": [1, k1], "文字列": カッコの読み[0][k0:] + "\n" + カッコの読み[1][:k1]}
    駅の所 = 場(2, 4, 6, "駅で") if "下の行の下線" in 形 else 場(2, 6, 8, "駅で")
    誤りの所 = 場(1, 4, 11, "[読めません]") if "読めない字" in 形 else 場(0, 4, 9, "答えはここ") if "1行目" in 形 else 場(1, 4, 9, "本を読んだ")
    if 二問:
        基["満点"] = 20
        基["設問"].append({"設問ID": "2", "満点": 10, "方式": "減点", "模範解答": "作り話の模範解答2", "問題": {"ページ": 1, "文字列": "This is the second made-up question."},
                         "配点の根拠": {"ページ": 1, "文字列": "（10点）"},
                         "項目": [{"項目ID": "2-a", "内容": "作り話の項目2a", "点": 2, "根拠": {"ページ": 1, "文字列": "c"}}]})
    if "カッコ" in 形:   # 区分（D-039）: 文構造 4点（カッコごとの点）と和訳 6点
        s1 = 基["設問"][0]
        s1["問題"] = {"ページ": 1, "文字列": " ".join(カッコの英文)}   # 受け渡しの検査がカッコの欄の英文と照らす
        s1["区分"] = [{"区分ID": "構造", "名": "文構造", "満点": 4, "英文": " ".join(カッコの英文), "根拠": {"ページ": 1, "文字列": "●文構造：４点"}},
                     {"区分ID": "訳", "名": "和訳", "満点": 6, "英文": " ".join(カッコの英文), "根拠": {"ページ": 1, "文字列": "●和訳：６点"}}]
        for k in s1["項目"]:
            k["区分"] = "訳"
        s1["項目"] += [{"項目ID": "1-c", "内容": "(After 〜 meeting) のマルカッコ", "点": 2, "区分": "構造", "根拠": {"ページ": 1, "文字列": "①（２点）"}},
                     {"項目ID": "1-d", "内容": "[that 〜 のシカクカッコ", "点": 2, "区分": "構造", "根拠": {"ページ": 1, "文字列": "②（２点）"}}]
    if "分かれた欄" in 形:
        基["設問"][0]["項目"].append({"項目ID": "1-c", "内容": "作り話の項目c", "点": 2, "根拠": {"ページ": 1, "文字列": "c"}})
    (課題 / "基準.json").write_text(json.dumps(基, ensure_ascii=False, indent=1), encoding="utf-8")
    採 = {"答案ID": "答案01", "課題ID": "英語_作り話_01", "道具": "作り話", "入力": {"読み取り": "0" * 64, "基準": "0" * 64},
         "判定": [{"項目ID": "1-a", "結果": "減点", "引用": [誤りの所], "理由": "作り話。"},
                {"項目ID": "1-b", "結果": "減点なし", "引用": [駅の所], "理由": "作り話。"}]}
    if 二問 and "白紙" in 形:
        採["判定"].append({"項目ID": "2-a", "結果": "得ていない", "引用": [], "理由": "白紙の欄なので、全部の項目を得ていないとする（D-031）", "引用なし": "空欄"})
    elif 二問:
        採["判定"].append({"項目ID": "2-a", "結果": "減点", "引用": [場(1, 0, 3, "作り話", "2")], "理由": "作り話。"})
    if "カッコ" in 形:
        採["判定"] += [{"項目ID": "1-c", "結果": "当てはまらない", "引用": [], "理由": "作り話。"},
                     {"項目ID": "1-d", "結果": "減点", "引用": [カッコの誤り], "理由": "作り話。"}]
    if "和訳白紙" in 形:   # 区分の白紙（A-11）: 和訳の区分の項目を全部 得ていない・引用なし: 空欄
        for 判 in 採["判定"]:
            if 判["項目ID"] in ("1-a", "1-b"):
                判.update(結果="得ていない", 引用=[], 引用なし="空欄", 理由="和訳の欄が白紙なので、和訳の区分の項目を全部得ていないとする（A-11）")
    if "カッコ白紙" in 形:   # 設問の白紙（本人 2026-11-19・不具合メモ 19）: 文構造の項目も全部 得ていない・引用なし: 空欄
        for 判 in 採["判定"]:
            判.update(結果="得ていない", 引用=[], 引用なし="空欄", 理由="カッコも和訳も書いていないので、全部の項目を得ていないとする（D-031）")
    if "下が短い" in 形:   # 「駅で」はいちばん下の短い欄（D-106）
        for d in 採["判定"]:
            d["引用"] = [場(0, 0, 2, "駅で", "1-下") if q.get("文字列") == "駅で" or ("欄が1つで短い" in 形 and q.get("欄ID") == "1") else q for q in d["引用"]]
    分 = {"a": 場(0, 4, 6, "答え", "1-(a)"), "b": 場(0, 2, 7, "本を読んだ", "1-(b)"), "c": 場(0, 0, 2, "駅で", "1-(c)")}
    if "分かれた欄" in 形:
        採["判定"] = [{"項目ID": "1-a", "結果": "減点", "引用": [分["a"]], "理由": "作り話。"},
                    {"項目ID": "1-b", "結果": "減点なし", "引用": [分["c"]], "理由": "作り話。"},
                    {"項目ID": "1-c", "結果": "減点", "引用": [分["b"]], "理由": "作り話。"}]
    if "字数" in 形:   # 字数の減点（D-113・D-114）: 上限を答案の字数より1字少なく、追加の減点（字数: true）の引用は欄全体
        n = sum(len("".join(x.split())) for x in 読["欄"][0]["行"])
        基["設問"][0]["字数"] = {"上限": n - 1, "1字ごと": 1, "根拠": {"ページ": 1, "文字列": f"{n - 1}字以内（1字ごとに1点）"}}
        (課題 / "基準.json").write_text(json.dumps(基, ensure_ascii=False, indent=1), encoding="utf-8")
        採["追加の減点"] = [{"追加ID": "1-追1", "設問ID": "1", "字数": True, "内容": "字数", "点": 1, "引用": [{"欄ID": "1"}], "理由": "作り話。"}]
    (答案 / "採点.json").write_text(json.dumps(採, ensure_ascii=False, indent=1), encoding="utf-8")
    (答案 / "得点.json").write_text(json.dumps(得点道具.得点を作る(基, 採, "0" * 64, "0" * 64), ensure_ascii=False, indent=1), encoding="utf-8")
    if "区分の満点で止めた" in 形:   # C5 案3（D-316）: 区分の満点で減点を止めた設問の形（刷る −2 ＞ 失点 1）
        得 = json.loads((答案 / "得点.json").read_text(encoding="utf-8"))
        得["設問"][0].update(区分=[{"区分ID": "A", "満点": 1}], 小計=9, 表示="9/10")
        得["合計"] = 9
        (答案 / "得点.json").write_text(json.dumps(得, ensure_ascii=False, indent=1), encoding="utf-8")
    赤 = {"答案ID": "答案01", "道具": "作り話", "入力": {"読み取り": "0" * 64, "採点": "0" * 64},
         "指摘": [{"指摘ID": "1-2", "設問ID": "1", "項目ID": "1-b", "結果": "減点なし", "対象": 駅の所, "類型": "減点なし", "型": "和訳",
                  "答案の上": "作り話の減点なしの説明です。", "理由": "作り話の理由です。"},
                 {"指摘ID": "1-1", "設問ID": "1", "項目ID": "1-a", "結果": "減点", "対象": 誤りの所, "類型": "途中から誤り", "型": "和訳",
                  "答案の上": "作り話の誤りです。「作り話の直した訳」と直しましょう。", "誤り": "作り話の誤りです。",
                  "正しい考え": {"大前提": "作り話の大前提", "当てはめ": "（今回）“made-up” は作り話です。", "結論": "したがって、作り話として訳します。"},
                  "理由": "あなたの答案は作り話です。", "直し方": "「作り話の直した訳」。作り話を確かめましょう。"}],
         "短評": [{"設問ID": "1", "型": "和訳", "題": "作り話の題", "本文": "作り話の一言は正しく訳せています。", "満点": None}],
         "講評": {"一言への応答": "一言の欄にも書いてみてください。", "よくできた点": "作り話の良かった所です。", "誤りやすい点": "作り話のつまずきです。",
                 "改善方法": "作り話の改善の一手です。", "次回へ": "お疲れ様でした！"}}
    if 二問 and "白紙" in 形:   # 白紙の指摘は欄全体（見本2 の形）
        赤["指摘"].append({"指摘ID": "2-1", "設問ID": "2", "項目ID": "2-a", "結果": "得ていない", "対象": {"欄ID": "2"}, "類型": "白紙", "型": "和訳",
                         "正しい考え": {"大前提": "作り話の大前提", "当てはめ": "（今回）作り話を訳します。", "結論": "したがって、作り話として訳します。"},
                         "答案の上": "まず作り話の前半を1文で書いてみましょう。", "手のつけ方": "作り話の手のつけ方です。", "要る知識": "作り話の知識です。"})
        赤["短評"].append({"設問ID": "2", "型": "和訳", "題": "作り話の題2", "本文": None, "満点": None})
    elif 二問:
        指2 = json.loads(json.dumps(赤["指摘"][1], ensure_ascii=False))
        指2.update(指摘ID="2-1", 設問ID="2", 項目ID="2-a", 対象=場(1, 0, 3, "作り話", "2"), 答案の上="作り話の二問目の誤りです。", 誤り="作り話の二問目の誤りです。")
        赤["指摘"].append(指2)
        赤["短評"].append({"設問ID": "2", "型": "和訳", "題": "作り話の題2", "本文": "作り話の二問目は前半を正しく訳せています。", "満点": None})
    if "カッコ" in 形:
        赤["指摘"].append({"指摘ID": "1-3", "設問ID": "1", "項目ID": "1-d", "結果": "減点", "対象": カッコの誤り, "類型": "途中から誤り", "型": "文構造",
                         "答案の上": "that 節は名詞のカタマリなので、[that 〜] とシカクカッコにしましょう。", "誤り": "that 節をマルカッコにしています。",
                         "正しい考え": {"大前提": "作り話の大前提", "当てはめ": "（今回）“that they would walk” は decided の目的語です。", "結論": "したがって、名詞のカタマリとしてシカクカッコにします。"},
                         "理由": "あなたの答案は副詞のカタマリとしています。", "直し方": "“decided [that they would walk (to the station) together …]” とします。"})
    if "和訳白紙" in 形:   # 和訳の区分の白紙の指摘は和訳の欄の欄全体（見本2 の白紙の形）
        赤["指摘"] = [x for x in 赤["指摘"] if x["項目ID"] not in ("1-a", "1-b")]
        赤["指摘"].append({"指摘ID": "1-1", "設問ID": "1", "項目ID": "1-a", "結果": "得ていない", "対象": {"欄ID": "1"}, "類型": "白紙", "型": "和訳",
                         "正しい考え": {"大前提": "作り話の大前提", "当てはめ": "（今回）作り話を訳します。", "結論": "したがって、作り話として訳します。"},
                         "答案の上": "まずカッコを付けた所から1つずつ訳してみましょう。", "手のつけ方": "作り話の手のつけ方です。", "要る知識": "作り話の知識です。"})
    if "カッコ白紙" in 形:   # 設問の白紙: 指摘は和訳の欄の欄全体の白紙の1つだけ（設問の項目をまとめて受け持つ）
        赤["指摘"] = [x for x in 赤["指摘"] if x["類型"] == "白紙"]
    if "下が短い" in 形:
        for x in 赤["指摘"]:
            if x["対象"].get("文字列") == "駅で" or ("欄が1つで短い" in 形 and x["対象"].get("欄ID") == "1"):
                x["対象"] = 場(0, 0, 2, "駅で", "1-下")
    if "分かれた欄" in 形:   # (a)・(b) に誤り、(c) に減点なし。全文は長く（段1 が入らない）
        赤["指摘"][0]["対象"] = 分["c"]
        赤["指摘"][1].update(対象=分["a"], 答案の上="作り話の誤りです。" + "とても長い説明が続きます。" * 6)
        指3 = json.loads(json.dumps(赤["指摘"][1], ensure_ascii=False))
        指3.update(指摘ID="1-3", 項目ID="1-c", 対象=分["b"], 誤り="作り話の三つ目の誤りです。", 答案の上="作り話の三つ目の誤りです。" + "長い説明です。" * 8)
        赤["指摘"].append(指3)
    if "字数" in 形:   # 字数の指摘は欄全体（下線なし・答案の最後の字の後ろに記号と点数だけ・D-114）
        赤["指摘"].append({"指摘ID": "1-3", "設問ID": "1", "項目ID": "1-追1", "結果": "裁量", "対象": {"欄ID": "1"}, "類型": "途中から誤り", "型": "和訳",
                         "答案の上": "字数が多すぎます。", "誤り": "字数が多すぎます。",
                         "正しい考え": {"大前提": "作り話の大前提", "当てはめ": "（今回）作り話の字数です。", "結論": "したがって、1点引かれます。"},
                         "理由": "作り話の理由です。", "直し方": "作り話の直し方です。"})
    if 赤入れを変える:
        赤入れを変える(赤)
    (答案 / "赤入れ.json").write_text(json.dumps(赤, ensure_ascii=False, indent=1), encoding="utf-8")
    return 答案


def 試す() -> int:
    import tempfile
    位置道具 = _読み込む("位置", "書き込み位置を求める.py")
    ok = True
    def 回す(名, 変える, 狙い, 下の欄=700, 二問=False, 形=(), 境界を見る=True):
        nonlocal ok
        with tempfile.TemporaryDirectory() as t:
            答案 = 作り話の案件(Path(t), 変える, 下の欄, 二問, 形)
            位置 = 位置道具.求める(答案)
            (答案 / "位置.json").write_text(json.dumps(位置, ensure_ascii=False), encoding="utf-8")
            境界 = all(k["境界"]["合格"] for x in 位置["指摘"] for k in x["区間"])
            try:
                記録 = 組む(答案, "見本")
                出 = 確かめる(答案, 記録)
                止 = [x for x in 出 if x[0] == "止める"]
                結果 = "止める: " + 止[0][1] if 止 else "通る"
            except 止める as e:
                記録, 結果 = None, f"止める: {e}"
            当 = 狙い(結果, 記録, 答案) and (境界 or not 境界を見る)
            ok &= 当
            print(f"  {'○' if 当 else '×'} {名}（位置の境界 {'合格' if 境界 else '不合格'}・{結果[:60]}）")
    def 旗を切って(旗, *a, **k):
        globals()[旗] = False
        try:
            回す(*a, **k)
        finally:
            globals()[旗] = True
    # C5 案2（D-318）: 置いた記号と点数の箱に薄い鉛筆（濃い点もある箱）→ 印。直しを外すと印が出ない
    薄い字の印 = lambda r, 記録, _: r == "通る" and any(x.startswith("1-2: 記号と点数の下に薄い字") for x in 記録["印"])
    回す("記号と点数の箱に薄い鉛筆（濃い点もある）: 白い縁を付けず印（C5 案2・D-318）", None, 薄い字の印, 形=("記号の下に薄い字",))
    旗を切って("薄い鉛筆で白い縁を外す", "（直しを外すと）記号と点数の下の薄い鉛筆に印が出ない（C5 案2）", None,
             lambda r, 記録, _: r == "通る" and not any("薄い字" in x for x in 記録["印"]), 形=("記号の下に薄い字",))
    # C5 案3（D-316）: 区分の満点で止めた設問（と見る）→ 続きのページの小計の横に字・続き.json に鍵・印。直しを外すとどれも出ない
    def 区分の字(r, 記録, 答案):
        続 = json.loads((答案 / "続き.json").read_text(encoding="utf-8"))
        文 = "".join(pg.get_text() for pg in fitz.open(答案 / "返却.pdf")).replace("\n", "")
        return r == "通る" and 続.get("区分の満点まで") == ["1"] and "（区分の満点まで）" in 文
    回す("区分の満点で止めた設問: 続きのページの小計の横に「（区分の満点まで）」・続き.json に鍵（C5 案3・D-316）", None, 区分の字, 形=("区分の満点で止めた",))
    回す("（区分がなければ）字も鍵も出ない（C5 案3）", None,
         lambda r, 記録, 答案: r == "通る" and "区分の満点まで" not in (答案 / "続き.json").read_text(encoding="utf-8"))
    # C5 案4（D-317・D-319 の追い）: ほめ言葉の 隣 の候補が全部上下に字で、番号の横にも置き場がない → 今までどおり 隣 の最初の候補に置く
    元の上下, 元の避け = globals()["上下に字"], globals()["上下を避けて置く"]
    globals()["上下に字"] = lambda *a, **k: True
    globals()["上下を避けて置く"] = lambda 番号, w, h, *a, **k: None if w != h else 元の避け(番号, w, h, *a, **k)   # 判定印（正方形）はそのまま
    try:
        回す("ほめ言葉の候補が全部上下に字で番号の横にも置き場がない: 隣 の最初の候補に置く（C5 案4）", None,
             lambda r, 記録, _: r == "通る" and (記録.get("ほめ言葉") or {}).get("1") == "おしい！")
    finally:
        globals()["上下に字"], globals()["上下を避けて置く"] = 元の上下, 元の避け
    def 通る(結果, 記録, 答案):
        if not 結果 == "通る":
            return False
        文 = "".join(pg.get_text() for pg in fitz.open(答案 / "返却.pdf")).replace("\n", "")
        順 = 0 <= 文.find("（ア）−2　") < 文.find("（イ）減点なし　")   # 説明は読む順（赤入れ.json の並びは逆にしてある）
        続き = 文[文.find("あなたの答案"):]
        順 &= "本を読んだ（ア）" in 続き and "駅で（イ）" in 続き   # 続きの答案の記号は指摘の語句の直後
        return 順 and "見本" in 文 and str(記録["合計ページ数"]) in 文 and "8" in 文 and 記録["ほめ言葉"].get("1") == "おしい！"
    print("答案のページを組む --試す（作り話の用紙）:")
    回す("作り話が通る（説明は読む順・姓・小計・ほめ言葉）", None, 通る)
    # D-404: まとめた形。中身がそろい止めがない・こわれたら今の形で組んで印・今の形では形の鍵を足さない
    def 形で組む(形, こわす=None, 用紙の形=()):
        元 = globals()["_読み込む"]
        def 読(名, f):
            m = 元(名, f)
            if こわす and f == "まとめた形.py":
                こわす(m)
            return m
        with tempfile.TemporaryDirectory() as t:
            答案 = 作り話の案件(Path(t), None, 700, False, 用紙の形)
            (答案 / "位置.json").write_text(json.dumps(位置道具.求める(答案), ensure_ascii=False), encoding="utf-8")
            globals()["_読み込む"] = 読
            try:
                記録, 出 = 形を選んで組む(答案, "見本", 形)
            finally:
                globals()["_読み込む"] = 元
            文 = re.sub(r"\s", "", "".join(pg.get_text() for pg in fitz.open(答案 / "返却.pdf")))
            続 = json.loads((答案 / "続き.json").read_text(encoding="utf-8"))
            return 記録, [x[1] for x in 出 if x[0] == "止める"], 文, 続
    def 投げる(m):
        def 組む(*a, **k):
            raise m.組めない("試しにこわした")
        m.組む = 組む
    今記, 今止, _, 今続 = 形で組む("今の形")
    ま記, ま止, ま文, ま続 = 形で組む("まとめた形")
    白記, 白止, *_ = 形で組む("まとめた形", 用紙の形=("区分の満点で止めた",))
    壊記, 壊止, *_ = 形で組む("まとめた形", 投げる)
    消記, 消止, *_ = 形で組む("まとめた形", lambda m: setattr(m, "描く", lambda *a, **k: None))   # 説明が刷られなければ気づいて今の形へ戻る
    for 名, 当 in (("今の形: まとめた形の鍵を足さない・続きのページがある", not 今止 and "形" not in 今記 and bool(今続["ページ"])),
                  (f"まとめた形: 止めなし・中身がそろう・ページが増えない（{今記['合計ページ数']} → {ま記['合計ページ数']}）",
                   not ま止 and ま記.get("形") == "まとめた形" and ま記["まとめ"]["残った中身"]["全部ある"] and ま記["合計ページ数"] <= 今記["合計ページ数"] and "見本" in ま文 and "99ページ" not in ま文),
                  ("まとめた形: 区分の満点で止めた設問も通る", not 白止 and 白記.get("形") == "まとめた形"),
                  ("まとめた形で組めなければ今の形で組んで印", not 壊止 and "形" not in 壊記 and any("今の形で組んだ" in x and "試しにこわした" in x for x in 壊記["印"])),
                  ("まとめた形で説明が消えたら今の形で組んで印", not 消止 and "形" not in 消記 and any("今の形で組んだ" in x for x in 消記["印"])),
                  ("設定.json の返却の形は 今の形 か まとめた形", 返却の形() in globals()["形たち"])):
        ok &= bool(当)
        print(f"  {'○' if 当 else '×'} {名}（D-404）")
    def カッコが通る(結果, 記録, 答案):   # 長文読解のカッコの欄（A-11）: 下線と記号は印刷の英文の上、説明は和訳の欄（設問のいちばん下の欄）の下
        if 結果 != "通る":
            return False
        位 = json.loads((答案 / "位置.json").read_text(encoding="utf-8"))
        区 = next(x for x in 位["指摘"] if x["指摘ID"] == "1-3")["区間"]
        説 = next(x for x in 記録["説明"] if x["設問ID"] == "1")
        続 = "".join(pg.get_text() for pg in fitz.open(答案 / "続き.pdf")).replace("\n", "")
        return (len(区) == 2 and all(k["境界"]["合格"] for k in 区) and all(0.10 < k["下の罫線"][0] < 0.16 for k in 区)
                and 説["空き"][1] >= 262 and not 説["共有の空き"] and 説["描いた行"] == 説["数えた行"]
                and "walk (to the station))（ア）" in 続)
    回す("カッコの欄（長文読解）: 下線は印刷の英文・説明は和訳の欄の下・続きの英文は行の境目に空白", None, カッコが通る, 形=("カッコ",))
    def 番号を上げた(結果, 記録, 答案):   # 角の内側に印刷のページ表示（長文読解2・今週の不具合メモ 20）: 番号は表示の上・枠の右の線にそろえる
        if not 通る(結果, 記録, 答案):
            return False
        pg = fitz.open(答案 / "返却.pdf")[0]
        番 = [b for b in pg.search_for(f"1/{記録['合計ページ数']}ページ") if b.y0 > 700]
        表 = pg.search_for("第1回（1/1）ページ")
        return (bool(記録.get("通しの番号を動かした", {}).get("1", {}).get("上げた")) and len(番) == 1 and len(表) == 1
                and 番[0].y0 <= 表[0].y0 - 8 and abs(番[0].x1 - 557) < 4)   # 字の箱は行の高さなので、表示より1行上かで見る
    回す("枠の右下の角の内側に印刷のページ表示（長文読解2）: 通しの番号は表示の上へ上げる", None, 番号を上げた, 形=("右下に印刷",))
    def 測り直した(結果, 記録, 答案):   # 角の近くで測り直した右の線（559）にそろえ、表示の上に置く
        if not 通る(結果, 記録, 答案):
            return False
        動 = 記録.get("通しの番号を動かした", {}).get("1", {})
        番 = [b for b in fitz.open(答案 / "返却.pdf")[0].search_for(f"1/{記録['合計ページ数']}ページ") if b.y0 > 700]
        return abs(動.get("右", 0) - 559.5) < 1.5 and len(番) == 1 and 番[0].x1 < 558
    回す("角の近くで右の線が左にずれる（スキャンの傾き・精読の答案07）: 角の近くで測り直した線にそろえる", None, 測り直した, 形=("傾いた枠",))
    def 縁の外(結果, 記録, 答案):   # 番号は枠の右の線（見つからなければ 1cm の余白）にそろい、余白に出ない
        if not 通る(結果, 記録, 答案):
            return False
        番 = [b for b in fitz.open(答案 / "返却.pdf")[0].search_for(f"1/{記録['合計ページ数']}ページ") if b.y0 > 700]
        return len(番) == 1 and abs(番[0].x1 - 557) < 2   # 枠の右の線 560 の 3pt 内側
    回す("スキャンの縁の線は用紙の枠と見ず、通しの番号は 1cm の余白に出ない（D-206）", None, 縁の外, 形=("縁の線",))
    globals()["縁の線を枠と見ない"] = False
    try:
        回す("（直しを外すと）番号が 1cm の余白に出て、最後の検査が止める（D-206）", None, lambda r, *_: "1cm の余白に出る" in r, 形=("縁の線",))
    finally:
        globals()["縁の線を枠と見ない"] = True
    旗を切って("番号をほかへ置く", "（D-225 の直しを外すと）角も表示の上も塞がる: 止める", None, lambda r, *_: "通しのページ番号の置き場" in r, 形=("右下も塞ぐ",))
    def 幅で上げた(結果, 記録, 答案):   # 短い番号なら角に入るが、2桁/2桁の番号は角の手前の表示にかかる（京大英語特講・D-120）: 表示の上へ上げる
        if not 通る(結果, 記録, 答案):
            return False
        番 = [b for b in fitz.open(答案 / "返却.pdf")[0].search_for(f"1/{記録['合計ページ数']}ページ") if b.y0 > 700]
        表 = fitz.open(答案 / "返却.pdf")[0].search_for("第1回（1/1）ページ")
        return bool(記録.get("通しの番号を動かした", {}).get("1", {}).get("上げた")) and len(番) == 1 and len(表) == 1 and 番[0].y0 <= 表[0].y0 - 6
    回す("角の少し手前で終わる表示（京大英語特講）: 2桁/2桁の番号がかかるなら表示の上へ上げる（D-120）", None, 幅で上げた, 形=("角の近くに印刷",))
    def 和訳白紙が通る(結果, 記録, 答案):   # カッコは書いたが和訳の欄が白紙（区分の白紙・A-11）: 和訳の区分0点・文構造は 4−2
        if 結果 != "通る":
            return False
        得 = json.loads((答案 / "得点.json").read_text(encoding="utf-8"))["設問"][0]
        区 = {k["区分ID"]: k["小計"] for k in 得["区分"]}
        文 = "".join(pg.get_text() for pg in fitz.open(答案 / "返却.pdf")).replace("\n", "")
        受 = _読み込む("受け渡し", "受け渡しを確かめる.py").確かめる(答案)   # 採点・赤入れの決まり（区分の白紙の引用なし・白紙の指摘・指摘の抜け・カッコの英文）
        止 = sorted({x[1] for x in 受.項目 if x[0] == "止める" and x[1] not in ("入力のSHA", "得点の書き換え") and not x[1].startswith("文:")})   # 作り話の入力の SHA（得点.json の入力も）と文の中身は見ない
        if 止:
            print("      受け渡しの止め:", 止)
        return (not 止 and 得["小計"] == 2 and 区 == {"構造": 2, "訳": 0} and "（白紙）" in 文 and "＋0/6" in 文 and "＋0/10" not in 文
                and 記録["説明"][0]["空き"][1] >= 262)
    回す("カッコは書いたが和訳の欄が白紙（区分の白紙）: 和訳の区分0点・文構造は採点・白紙の欄に記号と点数", None, 和訳白紙が通る, 形=("カッコ", "和訳白紙"))
    def 設問の白紙が通る(結果, 記録, 答案):   # カッコも和訳も書いていない（カッコの欄は印刷の英文だけ）: 設問の白紙（本人 2026-11-19・不具合メモ 19）
        if 結果 != "通る":
            return False
        得 = json.loads((答案 / "得点.json").read_text(encoding="utf-8"))["設問"][0]
        文 = "".join(pg.get_text() for pg in fitz.open(答案 / "返却.pdf")).replace("\n", "")
        受 = _読み込む("受け渡し", "受け渡しを確かめる.py")
        止 = sorted({x[1] for x in 受.確かめる(答案).項目 if x[0] == "止める" and x[1] not in ("入力のSHA", "得点の書き換え") and not x[1].startswith("文:")})
        if 止:
            print("      受け渡しの止め:", 止)
        読 = json.loads((答案 / "読み取り.json").read_text(encoding="utf-8"))
        return (not 止 and 得["小計"] == 0 and "＋0/10" in 文 and "＋0/6" not in 文 and "＋0/4" not in 文
                and not 記録.get("ほめ言葉", {}).get("1") and "Nice try!" not in 文 and 記録["判定印"][0]["種類"] == "×"
                and "1" in 受.空欄の設問(読))
    回す("カッコも和訳も書いていない（カッコの欄は印刷の英文だけ）: 設問の白紙・点数は設問の満点の分母・ほめ言葉なし", None, 設問の白紙が通る,
         形=("カッコ", "和訳白紙", "カッコ白紙"))
    def 波の線(赤):   # フォントにない字（「～」U+FF5E）は空白で刷られるので止める（A-11 の作り話で見つけた）
        赤["指摘"][-1]["答案の上"] = 赤["指摘"][-1]["答案の上"].replace("〜", "～")
    回す("説明にフォントにない字（～）があると止める", 波の線, lambda r, *_: "Zen Maru Gothic にない" in r, 形=("カッコ",))
    def 発音記号(赤):   # D-132: 発音記号は Zen Maru Gothic にない字だけ別の字体（Inter）で刷る
        赤["指摘"][-1]["答案の上"] += "/ʌ/"
    def 発音記号が刷られる(r, 記録, 答案):
        doc = fitz.open(答案 / "返却.pdf")
        return r == "通る" and "/ʌ/" in "".join(pg.get_text() for pg in doc) and any("Inter" in f[3] for pg in doc for f in pg.get_fonts())
    回す("説明の発音記号（ʌ）は別の字体で刷る（通る・D-132）", 発音記号, 発音記号が刷られる, 形=("カッコ",))
    部品.別の字体で刷る = False
    try:
        回す("（直しを外すと）説明の発音記号で止まる", 発音記号, lambda r, *_: "Zen Maru Gothic にない" in r, 形=("カッコ",))
    finally:
        部品.別の字体で刷る = True
    def 足した字体の字(赤):   # D-182: Zen にも Inter にもない字（㉑・𠮷）は 3 つ目の字体 Noto Sans JP で刷る（答案のページの説明と続きのページの理由）
        赤["指摘"][-1]["答案の上"] += "㉑\U00020bb7"
        赤["指摘"][0]["理由"] = 赤["指摘"][0].get("理由", "") + "ⓐと\U00020bb7。"
    def 足した字体で刷られる(r, 記録, 答案):
        doc = fitz.open(答案 / "返却.pdf")
        文 = "".join(pg.get_text() for pg in doc).replace("\n", "")
        当 = (r == "通る" and "㉑\U00020bb7" in 文 and "ⓐと\U00020bb7。" in 文 and "₻" not in 文
             and any("NotoSansJP" in f[3].replace(" ", "") and "+" in f[3] for pg in doc for f in pg.get_fonts())
             and (答案 / "返却.pdf").stat().st_size < 4 * 1024 * 1024)
        if not 当:
            print("      ", r, "㉑𠮷" , "㉑\U00020bb7" in 文, "ⓐと𠮷", "ⓐと\U00020bb7。" in 文, [f[3] for f in doc[0].get_fonts()], (答案 / "返却.pdf").stat().st_size)
        return 当
    回す("説明と続きの ㉑・ⓐ・𠮷 は Noto Sans JP で刷り、返却PDF の写しの字も同じ・字を絞る（通る・D-182）", 足した字体の字, 足した字体で刷られる, 形=("カッコ",))
    部品.足した字体で刷る = False
    try:
        回す("（直しを外すと）説明の ㉑・𠮷 で止まる（D-182）", 足した字体の字, lambda r, *_: "Zen Maru Gothic にない" in r, 形=("カッコ",))
    finally:
        部品.足した字体で刷る = True
    def 重ねる(赤):
        赤["指摘"][0]["対象"] = {"欄ID": "1", "始め": [1, 6], "終わり": [1, 11], "文字列": "読んだこと"}
    回す("違う指摘の下線が同じ字に重なる", 重ねる, lambda r, *_: "下線の重なり" in r)
    for 割合, 狙い in ((0.2, "通る"), (0.8, "止める")):   # 隣り合う指摘の下線の見積もりの端が少し重なる（D-097）
        with tempfile.TemporaryDirectory() as t:
            答案 = 作り話の案件(Path(t))
            位置 = 位置道具.求める(答案)
            a, b = (next(x for x in 位置["指摘"] if x["指摘ID"] == i) for i in ("1-1", "1-2"))
            kb = b["区間"][0]
            w = kb["x1"] - kb["x0"]
            a.update(ページ=b["ページ"], 区間=[dict(kb, x0=kb["x0"] - w, x1=kb["x0"] + w * 割合)])
            a.pop("欄全体", None)
            a.pop("下げた", None)
            (答案 / "位置.json").write_text(json.dumps(位置, ensure_ascii=False), encoding="utf-8")
            try:
                記録 = 組む(答案, "見本")
                出た = "通る" if any("間で切った" in m for m in 記録["印"]) else "印がない"
                線 = {x["指摘ID"]: x for x in 記録["指摘"]}
            except 止める as e:
                出た = "止める" if "下線の重なり" in str(e) else str(e)[:40]
            当 = 出た == 狙い
            ok &= 当
            print(f"  {'○' if 当 else '×'} 隣の指摘の下線の端が短いほうの {割合:.0%} 重なる: 狙い {狙い}・出た {出た}")
    def 同じ所(赤):   # 1語に2つの指摘は同じ対象（本人 2026-11-21・D-097）
        赤["指摘"][0]["対象"] = dict(赤["指摘"][1]["対象"])
    def 並べて刷る(r, 記録, 答案):
        if r != "通る":
            return False
        副 = [x for x in 記録["指摘"] if x["置き方"].startswith("同じ所")]
        文 = fitz.open(答案 / "返却.pdf")[0].get_text().replace("\n", "")   # 答案のページ（原本の1ページ目）
        主 = next(x for x in 記録["指摘"] if not x["置き方"].startswith("同じ所"))
        return len(副) == 1 and 副[0]["箱"] == 主["箱"] and re.search(r"（[ア-ン]）(?:[−＋]\d+|減点なし)（[ア-ン]）", 文) is not None
    回す("同じ対象の2つの指摘: 下線1本・記号と点数を1つの箱に並べる", 同じ所, 並べて刷る)
    # 読み取りの講評欄の枠を左へ 10pt 広く取りすぎた（講評の字が添削者欄との間の線にかかる）→ 最後の検査が止める（⑬・D-114。直しを外すと通る）
    回す("講評欄の枠が広すぎて講評の字が欄の線にかかる（D-114）", None, lambda r, *_: "講評の字が縦の線にかかる" in r, 形=("講評欄が広い",))
    def 長い講評(赤):
        赤["講評"]["改善方法"] = "作り話の改善の一手です。" * 30
    回す("講評が講評欄に入らない", 長い講評, lambda r, *_: "講評が欄に入らない" in r)
    def 長い説明(赤):
        赤["指摘"][1]["答案の上"] = "作り話の誤りです。" + "とても長い説明が続きます。" * 12
    回す("欄の下が狭く、答案の上の全文が入らない（段が下がる）", 長い説明, lambda r, 記録, _: r == "通る" and 記録["段"]["1"] >= 2, 下の欄=330)
    def 一言が続きに(r, 記録, 答案):   # 部分点の設問の一言が答案のページに入らないと、続きのページに載せる（今週の不具合メモ 29。直す前は消え、検査で止まる）
        if r != "通る" or 記録["段"]["1"] < 2:
            return False
        続 = "".join(pg.get_text() for pg in fitz.open(答案 / "続き.pdf")).replace("\n", "")
        return "作り話の一言は正しく訳せています。" in 続 and "よくできた所" in 続
    回す("部分点の設問で一言が答案のページに入らない: 続きのページの頭に「よくできた所」として載せる", 長い説明, 一言が続きに, 下の欄=330)
    def 減点なしで折り返す(赤):   # 「（ア）−2　」なら1行・「（ア）減点なし　」なら2行になる長さ（行の数え違い・2026-11-16 項目6）
        for k in range(10, 200):
            t = "あ" * k
            if len(折り返す("（ア）−2　" + t, 396)) == 1 and len(折り返す("（ア）減点なし　" + t, 396)) == 2:
                赤["指摘"][0]["答案の上"] = t
                return
        raise AssertionError("長さが見つからない")
    回す("減点なしの説明の行を、描くときと同じ点数の書き方で数える", 減点なしで折り返す,
         lambda r, 記録, _: r == "通る" and all(x["数えた行"] == x["描いた行"] for x in 記録["説明"]))
    # 判定印は筆跡から 3pt 空ける（はなまるが答案の最初の字に触れて見えた・2026-11-16 項目6）
    番号 = fitz.Rect(56, 146, 70, 160)
    筆跡 = lambda r: 100 if r.x1 > 96 and r.x0 < 300 and r.y1 > 140 and r.y0 < 165 else 0
    r = 部品.番号の横に置く(番号, 22, 22, 筆跡, [])
    当 = r is not None and (r.x1 <= 93 or r.y0 >= 165 or r.y1 <= 140)
    ok &= 当
    print(f"  {'○' if 当 else '×'} 判定印を筆跡から 3pt 空けて置く（{r}）")
    # 番号の右の字の行に語の間（22pt）があっても、そこへ飛び越して置かない（今週の不具合メモ 23・28。直す前は語の間に置いた）
    行の字 = lambda r: 100 if r.y1 > 120 and r.y0 < 170 and ((r.x1 > 75 and r.x0 < 100) or (r.x1 > 122 and r.x0 < 300)) else 0
    r = 部品.番号の横に置く(番号, 13, 13, 行の字, [])
    当 = r is not None and (r.x1 <= 75 or r.y0 >= 170 or r.y1 <= 120)
    ok &= 当
    print(f"  {'○' if 当 else '×'} 判定印を番号の右の字の行（語の間）に置かない（{r}）")
    # ほめ言葉の印の置き場が番号の横にないときは、止めずに付けないで警告の一覧に出す（D-080・精読の答案09 の 5-(1) の形）
    元の箱 = 部品.ほめ言葉の箱
    部品.ほめ言葉の箱 = lambda 語, f: (520.0, 14.0)   # どこにも入らない幅
    try:
        回す("ほめ言葉の印の置き場がない: 止めずに付けず、印を出す", None,
             lambda r, 記録, _: r == "通る" and any("付けなかった" in x for x in 記録["印"]) and not 記録.get("ほめ言葉", {}).get("1"))
    finally:
        部品.ほめ言葉の箱 = 元の箱
    # 判定印の置き場がないときも、止めずに判定印（とほめ言葉の印）を付けないで印を出す（A-9・D-093。直す前は「判定印の置き場がない」で止まった）
    元の置き方 = 部品.番号の横に置く
    部品.番号の横に置く = lambda *a, **k: None
    try:
        回す("判定印の置き場がない: 止めずに付けず、印を出す", None,
             lambda r, 記録, _: r == "通る" and not 記録["判定印"] and any("判定印の置き場" in x for x in 記録["印"]) and not 記録.get("ほめ言葉"))
    finally:
        部品.番号の横に置く = 元の置き方
    # C5 案2（D-318）: 置いた箱の中の薄い鉛筆（灰色）は数え、濃い字のにじみは数えない。多ければ印・旗を切ると 0
    global 薄い鉛筆で白い縁を外す
    紙2 = fitz.open()
    pg2 = 紙2.new_page(width=595, height=842)
    pg2.draw_rect(fitz.Rect(100, 100, 130, 115), color=None, fill=(0.7, 0.7, 0.7))   # 薄い鉛筆（灰色 178）
    pg2.insert_text((200, 112), "A", fontsize=14)                                       # 濃い字（まわりのにじみは数えない）
    絵2 = ページの絵(pg2, [])
    記2 = {"印": []}
    薄 = 薄い字を見る(絵2, fitz.Rect(98, 98, 132, 117), "1-1", "記号と点数", 記2)
    濃 = 薄い字を見る(絵2, fitz.Rect(196, 98, 214, 117), "1-2", "記号と点数", 記2)
    薄い鉛筆で白い縁を外す = False
    外す = 薄い字を見る(絵2, fitz.Rect(98, 98, 132, 117), "1-1", "記号と点数", {"印": []})
    薄い鉛筆で白い縁を外す = True
    当 = 薄 > INK_MAX and 濃 <= 2 and 外す == 0 and len(記2["印"]) == 1 and "1-1" in 記2["印"][0]
    ok &= 当
    print(f"  {'○' if 当 else '×'} 置いた箱の薄い鉛筆を数えて印（{薄}）・濃い字は数えない（{濃}）・直しを外すと 0（C5 案2）")
    # C5 案4（D-317）: 判定印の候補の箱のすぐ上（3pt の帯）に字があれば後回し。直しを外すと最初の候補（字のすぐ下）に置く
    global 上下に字を後回し
    紙4 = fitz.open()
    pg4 = 紙4.new_page(width=595, height=842)
    pg4.insert_text((60, 158), "1", fontsize=14)
    pg4.draw_rect(fitz.Rect(75, 145.6, 84, 146.3), color=(0, 0, 0), fill=(0, 0, 0))   # 番号の右の最初の候補（73〜86・147〜160）のすぐ上の字
    絵4 = ページの絵(pg4, [])
    番4 = fitz.Rect(58, 146, 70, 160)
    後 = 上下を避けて置く(番4, 13, 13, 絵4, [], 右端=595 - 余白)
    上下に字を後回し = False
    前 = 上下を避けて置く(番4, 13, 13, 絵4, [], 右端=595 - 余白)
    上下に字を後回し = True
    当 = 前 is not None and 後 is not None and round(前.x0) == 73 and 上下に字(絵4, 前) and not 上下に字(絵4, 後)
    ok &= 当
    print(f"  {'○' if 当 else '×'} 判定印の候補のすぐ上に字があれば後回し（{後}）・直しを外すと字のすぐ下（{前}）（C5 案4）")
    ok &= まとめた形の見た目を試す()
    # 検査の物差し（置き場を選ぶ物差しとは別）: 字の行の中の印は左右の両方に字、番号のすぐ横の印は番号の側を数えない
    試しの紙 = fitz.open()
    pg = 試しの紙.new_page(width=595, height=842)
    pg.insert_text((60, 158), "1", fontsize=14)
    pg.insert_text((80, 158), "Birds", fontsize=14)
    pg.insert_text((140, 158), "sing in the morning", fontsize=14)
    絵 = ページの絵(pg, [])
    語の間 = 絵.左右の字(fitz.Rect(122, 145, 135, 158), fitz.Rect(58, 146, 70, 160))
    番号の横 = 絵.左右の字(fitz.Rect(70.5, 145, 79, 158), fitz.Rect(58, 146, 70, 160))
    当 = min(語の間) > 4 and max(語の間) > 20 and not (min(番号の横) > 4 and max(番号の横) > 20)
    ok &= 当
    print(f"  {'○' if 当 else '×'} 検査: 語の間の印は左右に字（{語の間}）・番号のすぐ横は数えない（{番号の横}）")
    # D-201: 余白の小さな点（スキャンの汚れ・京大英語 第3回）は字と数えない。直しを外すと左右の両方に字と数える
    global 小さな点を除く
    pg.draw_rect(fitz.Rect(90, 300, 90.8, 300.8), color=None, fill=(0, 0, 0), width=0)
    pg.insert_text((128, 306), "words", fontsize=14)
    絵2 = ページの絵(pg, [])
    点 = 絵2.左右の字(fitz.Rect(100, 293, 126, 306), fitz.Rect(20, 293, 30, 306))
    小さな点を除く = False
    try:
        点を外す = 絵2.左右の字(fitz.Rect(100, 293, 126, 306), fitz.Rect(20, 293, 30, 306))
    finally:
        小さな点を除く = True
    当 = min(点) <= 4 and min(点を外す) > 4 and max(点を外す) > 20
    ok &= 当
    print(f"  {'○' if 当 else '×'} 検査: 余白の小さな点は字と数えない（{点}）・直しを外すと左右に字（{点を外す}）（D-201）")
    # D-201: 説明の空きが欄の右下のすぐ下の得点欄に当たると、得点欄の左まで幅を狭めて下へ伸ばす（東大英語 第3回 問1 は段3 になった）
    global 得点欄で狭める
    回す("得点欄が欄の右下のすぐ下: 説明の空きを得点欄の左まで狭めて下へ伸ばす（D-201）", None,
         lambda r, 記録, _: bool(r == "通る" and 記録.get("得点欄で狭めた空き", {}).get("1")), 形=("得点欄が下",), 境界を見る=False)
    得点欄で狭める = False
    try:
        旗を切って("説明なしで組む", "（直しを外すと）得点欄で空きが止まり、説明の置き場がなくて止まる", None,
             lambda r, 記録, _: "説明の置き場がない" in r, 形=("得点欄が下",), 境界を見る=False)
    finally:
        得点欄で狭める = True
    def 設問の順(r, 記録, _):
        if r != "通る":
            return False
        説 = {x["設問ID"]: x for x in 記録["説明"]}
        return 説["1"]["共有の空き"] and 説["2"]["共有の空き"] and 説["1"]["始めのy"] < 説["2"]["始めのy"] and \
            not any("並べ直すと入らない" in x for x in 記録["印"])
    回す("ページ下の空きに積んだ説明は設問の順（下の欄の設問が先に使っても）", None, 設問の順, 二問=True)
    回す("マス目の欄（1マス1字・最後の行の下に印刷の字数）が通る（今週の不具合メモ 2・D-076）", None, 通る, 形=("マス目",))
    global マス目の下も見る, 得点欄の左から始める, 得点欄なしに小計, 小計のごみ
    ごみ箱 = {}
    def ごみ見る(名):
        def 見る(r, 記録, _):
            ごみ箱[名] = [x.get("箱") for x in 記録.get("小計", [])] if r == "通る" else r
            return r == "通る" and (名 != "切" or ごみ箱["切"] != ごみ箱["入"] == ごみ箱["なし"])
        return 見る
    回す("（ごみのない用紙の小計の所）", None, ごみ見る("なし"), 形=("得点欄なし",), 境界を見る=False)
    回す("判定印の横に紙のごみがあっても、小計はごみのない用紙と同じ所（D-237）", None, ごみ見る("入"), 形=("得点欄なし", "小計の所にごみ"), 境界を見る=False)
    前ごみ, 小計のごみ = 小計のごみ, 0
    try:
        回す("（直しを外すと）ごみで小計の所が変わる", None, ごみ見る("切"), 形=("得点欄なし", "小計の所にごみ"), 境界を見る=False)
    finally:
        小計のごみ = 前ごみ
    print("  小計の箱", ごみ箱)
    回す("得点欄のない用紙（総得点欄だけ）に、設問の小計「N/満点点」を刷る（D-236）", None,
         lambda r, 記録, _: r == "通る" and [x["字"].endswith("/10点") for x in 記録["小計"]] == [True], 形=("得点欄なし",), 境界を見る=False)
    得点欄なしに小計 = False
    try:
        回す("（直しを外すと）小計を刷らない", None, lambda r, 記録, _: r == "通る" and not 記録["小計"], 形=("得点欄なし",), 境界を見る=False)
    finally:
        得点欄なしに小計 = True
    def 頭の高さ(左から):
        return lambda r, 記録, _: r == "通る" and bool(記録.get("得点欄の左から始めた", {}).get("1")) == 左から
    回す("マス目の右下に得点欄がある用紙は、説明を得点欄の左の空きから始める（D-233）", None, 頭の高さ(True), 形=("マス目", "得点欄がすぐ下"), 境界を見る=False)
    得点欄の左から始める = False
    try:
        回す("（直しを外すと）得点欄の下から始める", None, 頭の高さ(False), 形=("マス目", "得点欄がすぐ下"), 境界を見る=False)
    finally:
        得点欄の左から始める = True
    回す("マス目の書いた行の下に空いたマスの行・印刷・得点欄が続いても、欄の枠の下に説明を置く（D-230）", None,
         lambda r, 記録, _: r == "通る" and bool(記録.get("マス目の下の空き", {}).get("1")) and not any("説明の空きがなく" in x for x in 記録["印"]), 形=("マス目", "空いたマス"), 境界を見る=False)
    マス目の下も見る = False
    try:
        回す("（直しを外すと）空いたマスの行の下を使わない", None, lambda r, 記録, _: r != "通る" or not 記録.get("マス目の下の空き"), 形=("マス目", "空いたマス"), 境界を見る=False)
    finally:
        マス目の下も見る = True
    def マス目の外(置き方):   # すき間のないマス目の行の途中の指摘（D-109・⑱）: 記号と点数をマス目の外に置き、印を出す
        def 見る(r, 記録, _):
            if r != "通る":
                return False
            x = next(x for x in 記録["指摘"] if x["指摘ID"] == "1-1")
            return x["置き方"] == 置き方 and any("マス目の外" in m for m in 記録["印"])
        return 見る
    回す("すき間のないマス目の2行目の途中の指摘は、記号と点数をマス目の右の外に置く（D-109）", None, マス目の外("右・マス目の外"), 形=("マス目", "詰めたマス目"))
    回す("すき間のないマス目の1行目の途中の指摘は、記号と点数をマス目の上の外に置く（D-109）", None, マス目の外("上・マス目の外"), 形=("マス目", "詰めたマス目", "1行目"))
    def 下の下線から離す(r, 記録, 答案):   # ㉒（D-115）: 上の行の指摘の記号と点数を、下の行のほかの指摘の下線のすぐ右（その下線の記号に見える所）に置かない
        if r != "通る":
            return False
        位 = {x["指摘ID"]: x for x in json.loads((答案 / "位置.json").read_text(encoding="utf-8"))["指摘"]}
        区 = [(i, x["ページ"], k) for i, x in 位.items() for k in x["区間"]]
        x = next(x for x in 記録["指摘"] if x["指摘ID"] == "1-1")
        return not 下の下線に近い(fitz.Rect(x["箱"]), 区, "1-1", 1, 位["1-1"]["区間"][-1]["下の罫線"], 595, 842)
    global 下の下線から
    元の間, 下の下線から = 下の下線から, 20.0   # 作り話のマス目は行が 34pt（本物の 50字は 20pt）なので、すき間も同じ割合で広げて見る
    try:
        回す("すき間のないマス目で下の行が短く別の指摘の下線がある: 上の行の記号をその下線のすぐ右に置かない（D-115）", None, 下の下線から離す,
             形=("マス目", "詰めたマス目", "下の行の下線"))
    finally:
        下の下線から = 元の間
    # 本物の形（名大英語の予行演習の答案03 の 1-6・2ページ）: 箱の下 6.4pt に下の行の「。」の下線（その終わりの上）→ 近い。12.6pt（了承済みの写しの最も近い物）→ 近くない
    区 = [("下", 2, {"x0": 262.7 / 595, "x1": 281.7 / 595, "下の罫線": [663.1 / 842, 0.0], "下線の差": 0.0})]
    当 = 下の下線に近い(fitz.Rect(276.4, 643.2, 321.7, 656.7), 区, "自分", 2, [0.76456, 0.0], 595, 842) and \
        not 下の下線に近い(fitz.Rect(276.4, 637.0, 321.7, 650.5), 区, "自分", 2, [0.76456, 0.0], 595, 842) and \
        not 下の下線に近い(fitz.Rect(330.0, 643.2, 375.3, 656.7), 区, "自分", 2, [0.76456, 0.0], 595, 842)
    ok &= 当
    print(f"  {'○' if 当 else '×'} 箱の下 6.4pt に別の行の下線（その上か終わりから箱の幅の内）なら近い・12.6pt や箱の幅より右なら近くない（D-115）")
    def 字数の後ろ(置き方の頭):   # 字数の指摘（D-114）: 下線もかぎ括弧もなく、記号と点数を答案の最後の字の後ろ（右・行いっぱいなら最後の字の右上）に置く
        def 見る(r, 記録, 答案):
            if r != "通る":
                return False
            x = next(x for x in 記録["指摘"] if x["指摘ID"] == "1-3")
            位 = next(v for v in json.loads((答案 / "位置.json").read_text(encoding="utf-8"))["指摘"] if v["指摘ID"] == "1-3")
            最後 = 位["字数の後ろ"][-1]
            行 = json.loads((答案 / "読み取り.json").read_text(encoding="utf-8"))["欄"][0]["行"][-1]
            近い = x["箱"][0] >= 最後["x1"] * 595 - 1 if 置き方の頭.endswith("右") else x["箱"][2] >= 最後["x0"] * 595   # 箱が最後の字より右（か右へかかる）
            return x["置き方"].startswith(置き方の頭) and not x.get("かぎ括弧") and not 位["区間"] and 最後["字"] == [len(行) - 1, len(行)] and 近い
        return 見る
    回す("字数の指摘は下線なしで、答案の最後の字の右に記号と点数（D-114）", None, 字数の後ろ("字数・下線なし・右"), 形=("マス目", "字数"))
    回す("字数の指摘で最後の行がマス目の右の端まで: 下線なしで最後の字の右上に（D-114）", None, 字数の後ろ("字数・下線なし・上"), 形=("マス目", "字数", "字数で行いっぱい"))
    # A-3 の答案で止まった形（D-069）。直す前の道具では、どれも本物と同じ言葉で止まることを確かめた
    def 説明が通る(r, 記録, _):
        return r == "通る" and all(x["数えた行"] == x["描いた行"] for x in 記録["説明"])
    def はみ出しの下(r, 記録, 答案):   # 説明は自分の欄の下（はみ出した線の下）に置き、線にかからない
        if not 説明が通る(r, 記録, 答案):
            return False
        説 = next(x for x in 記録["説明"] if x["設問ID"] == "1")
        return 説["空き"][1] > 262 + 8 and 記録["筆跡を越えた空き"].get("1") and not any("欄の下の筆跡" in x for x in 記録["印"])
    def 最後の行に記号なし(赤):   # 最後の行の下に記号を置かない（記号の箱があると、空きはその下から探すので、はみ出しが隠れる）
        赤["指摘"][0]["対象"] = {"欄ID": "1", "始め": [0, 0], "終わり": [0, 3], "文字列": "作り話"}
    回す("最後の行の字が罫線の下へはみ出す（答案01 の 9）", 最後の行に記号なし, はみ出しの下, 形=("はみ出し",))
    回す("欄の下の右に生徒のメモと矢印（答案05 の 4）", 最後の行に記号なし,
         lambda r, 記録, a: 説明が通る(r, 記録, a) and any("欄の下の筆跡" in x for x in 記録["印"]), 形=("メモ",))
    # D-128: 欄の外への書き足し（矢印が欄の下を横切る生徒の注記）は、注記の枠の下に説明を置く。直す前（注記を越える = False）は置き場がなく止まる
    global 注記を越える
    回す("欄の外への書き足し（矢印と字・生徒の注記）の下に説明（D-128）", 最後の行に記号なし,
         lambda r, 記録, a: r == "通る" and any("欄の外への書き足し" in x for x in 記録["印"]), 形=("書き足し",))
    注記を越える = False
    回す("（直しを外すと）欄の外への書き足しで説明の置き場がない", 最後の行に記号なし,
         lambda r, 記録, a: r.startswith("止める") or not any("欄の外への書き足し" in x for x in (記録 or {}).get("印", [])), 形=("書き足し",))
    注記を越える = True
    # A-10a（本人 2026-11-22「少し空きすぎ。正直入るじゃん」・D-100）: 欄の下の空いた罫線（傾いて薄い）とごみを越えて、ページの下の空きに入れる。
    # 直す前（越えて伸ばす = False）は最初のごみで空きが止まり段が下がる。字（筆跡）は越えない
    def 罫線を越えた(r, 記録, _):
        説 = next(x for x in 記録["説明"] if x["設問ID"] == "1") if 記録 else None
        return 説明が通る(r, 記録, _) and 説["段"] == 1 and len(記録["空いた罫線を越えた空き"].get("1", [])) >= 3
    回す("欄の下の空いた罫線（傾いて薄い）とごみを越えて、説明を段1で入れる（A-10a）", 長い説明, 罫線を越えた, 形=("空いた罫線とごみ",))
    def 字で止まる(r, 記録, _):
        説 = next(x for x in 記録["説明"] if x["設問ID"] == "1") if 記録 else None
        return r == "通る" and 説["空き"][3] < 262 + 100 - 8 and 記録["空いた罫線を越えた空き"].get("1")   # 字（基準線 362・14pt）の上で止まる
    回す("空いた罫線の下の生徒の字は越えない（A-10a）", 長い説明, 字で止まる, 形=("空いた罫線の下に字",))
    def 並んだ幅(r, 記録, _):   # 同じ行に同じ設問の欄が横に並ぶと、説明の空きは並んだ欄の幅を合わせた物（D-101。直す前は片方の欄の幅だけ）
        説 = next(x for x in 記録["説明"] if x["設問ID"] == "1") if 記録 else None
        return 説明が通る(r, 記録, _) and 説["空き"][2] - 説["空き"][0] > 380
    回す("同じ行に同じ設問の欄が横に並ぶと、説明は並んだ欄の幅で（D-101）", 長い説明, 並んだ幅, 形=("左右の欄",))
    # D-106: いちばん下の欄が左の短い下線で、下の空きが右へ空いていれば、説明は同じ設問の欄の右の端まで（直す前は短い欄の幅で細く折り返す）
    回す("いちばん下の欄が短く下の空きが右へ空いていれば、説明は設問の欄の右の端まで（D-106）", 長い説明,
         lambda r, 記録, _: 並んだ幅(r, 記録, _) and bool(記録["右へ広げた空き"].get("1")), 形=("下が短い",))
    # D-110（㉝）: 欄が分かれた設問で段1 が入らないとき、誤りの1文をそれぞれの欄の近くに。入らない欄の分は続きのページだけ（直す前は欄の近くに置かない）
    def 欄ごと(期待, 続く=True):
        def 狙い(r, 記録, 答案):
            if r != "通る":
                return False
            説 = next(x for x in 記録["説明"] if x["設問ID"] == "1")
            置けた = {x["欄"] for x in 説.get("欄ごと", [])}
            if 置けた != 期待:
                return False
            if not 期待:
                return True
            d = fitz.open(答案 / "返却.pdf")
            頁 = d[0].get_text().replace("\n", "")
            続 = "".join(pg.get_text() for pg in list(d)[1:]).replace("\n", "")
            文 = {"1-(a)": "作り話の誤りです。", "1-(b)": "作り話の三つ目の誤りです。"}
            return (all(文[u] in 頁 for u in 期待) and 頁.count("ページに続く") == 1 and "長い説明です。長い説明です。" in 続
                    and "とても長い説明が続きます。とても長い説明が続きます。" in 続 and 記録["段"]["1"] == 2
                    and "−2　作り話の" not in 頁)   # 欄の近くの1文には点数を刷らない
        return 狙い
    回す("欄が分かれた設問は、誤りの1文をそれぞれの欄の近くに（最後の欄の分と→続くは説明の箱・D-110）", None, 欄ごと({"1-(a)", "1-(b)"}), 下の欄=300, 形=("分かれた欄",))
    回す("欄が分かれた設問で入らない欄があっても、入る欄だけ欄の近くに（D-110）", None, 欄ごと({"1-(b)"}), 下の欄=300, 形=("分かれた欄", "上の欄の下に字"))
    回す("欄が分かれた設問でどの欄の近くにも入らなければ、今の置き方（D-110）", None,
         lambda r, 記録, a: 欄ごと(set())(r, 記録, a) and 記録["段"]["1"] >= 2, 下の欄=300, 形=("分かれた欄", "上の欄の下に字2"))
    def 最後の欄は正しい(赤):
        赤["指摘"] = [x for x in 赤["指摘"] if x["指摘ID"] != "1-2"]
    回す("欄が分かれた設問で最後の欄に指摘がなくても、→続くは1回（D-110）", 最後の欄は正しい, 欄ごと({"1-(a)", "1-(b)"}), 下の欄=300, 形=("分かれた欄",))
    def 最後でない欄に理由だけの減点なし(赤):   # 回し直し3 ③ 答案03 4-(1)（D-359）: 減点なしの指摘は理由だけ（誤り・答案の上がない）
        一, 三 = (next(x for x in 赤["指摘"] if x["指摘ID"] == k) for k in ("1-2", "1-3"))
        一["対象"], 三["対象"] = 三["対象"], 一["対象"]
        一.pop("答案の上", None)
        一.pop("誤り", None)
    回す("欄が分かれた設問の最後でない欄に理由だけの減点なしがあっても落ちず、その欄の近くには書かない（D-359）", 最後でない欄に理由だけの減点なし,
         lambda r, 記録, _: r == "通る" and {x["欄"] for x in next(x for x in 記録["説明"] if x["設問ID"] == "1").get("欄ごと", [])} == {"1-(a)"},
         下の欄=300, 形=("分かれた欄",))
    回す("欄が分かれた設問でも段1 が入れば今のまま（D-110）", None,
         lambda r, 記録, a: 欄ごと(set())(r, 記録, a) and 記録["段"]["1"] == 1, 形=("分かれた欄",))
    # 戻す道（欄の近くには入るが、最後の欄の分と→続くの置き場がない）: 直しの前と同じ結果（止めが増えない・ここでは前も止まる）
    旗を切って("説明なしで組む", "欄が分かれた設問で最後の欄の分の置き場がなければ、欄の近くの1文を戻して今の置き方（D-110）", None,
         lambda r, *_: "説明の置き場がない" in r, 下の欄=300, 形=("分かれた欄", "最後の欄の右に字"))
    回す("最後の欄の右の空きの右端に用紙の縦の線: 右の端を手前へ縮めて置く（D-225）", None,
         lambda r, 記録, _: bool(r == "通る" and any("右の空きに段" in x for x in 記録["印"])), 下の欄=300, 形=("分かれた欄", "最後の欄の右に線"))
    前説 = globals()["説明なしで組む"]
    globals()["説明なしで組む"] = False
    旗を切って("右の空きを狭める", "（直しを外すと）右の空きに線がかかり、説明の置き場がなくて止まる（D-225）", None,
            lambda r, *_: "説明の置き場がない" in r, 下の欄=300, 形=("分かれた欄", "最後の欄の右に線"))
    globals()["説明なしで組む"] = 前説
    def 一つの欄だけ(赤):
        赤["指摘"] = [x for x in 赤["指摘"] if x["指摘ID"] == "1-3"]
    回す("欄が分かれた設問でも指摘が1つの欄だけなら今のまま（D-110）", 一つの欄だけ, 欄ごと(set()), 下の欄=300, 形=("分かれた欄",))
    # D-109（㉛）: 欄が1つだけの細い設問は、ページのいちばん右まである欄（ほかの設問）の右の端まで広げる（直す前は広げない）
    回す("欄が1つだけの細い設問も、下の空きが右へ空いていれば、説明をページの欄の右の端まで（D-109）", None,
         lambda r, 記録, _: r == "通る" and 記録["右へ広げた空き"].get("1", [0, 0])[1] > 470, 二問=True, 形=("下が短い", "欄が1つで短い"))
    旗を切って("説明なしで組む", "（D-225 の直しを外すと）はみ出しの下も最終の欄の上まで字で埋まる（本当に置き場がない）", 最後の行に記号なし,
         lambda r, *_: "説明の置き場がない" in r, 形=("はみ出し", "下まで字"))
    def 白紙の印(r, 記録, 答案):   # 白紙の欄の中に記号と点数（表現の表 空欄×得ていない: かぎ括弧なし）。上の設問の説明は白紙の欄の枠に入らない
        if not 説明が通る(r, 記録, 答案):
            return False
        x = next(x for x in 記録["指摘"] if x["指摘ID"] == "2-1")
        文 ="".join(pg.get_text() for pg in fitz.open(答案 / "返却.pdf")).replace("\n", "")
        return x["かぎ括弧"] is None and 290 <= x["箱"][1] and x["箱"][3] <= 372 and "＋0/10" in 文 and \
            all(d["空き"][3] <= 290 or d["空き"][1] >= 372 for d in 記録["説明"])
    def 上の説明を短く(赤):   # 設問1の説明を2行にする（設問1の欄の下に入りそうな長さ。ほかの欄の枠で止める所は、
        # 設問2の判定印が先に空きを止めない "番号を左へ" の形で確かめる）
        赤["指摘"] = [x for x in 赤["指摘"] if x["指摘ID"] != "1-2"]
        赤["短評"][0]["本文"] = None
        赤["指摘"][0]["答案の上"] = "作り話の誤りです。"
    回す("白紙の欄の指摘（対象が欄全体・答案02 の 15）", 上の説明を短く, 白紙の印, 二問=True, 形=("白紙",))
    def 白紙に減点(赤):   # D-200: 白紙の欄の欄全体に「減点」の指摘（スタンダード私大英語演習～和文英訳編～ 第3回 4-(2)）。表現の表の止めの文で止める
        上の説明を短く(赤)
        next(x for x in 赤["指摘"] if x["指摘ID"] == "2-1")["結果"] = "減点"
    回す("白紙の欄に減点の指摘は、表現の表の止めの文で止まる（D-200）", 白紙に減点, lambda r, *_: "白紙は加点なしで扱い" in r, 二問=True, 形=("白紙",), 境界を見る=False)
    global 表の止めを見る
    表の止めを見る = False
    try:
        try:
            回す("（直しを外すと）止めの文が出ない", 白紙に減点, lambda r, *_: "白紙は加点なしで扱い" not in r, 二問=True, 形=("白紙",), 境界を見る=False)
        except KeyError as e:
            print(f"  ○ （直しを外すと）止めの文が出ない（KeyError {e} で落ちる）")
    finally:
        表の止めを見る = True
    # 設問1のはみ出し（罫線の 10pt 下まで）を越えた空きは、設問2の枠（28pt 下）の手前で終わる（2行の説明は入らずページ下へ）。
    # ほかの欄の枠で止めないと、設問2の枠の中の字の手前まで空きが続き、説明が設問2の枠に入る（壁を外すと落ちることを確かめた）
    def 設問2のほめ言葉なし(赤):   # 設問2の「おしい！」の印が設問1の欄の下にかからないように（一言がなければ付かない）
        赤["短評"][1]["本文"] = None
    回す("すぐ下に次の欄がある欄のはみ出しを越えても、次の欄の枠に入らない",
         lambda 赤: (最後の行に記号なし(赤), 上の説明を短く(赤), 設問2のほめ言葉なし(赤)),
         lambda r, 記録, a: 説明が通る(r, 記録, a) and 記録["筆跡を越えた空き"].get("1") is not None and
         all(d["空き"][3] <= 290 or d["空き"][1] >= 372 for d in 記録["説明"]),
         二問=True, 形=("はみ出し", "番号を左へ"))
    回す("白紙の欄の上の欄の空きは、白紙の欄の枠で止まる", 上の説明を短く,
         lambda r, 記録, a: 説明が通る(r, 記録, a) and all(d["空き"][3] <= 290 or d["空き"][1] >= 372 for d in 記録["説明"]),
         二問=True, 形=("白紙", "番号を左へ"))
    # A-4b（D-074）: 下の欄に空いた罫線があると、共有の空き（下の欄の書いた最後の行の下から）は下の欄の枠の中から始まる。
    # 上の設問の説明は下の欄の枠（406pt）の下から置き、下の欄の説明と行が重ならない
    def 枠の下から(r, 記録, a):
        if not 説明が通る(r, 記録, a) or any("並べ直すと入らない" in x for x in 記録["印"]):
            return False
        一, 二 = (next(x for x in 記録["説明"] if x["設問ID"] == s) for s in ("1", "2"))
        離れる = 一["終わりのy"] + 3 <= 二["始めのy"] - 説明の字 or 二["終わりのy"] + 3 <= 一["始めのy"] - 説明の字
        return 一["共有の空き"] and 一["始めのy"] - 説明の字 >= 406 and 離れる
    # 空いているのに段が下がった設問を置き直す（D-212）
    def 長い説明(赤):
        for x in 赤["指摘"]:
            if x["設問ID"] == "1":
                x["答案の上"] = (x.get("答案の上") or "作り話の誤りです。") + "直し方をここに長く書いた作り話の説明の文です。" * 3
                x["誤り"] = (x.get("誤り") or "作り話の誤りです。") + "種類も長く書いた作り話の説明の文です。" * 4
    def 置き直しを見る(段, 一部=False):
        def 見(r, 記録, a):
            if 記録 is None:
                return False
            x = 記録.get("余白へ置き直した", {}).get("1")
            return r == "通る" and bool(x) and 記録["段"]["1"] == 段 and ("一部" in x["後"]) == 一部
        return 見
    def 前のまま(r, 記録, a):
        return r == "通る" and not 記録.get("余白へ置き直した") and 記録["段"]["1"] == 3
    def 余白なしで(名, 形, 下の欄=700, **旗):
        元 = {k: globals()[k] for k in 旗}
        globals().update(旗)
        try:
            回す(名, 長い説明, 前のまま, 下の欄, 形=形, 境界を見る=False)
        finally:
            globals().update(元)
    for 名, 形 in (("字の尾＋傾いた空いた罫線", ("尾と傾いた罫線",)), ("字の尾＋空いた罫線＋自分の書き込み（注記）", ("尾と罫線と書き込み",))):
        回す(f"{名}の下の空きに説明を置き直す（段1・D-212）", 長い説明, 置き直しを見る(1), 形=形, 境界を見る=False)
        余白なしで(f"（直しを外すと）{名}: 段3 のまま（D-212）", 形, 余白を使い切る=False)
    回す("全部は入らない空き: 点の大きい指摘から入る分だけ書く（D-212）", 長い説明, 置き直しを見る(2, True), 下の欄=332, 境界を見る=False)
    余白なしで("（直しを外すと）入る分だけは書かない: 段3 のまま（D-212）", (), 下の欄=332, 一部も書く=False)
    回す("下の欄に空いた罫線: 並べ直しても上の設問の説明は下の欄の枠の下から（答案01 の 19 ページ）", None, 枠の下から,
         二問=True, 形=("空いた罫線",))
    def 下の欄の説明を長く(赤):   # 設問2が段1で自分の空きに入らず、2回目に設問1の後に置かれる（並べ直しが起きない道）
        指2 = next(x for x in 赤["指摘"] if x["指摘ID"] == "2-1")
        指2["答案の上"] = "作り話の二問目の誤りです。" + "とても長い説明が続きます。" * 80
    回す("下の欄に空いた罫線: 並べ直さない道でも上の設問の説明は下の欄の枠の下から", 下の欄の説明を長く,
         lambda r, 記録, a: 枠の下から(r, 記録, a) and 記録["段"].get("2", 1) >= 2, 二問=True, 形=("空いた罫線",))
    def 字のある欄全体(赤):   # 字のある欄の欄全体の減点（方針から誤りなど）。同じ欄にほかの下線がないよう、ほかの指摘も欄全体にする
        for x in 赤["指摘"]:
            if x["設問ID"] == "1":
                x["対象"] = {"欄ID": "1"}
    def 一つだけ欄全体(赤):   # 1-1 だけ欄全体・同じ欄にほかの下線（1-2）がある（D-213）
        赤["指摘"][1]["対象"] = {"欄ID": "1"}
    回す("同じ欄に下線の指摘があれば、欄全体を囲まず記号と点数だけ（D-213）", 一つだけ欄全体,
         lambda r, 記録, a: 説明が通る(r, 記録, a) and not next(x for x in 記録["指摘"] if x["指摘ID"] == "1-1").get("かぎ括弧") and any("囲まずに" in x for x in 記録["印"]))
    globals()["下線のある欄は囲まない"] = False
    try:
        回す("（直しを外すと）欄全体をかぎ括弧で囲む（D-213）", 一つだけ欄全体,
             lambda r, 記録, a: 説明が通る(r, 記録, a) and bool(next(x for x in 記録["指摘"] if x["指摘ID"] == "1-1").get("かぎ括弧")))
    finally:
        globals()["下線のある欄は囲まない"] = True
    回す("字のある欄の欄全体の減点は、かぎ括弧が筆跡にかからない", 字のある欄全体,
         lambda r, 記録, a: 説明が通る(r, 記録, a) and bool(next(x for x in 記録["指摘"] if x["指摘ID"] == "1-1").get("かぎ括弧")))
    # D-225 先回り: 済んだ答案の写しを人工の形でゆさぶって出た止めを、点と記号を失わない置き方にして印にする
    回す("角も表示の上も塞がる: 通しの番号を別の空きに刷るか、空きがなければ刷らずに印（D-225）", None,
         lambda r, 記録, _: bool(r == "通る" and any("通しのページ番号" in x for x in 記録["印"])), 形=("右下も塞ぐ",))
    def 説明なし(r, 記録, 答案):
        文 = "".join(x.get_text() for x in fitz.open(答案 / "返却.pdf")).replace("\n", "")
        return r == "通る" and any("説明の空きがなく" in x for x in 記録["印"]) and 記録["段"]["1"] == 3 and all(x["箱"] for x in 記録["指摘"]) and "（ア）" in 文
    回す("説明の空きが全くない: 記号と点数だけ刷り、説明は続きのページへ・印（D-225）", 最後の行に記号なし, 説明なし, 形=("はみ出し", "下まで字"))
    回す("得点欄に生徒の字: 小計を得点欄のすぐ外に「得点 8」と刷り、印（D-225）", None,
         lambda r, 記録, _: r == "通る" and any("得点欄のすぐ外" in x for x in 記録["印"]) and 記録["小計"][0]["字"].startswith("得点 "), 形=("得点欄に字",))
    旗を切って("小計を外へ置く", "（直しを外すと）得点欄に小計の置き場がなく止まる（D-225）", None, lambda r, *_: "小計の字の置き場がない" in r, 形=("得点欄に字",))
    総得点を動かした = lambda r, 記録, _: r == "通る" and any("総得点の下に字" in x and "ほかの所" in x for x in 記録["印"])
    回す("総得点を刷る所の下に薄い鉛筆: 総得点欄の中のほかの所に刷り、印（C5 案1・D-302）", None, 総得点を動かした, 形=("総得点の下に薄い字",), 境界を見る=False)
    旗を切って("刷った物の下を見る", "（直しを外すと）薄い鉛筆の上に総得点を黙って刷る", None,
              lambda r, 記録, _: r == "通る" and not any("総得点の下に字" in x for x in 記録["印"]), 形=("総得点の下に薄い字",), 境界を見る=False)
    回す("総得点欄が薄い鉛筆で一杯: 止める（C5 案1・D-302）", None, lambda r, *_: "総得点欄の中に置き場がない" in r, 形=("総得点欄が薄い字で一杯",), 境界を見る=False)
    globals()["矢印のページの番号"] = lambda p, ページ: 99   # 説明のページが続きのページより後ろ（前を指す矢印）
    try:
        回す("「→Nページに続く」が前のページを指す: 印（C5 案6・D-302）", 長い説明, lambda r, 記録, _: r == "通る" and any("前のページを指す" in x for x in 記録["印"]), 下の欄=330)
        旗を切って("前を指す矢印に印", "（直しを外すと）前を指す矢印に印が出ない", 長い説明, lambda r, 記録, _: r == "通る" and not any("前のページを指す" in x for x in 記録["印"]), 下の欄=330)
    finally:
        globals()["矢印のページの番号"] = None
    元の置き = 部品.番号の横に置く
    部品.番号の横に置く = lambda 枠, w, h, *a, **k: fitz.Rect(100, 160, 100 + w, 160 + h)   # 答案の1行目の字の行の中
    try:
        回す("判定印の置き場が字の行の中だけ: 付けずに印（D-225）", None, lambda r, 記録, _: r == "通る" and not 記録["判定印"] and any("字の行の中しかなく" in x for x in 記録["印"]))
        旗を切って("字の中の判定印を外す", "（直しを外すと）判定印の左右に字で止まる（D-225）", None, lambda r, *_: "左右の両方に字がある" in r)
    finally:
        部品.番号の横に置く = 元の置き
    def 欄全体の裁量(赤):
        字のある欄全体(赤)
        赤["指摘"][1]["結果"] = "裁量"
    回す("字のある欄の欄全体の裁量（一部だけ引く）も、かぎ括弧と記号と点数で通る（D-225）", 欄全体の裁量,
         lambda r, 記録, a: r == "通る" and bool(next(x for x in 記録["指摘"] if x["指摘ID"] == "1-1")["箱"]))
    旗を切って("裁量も表を引く", "（直しを外すと）表現の表に行がなく止まる（D-225）", 欄全体の裁量, lambda r, *_: "裁量 の行がない" in r)
    # かぎ括弧の置き場がないときは、止めずに描かず、記号と点数だけ置いて印を出す（A-9・D-093。直す前は「欄の左にかぎ括弧の置き場がない」で止まった）
    global かぎ括弧の候補の数
    元の数, かぎ括弧の候補の数 = かぎ括弧の候補の数, 0
    try:
        回す("かぎ括弧の置き場がない: 止めずに描かず、記号と点数だけ置いて印を出す", 字のある欄全体,
             lambda r, 記録, a: 説明が通る(r, 記録, a) and not next(x for x in 記録["指摘"] if x["指摘ID"] == "1-1").get("かぎ括弧")
             and any("かぎ括弧を描かずに" in x for x in 記録["印"]))
        # D-393: かぎ括弧がなく、行の字の終わりの右にも入らないとき、最後の罫線の下に置く。直しを外すと止まる
        global 行の字の終わりを見る
        行の字の終わりを見る = False
        try:
            回す("かぎ括弧も行の字の終わりの右もないとき、最後の罫線の下に記号と点数を置く（D-393）", 字のある欄全体,
                 lambda r, 記録, a: 説明が通る(r, 記録, a) and "最後の罫線の下" in next(x for x in 記録["指摘"] if x["指摘ID"] == "1-1")["置き方"])
            旗を切って("括弧なしは罫線の下も", "（直しを外すと）記号と点数の置き場がないで止まる（D-393）", 字のある欄全体, lambda r, *_: "記号と点数の置き場がない" in r)
        finally:
            行の字の終わりを見る = True
    finally:
        かぎ括弧の候補の数 = 元の数
    # D-290（B3 案2）: 位置.json の区間の罫線・指摘のページを後から壊すと止める。そのままは通る。旗を外すと止まらない
    global 罫線とページを照らす
    for 名, 壊す in (("区間の下の罫線を隣の行の高さへ", lambda 位: [k.__setitem__("下の罫線", [k["下の罫線"][0] + 0.02, k["下の罫線"][1]]) for k in 位["指摘"][0]["区間"][:1]]),
                    ("指摘のページを 2 に", lambda 位: 位["指摘"][0].__setitem__("ページ", 2))):
        for 旗 in (True, False):
            with tempfile.TemporaryDirectory() as t:
                答案 = 作り話の案件(Path(t))
                位置 = 位置道具.求める(答案); 壊す(位置)
                (答案 / "位置.json").write_text(json.dumps(位置, ensure_ascii=False), encoding="utf-8")
                罫線とページを照らす = 旗
                try:
                    組む(答案, "見本"); 結果 = "通る"
                except 止める as e:
                    結果 = str(e)
                except Exception as e:   # 旗を外すと、壊れたページで後の所が落ちることもある（止めの文が出ないことだけを見る）
                    結果 = f"{type(e).__name__}"
                finally:
                    罫線とページを照らす = True
                当 = ("罫線かページが" in 結果) == 旗
                ok &= 当
                print(f"  {'○' if 当 else '×'} {名}: {'止める' if 旗 else '（直しを外すと）止めの文が出ない'}（{結果[:50]}）")
    # 下線を下げる（A-10・D-094）: AI が画像で「下線が対象の語句の外」と決めた指摘は、下線を引かずに対象の行だけの横にかぎ括弧。
    # 直す前は 位置.json に区間も欄全体もなく「位置に区間も欄全体もない」で止まった（直しを外すと落ちる）
    def 裁量にする(赤):
        赤["指摘"][1]["結果"] = "裁量"   # 1-1（得点の側は変えない: 組版の表の引き方だけを見る）
    for 名, 指ID, 変える in (("減点", "1-1", None), ("減点なし（表現の表では欄全体なら括弧なし）", "1-2", None), ("結果が裁量（表現の表に語句・裁量の行はない）", "1-1", 裁量にする)):
        with tempfile.TemporaryDirectory() as t:
            答案 = 作り話の案件(Path(t), 変える)
            (答案 / "下線を下げる.json").write_text(json.dumps({"下げる": [{"指摘ID": 指ID, "方法": "行のかぎ括弧", "理由": "作り話"}]}, ensure_ascii=False), encoding="utf-8")
            位置 = 位置道具.求める(答案)
            (答案 / "位置.json").write_text(json.dumps(位置, ensure_ascii=False), encoding="utf-8")
            try:
                記録 = 組む(答案, "見本")
                止 = [x for x in 確かめる(答案, 記録) if x[0] == "止める"]
                結果 = "止める: " + 止[0][1] if 止 else "通る"
            except 止める as e:
                記録, 結果 = None, f"止める: {e}"
            当 = 結果 == "通る"
            if 当:
                位 = next(x for x in 位置["指摘"] if x["指摘ID"] == 指ID)
                x = next(x for x in 記録["指摘"] if x["指摘ID"] == 指ID)
                行 = json.loads((答案 / "行の位置.json").read_text(encoding="utf-8"))["欄"][位["欄ID"]]["行"][位["下げた"]["行"][0]: 位["下げた"]["行"][1] + 1]
                上, 下 = 材料.線のy(行[0]["上"], 0.5) * 842, 材料.線のy(行[-1]["下"], 0.5) * 842
                当 = (not 位["区間"] and bool(位["元の区間"]) and bool(x.get("かぎ括弧")) and 上 <= x["かぎ括弧"][1] < x["かぎ括弧"][2] <= 下
                      and x["置き方"].startswith("行のかぎ括弧") and any("下線をやめて" in m for m in 記録["印"]))
                (答案 / "下線を下げる.json").write_text(json.dumps({"下げる": []}), encoding="utf-8")   # 位置を求め直さずに組むと止まる
                try:
                    組む(答案, "見本")
                    当 = False
                except 止める as e:
                    当 &= "下線を下げる.json から作った物でない" in str(e)
            ok &= 当
            print(f"  {'○' if 当 else '×'} 下線を下げた指摘（{名}）は、対象の行だけの左にかぎ括弧・印・下げの写しが古いと止める（{結果[:50]}）")
    # D-188 追い（本人 2026-11-28）: 欄の1行目は上が枠の上の空きまで広く、行のかぎ括弧が行の字より大きく描かれた。
    # 高さは欄のふつうの行の高さ（中央）まで。切り替えを外すと広い上の端から描く（直しを外すと落ちる）
    global 下げの括弧を整える
    def 高い1行目(整える):
        global 下げの括弧を整える
        with tempfile.TemporaryDirectory() as t:
            答案 = 作り話の案件(Path(t))
            (答案 / "下線を下げる.json").write_text(json.dumps({"下げる": [{"指摘ID": "1-1", "方法": "行のかぎ括弧", "理由": "作り話"}]}, ensure_ascii=False), encoding="utf-8")
            位置 = 位置道具.求める(答案)
            l0 = next(x for x in 位置["指摘"] if x["指摘ID"] == "1-1")["下げた"]["行"][0]
            行p = 答案 / "行の位置.json"; 行d = json.loads(行p.read_text(encoding="utf-8"))
            欄ID = next(x for x in 位置["指摘"] if x["指摘ID"] == "1-1")["欄ID"]
            rows = 行d["欄"][欄ID]["行"]
            rows[l0]["上"] = [rows[l0]["上"][0] - 0.03, rows[l0]["上"][1]]   # 1行目のように上を 25pt ほど広げる
            行p.write_text(json.dumps(行d, ensure_ascii=False), encoding="utf-8")
            位置 = 位置道具.求める(答案)
            (答案 / "位置.json").write_text(json.dumps(位置, ensure_ascii=False), encoding="utf-8")
            下げの括弧を整える = 整える
            try:
                記録 = 組む(答案, "見本")
            finally:
                下げの括弧を整える = True
            高さ = sorted(材料.線のy(r["下"], 0.5) - 材料.線のy(r["上"], 0.5) for r in rows)[len(rows) // 2] * 842
            k = next(x for x in 記録["指摘"] if x["指摘ID"] == "1-1")["かぎ括弧"]
            return k[2] - k[1], 高さ, len(rows)
    直, 高さ, 行数 = 高い1行目(True)
    外, _, _ = 高い1行目(False)
    当 = 行数 >= 2 and 直 <= 高さ and 外 > 高さ + 10
    ok &= 当
    print(f"  {'○' if 当 else '×'} 上の広い行の行のかぎ括弧は欄のふつうの行の高さまで（{直:.1f}pt・行の高さ {高さ:.1f}pt・切り替えを外すと {外:.1f}pt）")
    def 欄全体の減点なし(赤):
        赤["指摘"][0]["対象"] = {"欄ID": "1"}
    回す("欄全体の減点なしは、かぎ括弧なしで記号と点数だけ（表現の表）", 欄全体の減点なし,
         lambda r, 記録, a: 説明が通る(r, 記録, a) and not next(x for x in 記録["指摘"] if x["指摘ID"] == "1-2").get("かぎ括弧"))
    # 読めない字の印（A-5・D-071）: 確定した読み取りの印は、続きのページの「あなたの答案」に生徒向けの言い方で刷る。AI の文に書いた印は返却PDF の検査で止める
    def 印を置き換えた(r, 記録, 答案):
        if r != "通る":
            return False
        文 = "".join(pg.get_text() for pg in fitz.open(答案 / "返却.pdf")).replace("\n", "")
        続き = 文[文.find("あなたの答案"):]
        return not 読めない字.残り(文) and f"彼はその{読めない字.生徒向け}（ア）だことがない" in 続き
    回す("読めない字の印を対象にした指摘（答案03 の 7）", None, 印を置き換えた, 形=("読めない字",))
    def 答案の上に印(赤):
        赤["指摘"][1]["答案の上"] = "作り話の[読めません]の所は誤りです。"
    回す("AI の文（答案の上）に確認の時の印を書いた", 答案の上に印, lambda r, *_: "読めない字の印" in r, 形=("読めない字",))
    with tempfile.TemporaryDirectory() as t:   # 講評を測る は組版と同じ行の数を出す
        答案 = 作り話の案件(Path(t))
        n, 入る, _ = 講評を測る(答案)
        位置 = 位置道具.求める(答案)
        (答案 / "位置.json").write_text(json.dumps(位置, ensure_ascii=False), encoding="utf-8")
        記録 = 組む(答案, "見本")
        当 = (n, 入る) == (記録["講評"]["行"], 記録["講評"]["入る行"])
        ok &= 当
        print(f"  {'○' if 当 else '×'} 講評を測る（{n}/{入る} 行）が組版と同じ")
    # 記号と点数の箱の左右に外の字が接する（今週の不具合メモ 31: 用紙に印刷の「60字」が「−10」に接した）
    d = fitz.open()
    pg = d.new_page(width=595, height=842)
    pg.insert_text((300, 410), "60字", fontsize=9, fontname="helv")
    絵 = ページの絵(pg, [])
    接 = fitz.Rect(250, 401, 301.5, 414)        # 箱の右の端が「6」の左の画にかかる
    離 = fitz.Rect(244, 401, 295.5, 414)        # 「6」の 4.5pt 手前で終わる
    上 = fitz.Rect(298, 408, 330, 421)          # 箱の上の端にだけ字の下が入る（下の候補に上の行の字の尾が入る形）
    当 = 絵.横に接する(接) and not 絵.横に接する(離) and 絵.黒(上) > 0 and not 絵.横に接する(上)
    ok &= 当
    print(f"  {'○' if 当 else '×'} 記号と点数の箱の左右に外の字が接するかを見る（接する・4.5pt 離れる・上の端だけ触れる）")
    # どの候補も接するときは止めずに置き、印を出す（記号と点数の箱だけ、どこにも少し筆跡があることにする）
    # 箱の置き場を下線の端の位置で決めた作り話なので、端を詰めずに見る（D-219 の前の下線の長さ）
    位置道具.端の空きを詰める = False
    元の黒, 元の接 = ページの絵.黒, ページの絵.横に接する
    箱の高さ = MARK * 1.15 + 2 * PAD
    ページの絵.黒 = lambda self, r: max(1, 元の黒(self, r)) if abs(r.height - 箱の高さ) < 0.01 else 元の黒(self, r)
    ページの絵.横に接する = lambda self, r, 幅=2.0, 下限=2: True
    try:
        with tempfile.TemporaryDirectory() as t:
            答案 = 作り話の案件(Path(t))
            (答案 / "位置.json").write_text(json.dumps(位置道具.求める(答案), ensure_ascii=False), encoding="utf-8")
            記録 = 組む(答案, "見本")
            接 = [x for x in 記録["印"] if "左右に字が接する" in x]
            当 = len(接) == len(記録["指摘"]) and not any(x[0] == "止める" for x in 確かめる(答案, 記録))
    except 止める:
        当 = False
    finally:
        ページの絵.黒, ページの絵.横に接する = 元の黒, 元の接
    ok &= 当
    print(f"  {'○' if 当 else '×'} どの候補も左右に字が接するときは止めずに置き、印を出す（印 {len(接) if 当 else '—'}）")
    # 記号と点数の箱の中は空いていても、すぐ右に生徒の字の尾があると「−1」が「−10」に見える（ベイシック英作文の予行演習の 6-3・D-176）
    尾 = fitz.Rect(255.0, 228.0, 258.5, 241.0)   # 作り話の字の尾（点数の右 1.8pt）
    def 尾から離した(r, 記録, 答案):
        if r != "通る":
            return False
        x = next(x for x in 記録["指摘"] if x["指摘ID"] == "1-1")
        箱 = fitz.Rect(x["箱"])
        罫 = [L for e in json.loads((答案 / "行の位置.json").read_text(encoding="utf-8"))["欄"].values() for q in e.get("行", []) for L in (q["上"], q["下"])]
        絵 = ページの絵(fitz.open(答案.parent.parent / "受領" / "答案01.pdf")[0], 罫)   # 組版と同じく罫線は筆跡に数えない
        return 絵.黒(尾) > 0 and not 箱.intersects(尾) and 箱.x1 < 255.2 - 1 and not 絵.右に筆跡が近い(箱)   # いつもの箱（右の端 255.2）から離れ、右 4pt に字の尾がない
    回す("記号と点数のすぐ右に字の尾（箱の中は空き）: 字の尾から離して置く（D-176）", None, 尾から離した, 形=("点数の右に字の尾",))
    global 右の筆跡から離す
    右の筆跡から離す = False
    try:
        回す("（直しを外すと）記号と点数を字の尾のすぐ左に置く", None, lambda r, 記録, 答案: r == "通る" and not 尾から離した(r, 記録, 答案),
             形=("点数の右に字の尾",))
    finally:
        右の筆跡から離す = True
    位置道具.端の空きを詰める = True
    # 想定の表（D-176）: まだ本物で見ていない形を作り話で通す。どれも作り話の筆跡の所に原本の字があり（>0）、返却の赤がそこにかからないことを見る
    def 赤がかからない(答案, 枠, ページ=0):
        原 = fitz.open(答案.parent.parent / "受領" / "答案01.pdf")[ページ]
        字 = ページの絵(原, []).黒(枠)
        pix = fitz.open(答案 / "返却.pdf")[ページ].get_pixmap(clip=枠, dpi=200)
        赤 = sum(1 for y in range(pix.height) for x in range(pix.width) if (lambda c: c[0] > 170 and c[1] < 110 and c[2] < 110)(pix.pixel(x, y)))
        return 字 > 0 and 赤 == 0
    def 書き込みを避ける(r, 記録, 答案):   # 位置の読み直しは注記の字も拾い、駅で の境界は後ろはみ出しで不合格になりうる（印・手順書 06 の表の②）。下線は 駅で の下にあることを見る
        if r != "通る":
            return False
        位 = {x["指摘ID"]: x for x in json.loads((答案 / "位置.json").read_text(encoding="utf-8"))["指摘"]}
        k = 位["1-2"]["区間"][-1]
        f = fitz.Font(fontfile=FONT)
        駅の左, での右 = (90 + f.text_length("私たちは昨日駅で"[:n], 18) for n in (6, 8))
        return 赤がかからない(答案, fitz.Rect(212, 229.5, 260, 244)) and abs(k["x0"] * 595 - 駅の左) < 4 and abs(k["x1"] * 595 - での右) < 4
    回す("行の間の書き込み（3行目の上の挿入の語・注記）の所に記号と点数を置かない・下線は語の下（想定の表）", None, 書き込みを避ける,
         形=("行の間の書き込み",), 境界を見る=False)
    回す("行に線で消した字が残る（読み取りは写さない）: 下線は消した字の下に引かない（想定の表）", None,
         lambda r, 記録, 答案: r == "通る" and 赤がかからない(答案, fitz.Rect(163, 205, 178, 228)), 形=("消し線",))
    def 余分なページが通る(r, 記録, 答案):
        if r != "通る":
            return False
        d = fitz.open(答案 / "返却.pdf")   # 白紙のページは原本の順のまま（続きのページは全部の原本の後ろ・D-204）
        n = 記録["合計ページ数"]
        白紙 = d[1].get_text().replace("\n", "").replace(" ", "")   # 白紙の原本の後ろに続き（D-204）
        return n == len(d) == 3 and 白紙 == f"2/{n}ページ" and not d[1].get_drawings() and "ページの問" in d[2].get_text()
    def 最終ページを見る(r, 記録, 答案):   # R-43（D-204）: 続きの最後の1枚に合計得点がないと止める
        今 = [x[1] for x in 確かめる(答案, dict(記録)) if "最終ページ" in x[1]]
        外 = [x[1] for x in 確かめる(答案, dict(記録, 総得点="999", 検査=[])) if "最終ページ" in x[1]]
        return r == "通る" and not 今 and len(外) == 1
    回す("最終ページ（続き）の合計得点が得点と違えば止める（R-43・D-204）", None, 最終ページを見る, 形=("余分なページ",))
    回す("答案の後ろに欄も枠もない白紙のページ: 通しの番号だけ刷り、赤は描かない（想定の表）", None, 余分なページが通る, 形=("余分なページ",))
    # 用紙の枠の縦線（箱の上下へ長く続く）は字の尾でないので数えない
    d = fitz.open()
    pg = d.new_page(width=595, height=842)
    pg.draw_line((302, 380), (302, 440), color=(0, 0, 0), width=1.0)
    pg.draw_line((402, 404), (402, 416), color=(0, 0, 0), width=1.2)
    絵 = ページの絵(pg, [])
    当 = not 絵.右に筆跡が近い(fitz.Rect(255, 401, 300.5, 414.5)) and 絵.右に筆跡が近い(fitz.Rect(355, 401, 400.5, 414.5))
    ok &= 当
    print(f"  {'○' if 当 else '×'} 点数の右の長い縦線（枠）は数えず、短い字の尾は数える（D-176）")
    # 上の行のほかの指摘の下線のすぐ下の箱は後回し（今週の不具合メモ 33）。同じ行の隣・自分の下線・横に重ならない下線は見ない
    行1, 行2 = [0.30, 0.0], [0.35, 0.0]   # 罫線（y = 0.30・0.35 の水平線）
    区 = [("上の行", 1, {"x0": 0.2, "x1": 0.5, "下の罫線": 行1, "下線の差": -0.002}),
         ("隣", 1, {"x0": 0.1, "x1": 0.5, "下の罫線": 行2, "下線の差": -0.002}),
         ("自分", 1, {"x0": 0.2, "x1": 0.5, "下の罫線": 行1, "下線の差": -0.002})]
    すぐ下 = fitz.Rect(150, 0.298 * 842 + 3, 195, 0.298 * 842 + 16.5)
    d近 = 上の下線との間(すぐ下, 区, "自分", 1, 行2, 595, 842)
    d外 = 上の下線との間(fitz.Rect(320, すぐ下.y0, 365, すぐ下.y1), 区, "自分", 1, 行2, 595, 842)
    d自 = 上の下線との間(すぐ下, 区[1:], "自分", 1, 行2, 595, 842)
    当 = d近 is not None and abs(d近 - 3) < 0.1 and d近 < 上の下線から and d外 is None and d自 is None
    ok &= 当
    print(f"  {'○' if 当 else '×'} 記号と点数の箱が上の行のほかの指摘の下線のすぐ下か（{d近 and round(d近, 1)}pt・横に外れる {d外}・自分と同じ行だけ {d自}）")
    # C5 案5（D-319）: ほかの行の下線のほうが近い箱か。同じ行の隣は数えない・自分の下線のほうが近ければ当たらない
    区5 = [("自分", 1, {"x0": 0.2, "x1": 0.3, "下の罫線": 行2, "下線の差": -0.002}),
          ("上の行", 1, {"x0": 0.4, "x1": 0.6, "下の罫線": 行1, "下線の差": -0.002}),
          ("隣", 1, {"x0": 0.32, "x1": 0.5, "下の罫線": 行2, "下線の差": -0.002})]
    上の行のそば = fitz.Rect(0.45 * 595, 0.298 * 842 + 2, 0.45 * 595 + 30, 0.298 * 842 + 15)   # 上の行の下線のすぐ下（自分の下線から遠い）
    自分のそば = fitz.Rect(0.25 * 595, 0.348 * 842 + 2, 0.25 * 595 + 30, 0.348 * 842 + 15)
    当 = ほかの行の下線のほうが近い(上の行のそば, 区5, "自分", 1, 595, 842) and not ほかの行の下線のほうが近い(自分のそば, 区5, "自分", 1, 595, 842) \
        and not ほかの行の下線のほうが近い(上の行のそば, [x for x in 区5 if x[0] != "上の行"], "自分", 1, 595, 842)
    ok &= 当
    print(f"  {'○' if 当 else '×'} 記号と点数の箱が、自分の下線よりほかの行の下線に近いか（同じ行の隣は数えない・C5 案5）")
    # D-357: スキャンの縦の筋（ページの内側の上から下までの細い線）は筆跡に数えない。端の近くの用紙の枠の縦の線は筋にしない
    global 縦の筋を除く
    d筋 = fitz.open()
    pg = d筋.new_page(width=595, height=842)
    pg.draw_line((0.45 * 595, 5), (0.45 * 595, 837), color=(0, 0, 0), width=0.8)   # 筋
    pg.draw_line((0.05 * 595, 60), (0.05 * 595, 800), color=(0, 0, 0), width=0.8)  # 用紙の枠の縦の線（端の近く）
    箱 = fitz.Rect(0.45 * 595 - 20, 400, 0.45 * 595 + 20, 412)
    箱端 = fitz.Rect(0.05 * 595 - 10, 400, 0.05 * 595 + 10, 412)
    結 = []
    for 旗 in (True, False):
        縦の筋を除く = 旗
        try:
            e筋 = ページの絵(pg, [])
            結.append((len(e筋.筋) > 0, e筋.黒(箱), e筋.黒(箱端)))
        finally:
            縦の筋を除く = True
    当 = 結[0][0] and 結[0][1] <= INK_MAX and 結[0][2] > INK_MAX and (not 結[1][0]) and 結[1][1] > INK_MAX
    ok &= 当
    print(f"  {'○' if 当 else '×'} スキャンの縦の筋は筆跡に数えず、端の枠の線は数える・直しを外すと筋の上が筆跡になる（{結}・D-357）")
    # 右・下・上・引き出し線のどこにも置けないときは下線の左に置き、印を出す（今週の不具合メモ 33 の続き）。
    # 作り話の案件で、左の候補のほかを全部なくして組む（直しを外すと「置き場がない」で止まる）
    g = globals()
    元の候補 = (g["候補"], g["引き出し候補"])
    g["候補"] = lambda *a, **k: iter(())
    g["引き出し候補"] = lambda *a, **k: iter(())
    置き方 = []
    try:
        with tempfile.TemporaryDirectory() as t:
            答案 = 作り話の案件(Path(t))
            (答案 / "位置.json").write_text(json.dumps(位置道具.求める(答案), ensure_ascii=False), encoding="utf-8")
            記録 = 組む(答案, "見本")
            置き方 = [x["置き方"] for x in 記録["指摘"]]
            左 = [x for x in 記録["印"] if "下線の左に置いた" in x]
            当 = all(n.startswith(("左", "下・左へ")) for n in 置き方) and len(左) == len(置き方) and \
                not any(x[0] == "止める" for x in 確かめる(答案, 記録))
    except 止める as e:
        当, 置き方 = False, [str(e)]
    finally:
        g["候補"], g["引き出し候補"] = 元の候補
    ok &= 当
    print(f"  {'○' if 当 else '×'} 右・下・上に置き場がなければ下線の左に置き、印を出す（{置き方}）")
    # D-136: 右・下・上・引き出し線・左のどこにも置けないとき（行の頭の短い語・医学部英語の予行演習の答案03）、下線の下の箱を少し下げて置き、印を出す。
    # 作り話の案件で、ふつうの候補を全部なくして組む（直しを外すと「置き場がない」で止まる）
    元の候補 = (g["候補"], g["引き出し候補"], g["左の候補"])
    g["候補"] = g["引き出し候補"] = g["左の候補"] = lambda *a, **k: iter(())
    結果 = {}
    try:
        for 入れる in (True, False):
            g["下げて置く"] = 入れる
            try:
                with tempfile.TemporaryDirectory() as t:
                    答案 = 作り話の案件(Path(t))
                    (答案 / "位置.json").write_text(json.dumps(位置道具.求める(答案), ensure_ascii=False), encoding="utf-8")
                    記録 = 組む(答案, "見本")
                    置き方 = [x["置き方"] for x in 記録["指摘"] if not x["置き方"].startswith("同じ所")]
                    下げ = [x for x in 記録["印"] if "下げて置いた" in x]
                    箱 = [x["箱"] for x in 記録["指摘"] if "下げて" in x["置き方"]]
                    結果[入れる] = all(n.startswith("下・") and n.endswith("下げて") for n in 置き方) and len(下げ) == len(置き方) > 0 and \
                        not any(x[0] == "止める" for x in 確かめる(答案, 記録))
            except 止める as e:
                結果[入れる] = str(e)
    finally:
        g["候補"], g["引き出し候補"], g["左の候補"] = 元の候補
        g["下げて置く"] = True
    当 = 結果.get(True) is True and isinstance(結果.get(False), str) and "置き場がない" in 結果[False]
    ok &= 当
    print(f"  {'○' if 当 else '×'} ほかに置き場がなければ下線の下の箱を少し下げて置き、印を出す（直しを外すと止まる: {結果.get(False)}）")
    # D-320（2026-12-10 の案件の答案13）: 置き場が自分の下線の真上（下線が字を横切る・取り消し線に見える）しかないときは、語の字の上の空きに置き、印を出す。
    # 作り話の案件（1-1 は1行目の語・上は空き、1-2 は3行目の語・上は2行目の字）で、候補を「自分の下線を中にはさむ引き出し線の箱」1つだけにして組む。
    # 1-1 は字の上の空きへ・印、1-2 は上に空きがないので今までどおり下線の上に置いて印（止めない）。直しを外すと両方とも下線の上に置く
    # 作り話の字は下線のすぐ上まで濃いので、差し込んだ箱は筆跡 5 画素（白くできない・上限の内）、そのすぐ下（罫線の下へ）は字で埋まっていると見る
    # （下線は箱の帯の上の方・罫線は下の方を通る。答案13 の 2-(2)-3 と同じ: 罫線の下は次の行の字・箱の中に生徒のカッコの端）
    元の候補 = (g["候補"], g["引き出し候補"], g["左の候補"])
    元の黒 = ページの絵.黒
    差し込んだ = []
    def 引き出しの差し込み(end_x, under_y, top_end, w, h, reach=60):
        r = fitz.Rect(end_x - w, under_y - 3, end_x, under_y - 3 + h)
        差し込んだ.append(tuple(r))
        yield "引き出し線", r
    g["候補"] = g["左の候補"] = lambda *a, **k: iter(())
    g["引き出し候補"] = 引き出しの差し込み
    def 黒の差し替え(self, r):
        if tuple(r) in 差し込んだ:
            return 5
        if any(abs(r.x0 - a[0]) < 0.01 and abs(r.x1 - a[2]) < 0.01 and a[1] < r.y0 < a[3] + 3 for a in 差し込んだ):   # 罫線の下へ
            return 999
        return 元の黒(self, r)
    ページの絵.黒 = 黒の差し替え
    g["下げて置く"] = False
    結果 = {}
    try:
        for 入れる in (True, False):
            g["自分の下線が横切るのは最後"] = 入れる
            try:
                with tempfile.TemporaryDirectory() as t:
                    答案 = 作り話の案件(Path(t), 形=("1行目",))
                    (答案 / "位置.json").write_text(json.dumps(位置道具.求める(答案), ensure_ascii=False), encoding="utf-8")
                    記録 = 組む(答案, "見本")
                    置き方 = {x["指摘ID"]: x["置き方"] for x in 記録["指摘"]}
                    if 入れる:
                        上 = [x for x in 記録["印"] if x.startswith("1-1: ") and "字の上の空きに置いた" in x]
                        横切る = [x for x in 記録["印"] if x.startswith("1-2: ") and "自分の下線が横切る" in x]
                        結果[入れる] = ("字の上の空き" in 置き方.get("1-1", "") and 置き方.get("1-2", "").endswith("自分の下線が字を横切る") and len(上) == len(横切る) == 1
                                     and not any(x[0] == "止める" for x in 確かめる(答案, 記録))) or 置き方
                    else:
                        結果[入れる] = 置き方
            except 止める as e:
                結果[入れる] = str(e)
    finally:
        g["候補"], g["引き出し候補"], g["左の候補"] = 元の候補
        ページの絵.黒 = 元の黒
        g["下げて置く"] = True
        g["自分の下線が横切るのは最後"] = True
    当 = 結果.get(True) is True and isinstance(結果.get(False), dict) and all(結果[False].get(i, "").endswith("罫線が字を横切る") for i in ("1-1", "1-2"))
    ok &= 当
    print(f"  {'○' if 当 else '×'} 自分の下線が字を横切る所しかなければ語の字の上の空きに置き、空きもなければ今までどおり置いて印（{結果.get(True)}・直しを外すと下線の上: {結果.get(False)}）")
    # 左の箱のすぐ左で同じ行のほかの指摘の下線が終わるなら使わない（その下線の記号に見える）。ほかの行・離れた下線は見ない
    区 = [("隣", 1, {"x0": 0.10, "x1": 150 / 595, "下の罫線": 行2}), ("上", 1, {"x0": 0.10, "x1": 150 / 595, "下の罫線": 行1})]
    箱 = fitz.Rect(155, 300, 200, 313)
    当 = 左に終わる下線(箱, 区, "自分", 1, 行2, 595) and not 左に終わる下線(箱, 区[1:], "自分", 1, 行2, 595) and \
        not 左に終わる下線(fitz.Rect(170, 300, 215, 313), 区, "自分", 1, 行2, 595)
    ok &= 当
    print(f"  {'○' if 当 else '×'} 左の箱のすぐ左で同じ行のほかの下線が終わるときだけ使わない（5pt 左は使わない・20pt 離れれば使う・上の行は見ない）")
    # 回転の印（/Rotate 90）のあるページ（D-140・ハイレベル国公立大英語の答案02）: 見たとおりの向きの座標（読み取りと同じ）で描いた赤が、
    # 見たとおりの左上に出る。作り話: 横長のページに上下の字を書き、/Rotate 90 で縦長に見せる。直しを外すと赤が左上に出ない（落ちる）
    def 左上が赤い(直す: bool, 角: int = 90) -> bool:
        元 = 部品.回転をならす_する
        部品.回転をならす_する = 直す
        try:
            d = fitz.open()
            pg = d.new_page(width=842, height=595) if 角 in (90, 270) else d.new_page(width=595, height=842)
            pg.insert_text((100, 100), "TOP", fontsize=20)
            pg.set_rotation(角)
            d2 = 部品.回転をならす(d)
            q = d2[0]
            q.draw_rect(fitz.Rect(30, 30, 90, 60), color=(1, 0, 0), fill=(1, 0, 0))   # 見たとおりの左上（page.rect の座標）
            pix = q.get_pixmap(dpi=36)
            x, y = int(60 / 72 * 36), int(45 / 72 * 36)
            r, g_, b_ = pix.pixel(x, y)[:3]
            return q.rect.width < q.rect.height and r > 200 and g_ < 80 and b_ < 80
        finally:
            部品.回転をならす_する = 元
    当 = 左上が赤い(True) and not 左上が赤い(False)
    ok &= 当
    print(f"  {'○' if 当 else '×'} 回転の印のあるページは、見たとおりの向きの座標で描いた赤が見たとおりの所に出る（直しを外すと出ない・D-140）")
    当 = all(左上が赤い(True, 角) and not 左上が赤い(False, 角) for 角 in (180, 270))   # 想定の表（D-176）: 今週の答案の /Rotate 270 と逆さの 180 も同じ
    ok &= 当
    print(f"  {'○' if 当 else '×'} 回転の印 180・270 のページも、見たとおりの所に赤が出る（直しを外すと出ない・想定の表 D-176）")
    # 番号のすぐ右から書き始める答案（D-143・ハイレベル国公立大英語の答案03）: 決まりどおり 3pt 空いていても、1字目まで 4pt 未満なら
    # 番号の左に置き直す。直しを外すと今までどおり番号の右（1字目に触れて見える所）に置く（落ちる）
    結果 = {}
    try:
        for 入れる in (True, False):
            g["判定印を離す"] = 入れる
            with tempfile.TemporaryDirectory() as t:
                答案 = 作り話の案件(Path(t), 形=("番号の右に字",))
                (答案 / "位置.json").write_text(json.dumps(位置道具.求める(答案), ensure_ascii=False), encoding="utf-8")
                記録 = 組む(答案, "見本")
                x = 記録["判定印"][0]
                結果[入れる] = (x["箱"][2] <= 56 - 3, bool(x.get("字から離した")), not any(y[0] == "止める" for y in 確かめる(答案, 記録)))
    finally:
        g["判定印を離す"] = True
    当 = 結果.get(True) == (True, True, True) and 結果.get(False) == (False, False, True)
    ok &= 当
    print(f"  {'○' if 当 else '×'} 判定印が1字目まで 4pt 未満なら番号の左に置き直す（直しを外すと番号の右のまま: {結果}）")
    # D-154（A-13 ①）: 組む前に2回目の記録を見る。記録なし・「違う」は組まない、全部「とおり」なら組む、予行演習と写しの形は印の1行で通す。
    # 直しを外すと記録なしでも組む（落ちる）
    import contextlib, inspect, io
    二 = _読み込む("二回目", "確認画面/二回目.py")
    def 組んでみる(名, 答え=None, 入れる=True):
        with tempfile.TemporaryDirectory() as t:
            答案 = 作り話の案件(Path(t) / 名)
            (答案 / "確認_読み取り.json").write_text("{}", encoding="utf-8")
            if 答え:
                欄 = {e["欄ID"]: e for e in json.loads((答案 / "読み取り.json").read_text(encoding="utf-8"))["欄"]}
                並 = [dict(y, 文=欄[y["欄ID"]]["行"][y["行"]], 答え=答え) for y in 二.並べる物(答案)["並べた"]]
                (答案 / "確認_二回目.json").write_text(json.dumps({"並べた": 並, "終えた": True}, ensure_ascii=False), encoding="utf-8")
            g["二回目を見る"] = 入れる
            出 = io.StringIO()
            try:
                with contextlib.redirect_stdout(出):
                    止 = 二回目で止める(答案)
            finally:
                g["二回目を見る"] = True
            return not 止, 出.getvalue()
    なし, 文1 = 組んでみる("本物")
    とおり, _ = 組んでみる("本物", "とおり")
    違う, 文3 = 組んでみる("本物", "違う")
    予行, 文4 = 組んでみる("予行演習_作り話")
    稽古, _ = 組んでみる("予行演習_通し稽古_作り話")   # D-302: 通し稽古は本人の役がいるので、記録なしは組まない
    元の読み込み = _読み込む
    globals()["_読み込む"] = lambda 名, ファイル: 二 if 名 == "二回目" else 元の読み込み(名, ファイル)   # 旗を切った 二 を 二回目で止める に使わせる
    二.通し稽古は本人の役 = False
    try:
        稽古外す, _ = 組んでみる("予行演習_通し稽古_作り話")
    finally:
        二.通し稽古は本人の役 = True
        globals()["_読み込む"] = 元の読み込み
    外す, _ = 組んでみる("本物", 入れる=False)
    写し = (二.写しの形(Path("/x/案件/開発_確かめ/D-097_行に黒/週/答案/答案01")) == "開発の確かめの写し" and
            二.写しの形(Path("/x/案件/週/作業/その場の直し/3/了承済み/週/答案/答案01")) == "その場の直しの写し" and
            二.写しの形(Path("/x/案件/週/答案/答案01")) is None and 二.写しの形(Path("/x/開発_確かめ/週/答案/答案01")) is None)
    つなぎ = "if 二回目で止める(答案):" in inspect.getsource(main).split("受.確かめる(答案)")[1].split("形を選んで組む(")[0]   # 受け渡しの検査の後・組む前に呼ぶ
    当 = (not なし and "2回目の記録がない" in 文1 and とおり and not 違う and "「違う」" in 文3 and 予行 and "予行演習なので" in 文4 and not 稽古 and 稽古外す
          and 写し and 外す and つなぎ)
    ok &= 当
    print(f"  {'○' if 当 else '×'} 組む前に2回目を見る: 記録なしは組まない {not なし}・全部とおりなら組む {とおり}・違うは組まない {not 違う}・"
          f"予行演習は印で通る {予行}・通し稽古は記録なしで組まない {not 稽古}（直しを外すと組む {稽古外す}・D-302）・写しの形は名で決めた物だけ {写し}・直しを外すと記録なしでも組む {外す}・組む前に呼ぶ {つなぎ}（D-154）")
    凍つなぎ = "受.赤入れの凍結を見る(答案)" in inspect.getsource(main).split("if 二回目で止める(答案):")[1].split("形を選んで組む(")[0]   # D-380: 2回目の後・組む前に呼ぶ
    ok &= 凍つなぎ
    print(f"  {'○' if 凍つなぎ else '×'} 組む前に赤入れの凍結と意味の点検を見る（中身の試しは 受け渡しを確かめる.py --試す・D-380）")
    print("試す:", "合格" if ok else "不合格")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
