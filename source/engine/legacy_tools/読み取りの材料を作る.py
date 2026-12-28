#!/usr/bin/env python3
"""読み取りの材料を作る・確かめる（段階2 項目3・D-037）。手順は 道具/手順/02_読み取り.md。

案件フォルダの形（設計 §2）: <案件>/受領/（原本）・<案件>/答案/<答案ID>/・<案件>/課題/<課題ID>/。
JSON の「原本.ファイル」は <案件> からの相対パス（例 受領/答案01.pdf）。

使い方（<答案> は 答案/<答案ID>/、<課題> は 課題/<課題ID>/）:
  画像     <原本PDF> <出力フォルダ>   … ページごとの目盛り付き画像（作業/目盛り_p<n>.png）。欄の枠はこの目盛りで読む（D-019）
  行       <答案>                     … 読み取り_下書き.json の欄の枠の中で罫線を探し（カッコの欄は印刷の英文の行を探し）、行の位置.json と 作業/枠_p<n>.png（枠と行を重ねた画像）を作る。
                                        行の数は罫線と筆跡だけから求める（読み取りの行数は使わない）
  切り抜き <答案>                     … 行ごとの切り抜き（作業/行/<欄ID>_<行>.png・250dpi）と、空欄・記号の欄・一言欄・記名欄の切り抜き。AI はこれを見て読む
  資料     <課題> <原本PDF>           … PDF の文字の層から 資料読み取り_下書き.json の下書き（段落ごと）と、見比べる画像（作業/資料_p<n>.png）を作る。
                                        文字の層のないページは段落なしで出す（AI が画像から読む）
  拡大     <答案> <欄ID:行> [<欄ID:行> …] … 行を 400dpi で切り出して縦に並べた1枚（作業/拡大/）。自信のない字を見直す・同じ生徒の同じ字と比べる（D-045）
  設問     <答案>                     … 欄ID・設問ID・ページ・種類・行の数だけを出す（答案の字は出さない）。基準づくりで設問ID を合わせるときに使う（手順書 03）
  凍結     <答案か課題> [--作り直した] [--止めのまま <理由>] … 確かめる が止めなら凍結しない（D-205）。下書きの SHA256 を 下書きの記録.json に書く（本人の確認の後に、AI の読み違いを数えるため）
  吸いつける <答案>                   … 下書きの箱の欄（得点欄・総得点欄・添削者欄・講評欄・一言欄）の枠を、まわりの印刷の線の箱の内側に置き直す（D-259）
  長文 <答案> [--設問 1-(1),…] [--上書き] … 1件目の長文の用紙（カッコの欄＋和訳の欄）: 罫線の組・得点欄の箱・番号の字から 用紙の欄 と 欄 の下書き（AI が枠の絵で直す・D-330）
  型 作る <答案>                      … 1件目の答案（吸いつける の後）から 課題/<課題ID>/用紙の型.json（箱の欄・欄の枠・ページの箱の目印）を作る
  型 当てる <答案> [--上書き]         … 同じ課題の2件目から: 型を目印の箱で伸び縮みを合わせて写し、箱の欄は線に吸いつける（前の答案の枠をそのまま写さない）
  確かめる <答案か課題>               … 下書きの検査（止める／印）
  試す                                 … 作り話の原本で 画像→行→切り抜き→確かめる を通し、仕込みが止まることを確かめる
"""
import hashlib
import shutil
import json
import math
import re
import statistics
import sys
import tempfile
import time
import unicodedata
from pathlib import Path

import fitz

ここ = Path(__file__).resolve().parent.parent
DPI = 200
切り抜きDPI = 250
制御文字 = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ue000-\uf8ff�\u0300-\u036f]")   # 私用領域（文字の層で字に対応のない字形）も化けとみなす
# D-181（想定の表 資料-打ち消し線の字）: 組み合わせの字（U+0300–036F・前の字に重ねる印）も化けとみなす。ハイレベル英文精読・slow reading の
# 解答解説の文字の層で、問題の英文のダッシュ「—」が U+0336 になっていた（画像はダッシュ・案件/開発_確かめ/D-181_字の列/）。刷る字体にもなく
# （赤入れ部品.py は組み合わせの字を刷らない）、基準の問題の照らしも通らない。下書きは あやしい（U+0336 は候補「—」）にし、AI が画像で直す。
組み合わせの字も化け = True   # --試す では False にして、直しを外すと落ちることを見る
_組み合わせの字 = re.compile(r"[\u0300-\u036f]")
化けの候補 = {"\u0336": ["\u2014"]}   # 長い打ち消し線の字 → ダッシュ（画像で確かめて押す・ほかの組み合わせの字は候補なし）
# D-181（想定の表 資料-合字）: 文字の層の合字（ﬁ ﬂ ﬀ ﬃ ﬄ ﬅ ﬆ・U+FB00–FB06）は、資料の下書きで道具が元の字（fi など）に開く。
# 画像では fi と同じに見え（slow reading・ハイレベル英文精読の問題の英文）、Zen Maru Gothic にも Inter にもないので、問題に写すと続きのページが
# 字の欠けで止まる。1字が2字になるので刷る字の表（1字対1字）には入れない。確認画面は文字の層との違いとして印を付けて見せる。
合字を開く = True   # --試す では False にして、直しを外すと落ちることを見る
_合字 = re.compile(r"[\ufb00-\ufb06]")


# D-181（想定の表 字-見えない字）: ゼロ幅の空白・ソフトハイフン・向きの印・BOM（書式の字）も化けとみなす。刷ると見えず（赤入れ部品.見えない字）、
# 引用の照らし（字のとおり）と語数の数えを狂わせる。確定の前に AI が消す（本物の読み取り・資料・基準には 0）。
見えない字も化け = True   # --試す では False にして、直しを外すと落ちることを見る
_見えない字 = re.compile(r"[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")



文字認識 = ここ / "道具" / "部品" / "vision_ocr"   # D-381: 運用の部品（Mac の文字認識・外へ送らない）。作り直し: swiftc -O -o 道具/部品/vision_ocr 道具/部品/vision_ocr.swift
文字認識なしで進める = False   # D-381: --試す の中で旗を立てたときだけ True にしてよい。ふだんは文字認識がなければ止まる（黙って質を落とさない）


def 文字認識がある() -> bool:
    """D-381: 文字認識があれば True。なければ止める（--試す で 文字認識なしで進める を立てたときだけ False を返して進む）。"""
    if 文字認識.exists():
        return True
    if 文字認識なしで進める:
        return False
    raise SystemExit(f"止める: 文字認識（{文字認識}）がない。`swiftc -O -o 道具/部品/vision_ocr 道具/部品/vision_ocr.swift` で作り直してからもう一度（D-381）")

def 化けの形(s: str):
    """制御文字か化けた字の場所（re の一致の並び・場所の順）。組み合わせの字も化け=False なら組み合わせの字は数えない（D-181 の前と同じ）。
    見えない字も化け=False なら書式の字は数えない。"""
    出 = [m for m in 制御文字.finditer(s) if 組み合わせの字も化け or not _組み合わせの字.fullmatch(m.group(0))]
    if 見えない字も化け:
        出 = sorted(出 + list(_見えない字.finditer(s)), key=lambda m: m.start())
    return 出


def 文字の層の字を開く(s: str) -> str:
    """資料の下書きの文の合字を元の字に開く（D-181）。"""
    return _合字.sub(lambda m: unicodedata.normalize("NFKC", m.group(0)), s) if 合字を開く else s
配点の字 = re.compile(r"配点\s*[：:]?\s*(?:[0-9]{1,2}\s+)?[0-9]+\s*点")   # 解答解説の「配点：N 点」（D-171）。「配点：①　３点　　②　４点」（NFKC で ①→1・D-180）も
採点に使う種類 = ("採点基準", "配点", "模範解答")   # 受け渡しを確かめる.py が基準の根拠を探す種類と同じ


def 配点の段落か(文: str):
    """「配点：N 点」を含む段落なら「短い」（配点の字のほかは問の番号くらい・15字まで）か「長い」、含まなければ None。
    配点の字が先（「配点：８点 \n１」）でも番号が先（「６ \n配点：24 点」）でも同じ（D-171・精読Ⅱ の不具合メモ 4）。"""
    t = unicodedata.normalize("NFKC", 文)
    if not 配点の字.search(t):
        return None
    return "短い" if len(re.sub(r"\s", "", 配点の字.sub("", t))) <= 15 else "長い"


def SHA(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def 読む(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def 書く(p: Path, d: dict):
    p.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def 根(フォルダ: Path) -> Path:
    """答案/<ID>/ か 課題/<ID>/ から案件のフォルダ。"""
    return フォルダ.resolve().parent.parent


def 原本(フォルダ: Path, d: dict) -> Path:
    p = (根(フォルダ) / d["原本"]["ファイル"]).resolve()
    if 根(フォルダ) not in p.parents:
        raise SystemExit(f"原本が案件の外: {p}")
    return p


# ---------- 画素（fitz だけ） ----------
class 灰色:
    def __init__(self, page: fitz.Page, dpi=DPI):
        pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY)
        self.元 = (page.parent, page.number)   # 足（用紙の下の印刷・D-228）を探す
        self.w, self.h, self.s = pix.width, pix.height, pix.samples

    def __call__(self, x, y):
        return self.s[y * self.w + x]


def _黒い行(img: 灰色, sx0, sx1, y0, y1, 黒の割合, 重ね=1) -> list:
    """短冊の中で、黒の割合が届く行のかたまりの [始め, 終わり]。重ね: 上下 重ね 行のどれかが黒ければ黒と数える。"""
    W, sw = img.w, sx1 - sx0
    runs, run = [], []
    for y in range(y0, y1):
        if 重ね == 1:
            n = sum(1 for v in img.s[y * W + sx0: y * W + sx1] if v < 128)
        else:
            rows = [img.s[(y + j) * W + sx0: (y + j) * W + sx1] for j in range(重ね) if y + j < img.h]
            n = sum(1 for col in zip(*rows) if min(col) < 128)
        if n / sw >= 黒の割合:
            run.append(y)
        elif run:
            runs.append((run[0], run[-1]))
            run = []
    if run:
        runs.append((run[0], run[-1]))
    return runs


注記の線を除く = True   # 想定の表の 答案-消し線（D-177）。--試す では False にして、直しを外すと落ちることを見る


足の印刷を外す = True   # D-228（京大A・浜医A 2023: 最後の罫線のすぐ下に用紙の印刷「… 英語 2023（6/7）ページ」）。--試す では False にして、直しを外すと止まる・行に入ることを見る


def _足の線(img, 上=0.90, 下=0.985):
    """用紙の大きな枠の下の線（ページの下・幅の6割より長い横の線のいちばん下）を y = a + b*x（画素）で返す。なければ None。"""
    W, H = img.w, img.h
    x0, x1, 短冊 = int(0.16 * W), int(0.88 * W), 8
    sw = (x1 - x0) // 短冊
    点 = []
    for k in range(短冊):
        r = _黒い行(img, x0 + k * sw, x0 + (k + 1) * sw, int(上 * H), int(下 * H), 0.7, 重ね=2)
        if r:
            点.append((x0 + (k + 0.5) * sw, (r[-1][0] + r[-1][1]) / 2))
    if len(点) < 6:
        return None
    mx, my = sum(p[0] for p in 点) / len(点), sum(p[1] for p in 点) / len(点)
    b = sum((p[0] - mx) * (p[1] - my) for p in 点) / (sum((p[0] - mx) ** 2 for p in 点) or 1)
    a = my - b * mx
    if abs(b) > 0.03 or max(abs(a + b * x - y) for x, y in 点) > 0.004 * H:
        return None
    return a, b


def 足の印刷(doc) -> dict:
    """用紙の下の印刷（講座名とページ番号）の所を {ページの番号(0始まり): (左, 上, 右, 下)}（ページ割合）で返す（D-228）。
    印刷はどのページにも同じ所（大きな枠の下の線から同じ高さ）にあり、生徒の字はそうならない。下の線のすぐ上の塊の位置が、
    2ページ以上・6割以上のページでそろうときだけ印刷と見る（1ページの答案・そろわない用紙は空＝今までどおり）。"""
    絵 = []
    for pg in doc:
        img = 灰色(pg, 150)
        線 = _足の線(img)
        if not 線:
            絵.append(None)
            continue
        W, H = img.w, img.h
        塊, 空, xs = None, 0, []
        for o in range(int(0.003 * H), int(0.05 * H)):
            行 = [x for x in range(int(0.14 * W), int(0.90 * W)) if 0 <= int(線[0] + 線[1] * x) - o < H and img(x, int(線[0] + 線[1] * x) - o) < 128]
            if len(行) >= 3:
                塊 = [o, o] if 塊 is None else [塊[0], o]
                空 = 0
                xs += [行[0], 行[-1]]
            elif 塊 is not None:
                空 += 1
                if 空 >= 3:
                    break
        絵.append((線, 塊, (min(xs) / W, max(xs) / W), W, H) if 塊 else None)
    有 = [(i, e) for i, e in enumerate(絵) if e]
    if len(有) < 2:
        return {}
    中 = lambda v: sorted(v)[len(v) // 2]
    m0, m1 = 中([e[1][0] / e[4] for _, e in 有]), 中([e[1][1] / e[4] for _, e in 有])
    そろう = [(i, e) for i, e in 有 if abs(e[1][0] / e[4] - m0) <= 0.003 and abs(e[1][1] / e[4] - m1) <= 0.003]
    左, 右 = (中([e[2][j] for _, e in そろう]) for j in (0, 1)) if そろう else (0, 0)
    if len(そろう) < max(2, 0.6 * len(doc)) or not 0.006 <= m1 - m0 <= 0.025 or 右 - 左 < 0.2 or any(abs(e[2][0] - 左) > 0.02 or abs(e[2][1] - 右) > 0.02 for _, e in そろう[:1]):
        return {}
    出 = {}
    for i, e in 有:   # 線のあるページなら、そろわないページ（生徒の字が印刷に続く）にも同じ所に当てる
        (a, b), H, W = e[0], e[4], e[3]
        ys = [a + b * x * W for x in (左, 右)]
        出[i] = (左 - 0.01, (min(ys) / H - m1) - 0.0015, 右 + 0.01, max(ys) / H + 0.002)
    return 出


def 足(img) -> tuple | None:
    """この画像のページの、用紙の下の印刷の所（足の印刷）。1つの PDF につき1回だけ探す。"""
    if not 足の印刷を外す or not getattr(img, "元", None):
        return None
    doc, n = img.元
    if not hasattr(doc, "_足の印刷"):
        doc._足の印刷 = 足の印刷(doc)
    return doc._足の印刷.get(n)


マス目の並びで補う = True   # D-241。--試す では False にして、直しを外すと線が足りないことを見る


def マス目の抜けた線(img: 灰色, 枠, 線: list, y0: int, y1: int) -> list:
    """マス目の横の線の並び（マスの高さ h と行の間 g の交互。すき間のないマス目は h だけ）から外れて1本だけ抜けた所に、薄い・途切れた線があれば足す
    （ハイパー長文演習 2-2・一橋大 2-問3・D-241。前は黒の割合に届かない短冊があると線を失い、行の帯が2倍になるか、枠の 0.003 の違いで止まった）。
    足すのは: ①2本の間が 並びの2つの間隔の和 のとき、その途中 ②線が奇数本（上下の組が欠ける）で、いちばん下の線の下 h の所。どちらも、その高さ（前後2画素）の
    黒が、マス目の左の端から続く幅の 45% 以上あるときだけ（字のない所・枠の外には足さない）。"""
    W, H = img.w, img.h
    x0, x1 = int(枠[0] * W), int(枠[2] * W)
    傾 = sorted(c[1] for c in 線)[len(線) // 2]
    xm = (枠[0] + 枠[2]) / 2
    ys = [(a + b * xm) * H for a, b in 線]
    間 = [q - p for p, q in zip(ys, ys[1:])]
    組 = []   # 間隔の組（1割以内を同じと見る）と数
    for d in sorted(間):
        if 組 and abs(d - 組[-1][0] / 組[-1][1]) <= 0.1 * d:
            組[-1][0] += d; 組[-1][1] += 1
        else:
            組.append([d, 1])
    多い = sorted(組, key=lambda c: -c[1])[:2]
    基 = sorted(s / n for s, n in 多い if n >= 2)
    if not 基:
        return []
    def 黒さ(y, 幅=1.0):
        # 左の端のマスの線から右へ: 黒い列の割合（前後2画素）
        右 = x0 + int((x1 - x0) * 幅)
        黒 = [any(0 <= yy < H and img(x, yy) < 150 for yy in range(int(y + 傾 * (x / W - xm) * H) - 2, int(y + 傾 * (x / W - xm) * H) + 3)) for x in range(x0, 右, 2)]
        端 = next((k for k, v in enumerate(黒) if v), None)
        return sum(黒[端:]) / max(1, len(黒) - 端) if 端 is not None and 端 < 0.06 * len(黒) + 8 else 0.0
    出 = []
    def 足す(y, 下限, 幅=1.0):
        候 = [(黒さ(yy, 幅), yy) for yy in range(int(y) - 4, int(y) + 5)]
        s, yy = max(候)
        # 線は細い: すぐ上下（7〜9画素）より濃い所だけ（字のある行の中は足さない）
        回り = max(黒さ(yy - 9, 幅), 黒さ(yy + 9, 幅))
        if s >= 下限 and s >= 回り + 0.25:
            出.append((yy / H - 傾 * xm, 傾))
            return True
        return False
    for p, d in zip(ys, 間):
        if any(abs(d - c) <= 0.1 * d for c in 基):
            continue
        全 = [s / n for s, n in 組 if s / n < 0.9 * d]
        for a, b in [(a, b) for a in 全 for b in 全 if (a in 基 or b in 基) and abs(d - a - b) <= 0.08 * d and (a != b or len(全) == 1)]:
            if 足す(p + a, 0.45):
                break
    if len(基) == 2:   # 最後の短い行: 上下の組の片方（奇数本）か、組ごと（偶数本）
        h, g = (基[1], 基[0]) if abs(間[0] - 基[1]) <= abs(間[0] - 基[0]) else (基[0], 基[1])
        if (len(線) + len(出)) % 2 == 1:
            if abs(間[-1] - g) <= 0.12 * g and ys[-1] + h < y1:
                足す(ys[-1] + h, 0.6, 0.25)
        elif abs(間[-1] - h) <= 0.12 * h and ys[-1] + g + h < y1:
            前 = len(出)
            if 足す(ys[-1] + g, 0.6, 0.25) and not 足す(ys[-1] + g + h, 0.6, 0.25):
                del 出[前:]   # 下の線がなければ行でない
    elif len(基) == 1 and (len(線) + len(出)) % 2 == 0 and ys[-1] + 2 * 基[0] < y1:   # マスの高さと行の間がほぼ同じ用紙（一橋大 2-問3: 56 と 54 画素）: 2本とも見つかったときだけ
        前 = len(出)
        if 足す(ys[-1] + 基[0], 0.6, 0.25) and not 足す(ys[-1] + 2 * 基[0], 0.6, 0.25):
            del 出[前:]
    return 出


def 罫線を探す(img: 灰色, 枠, pad=0.03, 短冊=8, 黒の割合=0.7, つなぎ=14, 短い線=False, 右から=None, 要る割合=0.6, 除く=(), 補う=True):
    """罫線は少し傾いている。枠を縦の短冊に分け、短冊ごとに黒い行を探し、つないで直線 y = a + b*x（ページ割合）にする。
    細く斜めに写った線（1画素ほどの線が上下2行の画素に分かれ、どの1行も黒の割合に届かない・2026-11-19 不具合メモ 7）は、
    上下2行を重ねて見たときだけ届く行を足す（1行で届く行はそのまま使うので、今まで見つかった線は変わらない）。
    短い線: マス目の欄（不具合メモ 2）。左端の短冊から始まる、幅の半分に満たない線（字数の少ない最後の行）も線にする。
    右から: 行の頭の印刷のある欄（A-12 予行演習の2講座目）。印刷の行の罫線は印刷の右から欄の右までの短い線なので、
    欄の幅では見つからない（行が1つ足りなくなる）。印刷の右の端から欄の右までを別に探し、見つけた線と重ならない線を足す
    （傾きは欄の幅で見つけた線の真ん中の値）。要る割合: 線とみなすのに要る短冊の割合。
    除く: 生徒の注記の枠（欄の除く）。短冊の真ん中の半分以上が注記の枠の中を通り、しかも罫線の並びから外れた線（注記にかからない線の
    いちばん狭い間隔を P として、いちばん近い注記にかからない線からの距離が P の倍数から 0.25P より離れる）は罫線にしない（欄の幅の6割を越えて
    定規で引いたような消し線が罫線に見え、行が2つに割れる。消した所を注記で囲めば行に戻る・想定の表の 答案-消し線・D-177）。
    注記の枠が下の罫線にかかっても、並びの上の線なので残す（落とすと2行が1行に合わさり、行の数が合って黙って通る）。
    注記にかからない線が2本に満たない欄（下線1本の欄など）は並びで落とさない。ただし注記にかからない線が2本に満たない欄では、
    いちばん下の線より上で注記の枠の中を通る線は消し線なので落とす（二重線は2本・いちばん下の線は注記にかかっても残す・D-312）。"""
    W, H = img.w, img.h
    x0, x1 = int(枠[0] * W), int(枠[2] * W)
    y0, y1 = int(max(0, 枠[1] - pad) * H), int(min(1, 枠[3] + pad) * H)
    sw = max(1, (x1 - x0) // 短冊)
    一行, 二行 = [], []
    for k in range(短冊):
        sx0, sx1 = x0 + k * sw, x0 + (k + 1) * sw
        一 = _黒い行(img, sx0, sx1, y0, y1, 黒の割合)
        二 = [r for r in _黒い行(img, sx0, sx1, y0, y1, 黒の割合, 重ね=2)
             if not any(r[0] <= q[1] + 1 and q[0] <= r[1] + 1 for q in 一)]
        一行.append(((sx0 + sx1) / 2, [(a + b) / 2 for a, b in 一]))
        二行.append(((sx0 + sx1) / 2, sorted((a + b) / 2 for a, b in 一 + 二)))
    線 = []
    使った = set()
    見つけた = 一行

    def 足す(pts):
        n = len(pts)
        mx = sum(p[0] for p in pts) / n
        my = sum(p[1] for p in pts) / n
        sxx = sum((p[0] - mx) ** 2 for p in pts) or 1
        b = sum((p[0] - mx) * (p[1] - my) for p in pts) / sxx
        a = my - b * mx
        線.append((a / H, b * W / H))

    def たどる(k0, ystart, rngs):
        pts, ks = [(見つけた[k0][0], ystart)], [(k0, ystart)]
        for rng in rngs:
            last = ystart
            for k in rng:
                cx, ys = 見つけた[k]
                near = [y for y in ys if abs(y - last) <= つなぎ]
                if near:
                    y = min(near, key=lambda y: abs(y - last))
                    pts.append((cx, y))
                    ks.append((k, y))
                    last = y
                elif 短い線 and k0 == 0:
                    break   # 短い線は左から途切れずに続く所だけ
        return pts, ks

    mid = 短冊 // 2
    xm = (x0 + x1) / 2
    for 段 in (一行, 二行):   # 先に1行で見る（今までどおり）。2行重ねは、1行で見つけた線と重ならない線だけ足す
        見つけた = 段
        前 = list(線)
        for ystart in 見つけた[mid][1]:
            pts, ks = たどる(mid, ystart, (range(mid + 1, 短冊), range(mid - 1, -1, -1)))
            if len(pts) >= 短冊 * 要る割合:
                if 段 is 二行:
                    if 前 and min(abs((a + b * xm / W) * H - ystart) for a, b in 前) <= つなぎ:
                        continue
                足す(pts)
                使った.update((段 is 二行, k, y) for k, y in ks)
    見つけた = 一行
    使った = {(k, y) for t, k, y in 使った if not t}
    if 短い線:
        for ystart in 見つけた[0][1]:
            if (0, ystart) in 使った:
                continue
            pts, ks = たどる(0, ystart, (range(1, 短冊),))
            if len(pts) >= 3 and not any(k in 使った for k in ks):
                足す(pts)
                使った.update(ks)
    if 短い線 and マス目の短い行も見る and len(線) >= 2:
        # マス目の最後の短い行（20＋5 マスなど・幅が欄の 1/4 ほど）は、8つの短冊では 2 つにしかかからず、上の「3つ」に届かない
        # （名大英語A 2023 の I の4・D-199）。短冊を3倍に細かくして左から続く線を探し、相方の線（マスの高さ＝今ある線の間のいちばん狭い所
        # だけ離れた線）があるときだけ足す（マスの行は上下の線の組・手書きの横棒は相方がない）。
        細 = 短冊 * 3
        sw2 = max(1, (x1 - x0) // 細)
        細かい = []
        for k in range(細):
            sx0, sx1 = x0 + k * sw2, x0 + (k + 1) * sw2
            細かい.append(((sx0 + sx1) / 2, [(a + b) / 2 for a, b in _黒い行(img, sx0, sx1, y0, y1, 黒の割合)]))
        xl = 細かい[0][0]
        今 = sorted((a + b * xl / W) * H for a, b in 線)
        h = min(q - p for p, q in zip(今, 今[1:]))
        候補 = []
        for k0 in (0, 1):   # 欄の枠の左がマスの左より少し外だと、いちばん左の短冊は線が半分しかかからない（2つ目から始めてよい）
            for ystart in 細かい[k0][1]:
                if min(abs(ystart - y) for y in 今) <= つなぎ or any(abs(ystart - c[0]) <= つなぎ for c in 候補):
                    continue
                pts, last = [(細かい[k0][0], ystart)], ystart
                for k in range(k0 + 1, 細):   # 左から途切れずに続く所だけ（上の短い線と同じ）
                    near = [y for y in 細かい[k][1] if abs(y - last) <= つなぎ]
                    if not near:
                        break
                    last = min(near, key=lambda y: abs(y - last))
                    pts.append((細かい[k][0], last))
                if len(pts) >= 3:
                    候補.append((ystart, pts))
        相方 = lambda y, ys: any(abs(abs(y - q) - h) <= max(4, 0.15 * h) for q in ys if q != y)
        for ystart, pts in 候補:
            if 相方(ystart, 今 + [c[0] for c in 候補]):
                足す(pts)
    if 短い線 and マス目の並びで補う and len(線) >= 4:
        一 = []   # 同じ線を2回見つけた物（前後 4 画素・一橋大 2-問3）を1本にする
        for L in sorted(線, key=lambda c: c[0] + c[1] * xm / W):
            if not 一 or (L[0] + L[1] * xm / W - 一[-1][0] - 一[-1][1] * xm / W) * H > 4:
                一.append(L)
        線 = 一 + マス目の抜けた線(img, 枠, 一, y0, y1)
    if 右から is not None and 線 and 枠[0] < 右から < 枠[2]:
        b = sorted(c[1] for c in 線)[len(線) // 2]
        xm2 = (右から + 枠[2]) / 2
        for a2, b2 in 罫線を探す(img, [右から, 枠[1], 枠[2], 枠[3]], pad, 短冊, 黒の割合, つなぎ, 要る割合=0.5, 除く=除く, 補う=False):
            y = a2 + b2 * xm2
            if min(abs((c[0] + c[1] * xm2 - y) * H) for c in 線) > つなぎ:
                線.append((y - b * xm2, b))
    if 除く and 注記の線を除く:
        真ん中 = [(x0 + (k + 0.5) * sw) / W for k in range(短冊)]
        中 = lambda L: sum(1 for x in 真ん中 if any(b[0] <= x <= b[2] and b[1] <= 線のy(L, x) <= b[3] for b in 除く)) >= len(真ん中) / 2
        xc = (枠[0] + 枠[2]) / 2
        外 = sorted(線のy(L, xc) for L in 線 if not 中(L))
        if len(外) >= 2:
            P = min(b - a for a, b in zip(外, 外[1:]))
            def 並びの外(L):
                d = min(abs(線のy(L, xc) - y) for y in 外) / P if P > 0 else 0
                return 0.25 < d % 1 < 0.75
            線 = [L for L in 線 if not (中(L) and 並びの外(L))]
        elif 下線1本の消し線も除く and len(線) >= 2:   # D-312（C1 単元別の 2）: 下線1本の欄の消し線（二重線は2本）。いちばん下の線より上で注記の中の線は罫線にしない
            並 = sorted(線, key=lambda L: 線のy(L, xc))
            線 = [L for L in 並[:-1] if not 中(L)] + [並[-1]]
    if 補う and not 短い線 and 傾いた薄い線も探す:   # D-249: 傾いたスキャン・薄い灰色の罫線（今までの探し方で見つけた線は変えない）
        線, 外れ = 傾いた薄い線で補う(img, 枠, 線, y0, y1, つなぎ)
    else:
        外れ = []
    足枠 = 足(img)   # 用紙の下の印刷（D-228）とその下の外枠の線は、欄の罫線でない
    if 足枠:
        線 = [c for c in 線 if c[0] + c[1] * (枠[0] + 枠[2]) / 2 < 足枠[1]]
    線.sort(key=lambda c: c[0] + c[1] * (枠[0] + 枠[2]) / 2)
    if 補う and not 短い線 and 枠の線を除く:   # D-249: 枠の上下の余白（pad）で拾った解答欄の枠線は罫線でない
        残す = 並びの外の枠線を除く(線, 枠)
        # 除いた枠線は印刷の線: 筆跡・切り抜きの外の筆跡に数えない（傾いたページでは枠線の端が欄の枠の中へ入る）
        img.__dict__.setdefault("_枠線", {})[tuple(枠)] = [L for L in 線 if L not in 残す] + 外れ
        線 = 残す
    return 線


def _枠線の上(img: 灰色, 枠):
    """罫線を探す が除いた解答欄の枠線（同じ img・同じ枠）の上下 4 画素にある画素か を返す関数。なければ None（D-249）。"""
    Ls = img.__dict__.get("_枠線", {}).get(tuple(枠)) if 枠の線を除く else None
    if not Ls:
        return None
    return lambda x, y: any(abs(線のy(L, x / img.w) * img.h - y) <= 4 for L in Ls)


# ---------- D-249: 傾いた・薄い罫線を補う／枠線を除く（2026-12-03_英語5講座 の不具合メモ 1・2） ----------
傾いた薄い線も探す = True   # --試す では False にして、直しを外すと 1.7 度の傾き・薄い灰色の罫線で行が足りないことを見る
枠の線を除く = True         # --試す では False にして、直しを外すと解答欄の枠線が罫線に入ることを見る
傾きの向き = -1   # D-307: 罫線の下がり（ページの下へ向かう傾き）を「左回りが正」の度にする向き（--試す で写しが まっすぐになる向きを見る）
傾きの上限 = 3.0            # 度。これより傾いた欄は 確かめる で止める（行の切り抜きが隣の行を大きく含み、読み違えやすい・D-249）


def _二値(img: 灰色, しきい) -> bytes:
    """しきい より暗い画素を 1、ほかを 0 にした画素の並び（img ごとに持っておく）。"""
    c = img.__dict__.setdefault("_二値", {})
    if しきい not in c:
        c[しきい] = img.s.translate(bytes(1 if v < しきい else 0 for v in range(256)))
    return c[しきい]


def _紙の濃さ(img: 灰色, x0, x1, y0, y1) -> int:
    """欄の中の紙の明るさ（明るい方から 4 分の 1 の所。字と線は欄の 1〜2 割）。"""
    v = sorted(img.s[y * img.w + x] for y in range(y0, y1, 5) for x in range(x0, x1, 5))
    return v[int(len(v) * 0.75)] if v else 255


薄い字も読む = True   # B1 案4（D-304）: 鉛筆の字が 128 より明るい欄（濃さの割合が 薄い字の下限 より小さい）は、筆跡のしきいを紙の 75% にする
薄い字の下限 = 0.3     # 濃さの割合＝（128 より暗い画素）÷（紙の 75% より暗い画素）。東北大の 2 欄は 0.15・0.17、ほかの下書き 1379 欄は 0.36 以上（B1）


def 薄い字のしきい(img: 灰色, 枠) -> int | None:
    """B1 案4: 濃さの割合が 薄い字の下限 より小さく、紙の 75% より暗い画素が 筆跡の下限 を越える欄なら、そのしきい（紙の 75%）。ほかは None"""
    W, H = img.w, img.h
    x0, x1 = max(0, int(枠[0] * W)), min(W, int(枠[2] * W))
    y0, y1 = max(0, int(枠[1] * H)), min(H, int(枠[3] * H))
    if x1 <= x0 or y1 <= y0:
        return None
    T = int(_紙の濃さ(img, x0, x1, y0, y1) * 0.75)
    a = b = 0
    for y in range(y0, y1, 2):
        for v in img.s[y * W + x0:y * W + x1:2]:
            b += v < T
            a += v < 128
    return T if (b > 筆跡の下限 and a / b < 薄い字の下限) else None


class 濃くした灰色:
    """B1 案4: しきい T より暗い画素を黒（0）にした絵。筆跡を数える関数にだけ渡す（罫線を探すのは元の絵）"""
    def __init__(self, img: 灰色, T: int):
        self.元 = getattr(img, "元", None)
        self.w, self.h = img.w, img.h
        self.s = bytes(img.s).translate(bytes(0 if v < T else v for v in range(256)))

    def __call__(self, x, y):
        return self.s[y * self.w + x]


def _線の覆い(bn: bytes, W, H, xs, yc, s, xc, d0=-1, d1=1) -> list:
    """y = yc + s*(x - xc)（画素）に沿って、上下 d0〜d1 画素のどれかが暗い x の並び（True/False）。"""
    out = []
    for x in xs:
        y = int(round(yc + s * (x - xc)))
        out.append(any(0 <= y + d < H and bn[(y + d) * W + x] for d in range(d0, d1 + 1)))
    return out


def _線を確かめる(bn, W, H, x0, x1, yc, s, xc):
    """候補の線を上下 2 画素と傾き ±0.002 の中で合わせ、(覆い, yc, s) を返す。線でなければ None。
    線: 欄の幅の 6 割以上を覆い、8 つに分けた所の 5 つ以上で半分を覆い、上下 4〜6 画素の覆いが中より 0.35 以上少ない
    （手書きの字の並びは上下にも黒いので線にならない。罫線に字が重なっても、線の上下の全体は明るい）。"""
    xs = range(x0, x1, 2)
    best = None
    for ds in (0, -0.002, 0.002):
        for dy in (0, -1, 1, -2, 2):
            c = _線の覆い(bn, W, H, xs, yc + dy, s + ds, xc)
            r = sum(c) / len(c)
            if best is None or r > best[0]:
                best = (r, yc + dy, s + ds, c)
    r, y, ss, c = best
    if r < 0.6:
        return None
    n = len(c)
    if sum(1 for k in range(8) if (lambda q: sum(q) >= 0.5 * len(q))(c[k * n // 8:(k + 1) * n // 8])) < 5:
        return None
    上 = sum(_線の覆い(bn, W, H, xs, y - 5, ss, xc)) / n
    下 = sum(_線の覆い(bn, W, H, xs, y + 5, ss, xc)) / n
    if max(上, 下) > r - 0.35:
        return None
    return r, y, ss


def 傾いた薄い線で補う(img: 灰色, 枠, 線: list, y0, y1, つなぎ=14) -> list:
    """今までの探し方（黒 128・短冊 8 の横の行）で見つからない罫線を、紙との濃さの差（紙の 75%）と傾きに沿った覆いで探して足す。
    足すのは次のときだけ（ほかは今までのまま・止めは 確かめる の 行の数 に任せる）:
    ①今までの線が欄の中に 2 本以上: 新しい線が今までの線から罫線の間隔の整数倍（±0.15）の所にあり、今までの線と重ならない（薄い線・一部だけ薄いページ）
    ②今までの線が欄の中に 2 本未満（傾いたスキャン）: 新しく見つけた線と今までの線を合わせて、欄の中に 2 本以上・間隔がどれも一番狭い間隔の整数倍（±0.15）。
    返すのは（線, 並びに乗らなかった線＝解答欄の枠線など。筆跡に数えない）。
    傾きは、今までの線が 2 本以上ならその真ん中、なければ短冊ごとの暗い画素の数を傾けて重ね、山がいちばん鋭い傾き（±6 度）。"""
    W, H = img.w, img.h
    x0, x1 = int(枠[0] * W), int(枠[2] * W)
    if x1 - x0 < 40 or y1 - y0 < 10:
        return 線, []
    xc = (x0 + x1) / 2
    yc_of = lambda L: (L[0] + L[1] * xc / W) * H
    中か = lambda y: 枠[1] * H <= y <= 枠[3] * H
    今 = sorted(yc_of(L) for L in 線)
    今の中 = [y for y in 今 if 中か(y)]
    紙 = _紙の濃さ(img, x0, x1, y0, y1)
    bn = _二値(img, int(紙 * 0.75))
    n_s = 24
    sw = max(1, (x1 - x0) // n_s)
    cx = [x0 + (k + 0.5) * sw for k in range(n_s)]
    prof = [[bn.count(1, y * W + x0 + k * sw, y * W + x0 + (k + 1) * sw) for y in range(y0, y1)] for k in range(n_s)]
    prof = [[max(p[max(0, i - 1): i + 2]) for i in range(len(p))] for p in prof]   # 短冊の中の傾きのずれ（±1 画素）を許す
    L = y1 - y0

    def 重ね(s):
        A = [0] * L
        for k in range(n_s):
            sh = int(round(s * (cx[k] - xc)))
            p = prof[k]
            for i in range(max(0, -sh), min(L, L - sh)):
                A[i] += p[i + sh]
        return A

    if len(線) >= 2:
        s = sorted(c[1] for c in 線)[len(線) // 2] * H / W
    else:
        半 = (x1 - x0) / 2
        粗 = [k * 3 / 半 for k in range(-int(0.105 * 半 / 3), int(0.105 * 半 / 3) + 1)]
        点 = lambda s: sum(a * a for a in 重ね(s))
        s = max(粗, key=点)
        s = max([s + k / 半 for k in range(-3, 4)], key=点)
    A = 重ね(s)
    幅 = n_s * sw
    候補 = [i for i in range(L) if A[i] >= 0.4 * 幅 and A[i] == max(A[max(0, i - 4): i + 5])]
    新 = []
    for i in 候補:
        r = _線を確かめる(bn, W, H, x0, x0 + 幅, y0 + i, s, xc)
        if r and not any(abs(r[1] - q[1]) <= 4 for q in 新):
            新.append(r)
    新 = [q for q in 新 if min([abs(q[1] - y) for y in 今] or [1e9]) > つなぎ]
    if not 新:
        return 線, []
    形 = lambda y, ss: ((y - ss * xc) / H, ss * W / H)
    if len(今の中) >= 2:
        # 間隔は今までの線と新しい線（欄の中）を合わせて測る（今までの線が1本おきに抜けると、今までの線だけでは間隔が2倍になる）
        合わせ = sorted(set(今の中 + [q[1] for q in 新 if 中か(q[1])]))
        間 = [b - a for a, b in zip(合わせ, 合わせ[1:]) if b - a > 8]
        if not 間:
            return 線, []
        P = min(間)
        if any(abs((b - a) / P - round((b - a) / P)) > 0.15 for a, b in zip(今の中, 今の中[1:])):
            return 線, []   # 今までの線どうしが並びに乗らない（新しい線の方が並びでない）: 今までのまま
        足す = []
        for r, y, ss in 新:
            d = min(abs(y - q) for q in 今)
            if d / P >= 0.85 and abs(d / P - round(d / P)) <= 0.15:
                足す.append(形(y, s))   # 傾きは今までの線の真ん中にそろえる
        return 線 + 足す, [形(y, s) for r, y, ss in 新 if 形(y, s) not in 足す]
    全 = sorted(set([round(y, 1) for y in 今] + [round(q[1], 1) for q in 新]))
    全中 = [y for y in 全 if 中か(y)]
    if len(全中) < 2:
        return 線, []
    # 並び: いちばん多くの線が間隔の整数倍（±0.15）に乗る線を基にし、乗らない線（解答欄の枠線）は入れない。間隔は隣どうしの真ん中の値
    間 = sorted(b - a for a, b in zip(全中, 全中[1:]))
    P = 間[len(間) // 2]
    if P <= 8:
        return 線, []
    乗る = lambda y, q: (lambda r: abs(r - round(r)) <= 0.15)(abs(y - q) / P)
    基 = max(全中, key=lambda q: sum(1 for y in 全中 if 乗る(y, q)))
    並び中 = [y for y in 全中 if 乗る(y, 基)]
    if len(並び中) < 2 or any(abs((b - a) / P - round((b - a) / P)) > 0.15 or round((b - a) / P) < 1 for a, b in zip(並び中, 並び中[1:])):
        return 線, []
    ss = sorted(q[2] for q in 新)[len(新) // 2]
    return [形(y, ss) for y in 全 if 乗る(y, 基)], [形(y, ss) for y in 全 if not 乗る(y, 基)]   # 枠の中も余白も、並びに乗る線だけ（乗らない線＝解答欄の枠線は返して、筆跡に数えない）


def 並びの外の枠線を除く(線: list, 枠) -> list:
    """欄の枠の上下の余白（pad）で拾った線のうち、罫線の並びから外れた線（いちばん近い枠の中の線から、間隔の整数倍 ±0.1 より離れる）は
    解答欄の枠線とみなして除く（間隔の 0.9 倍より近い・整数倍から 0.1 より外れる。本物の罫線の並びのずれは数画素＝0.05 ほど。答案10 の 1-問1 の上の枠線は 1.55 間隔の所・枠の 0.01 の差で入ったり入らなかったりした）。
    枠の中の線が 2 本に満たない欄は今までのまま。"""
    xm = (枠[0] + 枠[2]) / 2
    y = lambda L: L[0] + L[1] * xm
    中 = [y(L) for L in 線 if 枠[1] <= y(L) <= 枠[3]]
    if len(中) < 2:
        return 線
    間 = [b - a for a, b in zip(中, 中[1:]) if b - a > 0.004]
    if not 間:
        return 線
    P = min(間)
    def 並びの外(L):
        if 枠[1] <= y(L) <= 枠[3]:
            return False
        r = min(abs(y(L) - q) for q in 中) / P
        return r < 0.9 or abs(r - round(r)) > 0.1
    return [L for L in 線 if not 並びの外(L)]


def 線のy(線, x):
    return 線[0] + 線[1] * x


破線のマス目も見る = True   # D-205。--試す では False にして、直しを外すと空のマスの行が行に数えられることを見る


def 破線の縦線(img: 灰色, 枠, 線, 端=8) -> set:
    """マス目の破線の縦の線の x（画素・前後2画素）。線の間の高さの半分以上が黒い列が、同じ x（前後2画素）で3つ以上、かつ列のある間の6割以上に並ぶ所。
    字の画は、どの行でも同じ x に高さの半分以上で並ぶことはほとんどない（D-205・ハイレベル英語長文読解 問1 の 20字×5行・100字）。"""
    if not 破線のマス目も見る:
        return set()
    x0, x1 = int(枠[0] * img.w), int(枠[2] * img.w)
    ある = []
    for La, Lb in zip(線, 線[1:]):
        列 = set()
        for x in range(x0, x1):
            xf = x / img.w
            ya, yb = int(線のy(La, xf) * img.h) + 端, int(線のy(Lb, xf) * img.h) - 端
            if yb - ya >= 12 and sum(1 for y in range(ya, yb) if 0 <= y < img.h and img(x, y) < 128) >= 0.5 * (yb - ya):
                列.add(x)
        if len(列) >= 8:   # マスの並びの間だけ（字のない行の間・行と行の間の空きは数えない）
            ある.append(列)
    if len(ある) < 3:
        return set()
    出 = set()
    for x in set().union(*ある):
        if sum(1 for 列 in ある if any(c in 列 for c in range(x - 2, x + 3))) >= max(3, 0.6 * len(ある)):
            出.update(range(x - 2, x + 3))
    return 出


def 筆跡(img: 灰色, 枠, 上, 下, 端=8, 除く=(), 下半分=False, 縦線を除く=False, 破線=frozenset()) -> int:
    """罫線の間に筆跡があるか（罫線そのものの数行は除く）。黒い画素の数（横は1つおき）。
    除く: 数えない範囲（ページ割合の枠。生徒の注記・D-067）。下半分: 間の下半分（下の罫線の側）だけ数える。
    縦線を除く: 数える高さの9割以上が黒い列（マス目の縦の線）を数えない（D-199: 空のマスの行を行にしない）。破線: 破線の縦線 の x も数えない（D-205）。"""
    x0, x1 = int(枠[0] * img.w), int(枠[2] * img.w)
    xm = (枠[0] + 枠[2]) / 2
    y0, y1 = int(線のy(上, xm) * img.h) + 端, int(線のy(下, xm) * img.h) - 端
    if 下半分:
        y0 = (y0 + y1) // 2
    if y1 <= y0:
        return 0
    R = [(b[0] * img.w, b[1] * img.h, b[2] * img.w, b[3] * img.h) for b in 除く]
    # 罫線の傾きに沿って数える（真ん中の高さで決めた帯だと、傾いた罫線の左右の端が筆跡に数えられる・2026-11-19 不具合メモ 7 の答案08）。
    # 傾きのずれが1画素に満たない欄は今までどおり
    ずれ = lambda x: int(round((線のy(上, x / img.w) - 線のy(上, xm)) * img.h))
    if abs(ずれ(x0)) < 1 and abs(ずれ(x1)) < 1:
        ずれ = lambda x: 0
    n = 0
    枠線上 = _枠線の上(img, 枠) or (lambda x, y: False)   # D-249
    for x in range(x0, x1, 2):
        列 = sum(1 for y in range(y0 + ずれ(x), y1 + ずれ(x))
                if 0 <= y < img.h and img(x, y) < 128 and not any(r[0] <= x <= r[2] and r[1] <= y <= r[3] for r in R) and not 枠線上(x, y))
        if 縦線を除く and (列 >= 0.9 * (y1 - y0) or x in 破線):
            continue
        n += 列
    return n


筆跡の下限 = 300   # 欄の全体の筆跡を見るときの目安（行の数えには使わない・D-067）
行の下半分の下限 = 30   # 罫線が2本以上の欄: 間の下半分の筆跡がこれより多ければ行（D-067）。
#   字は下の罫線に乗るので、短い行（2字だけ）でも下半分に筆跡がある。上の行の字のはみ出し（g・y の尾など）は上半分にしか出ない。
#   A-3 の本物で: 空の間・はみ出しだけの間は 0〜11、2〜3字の短い行は 66・187（全体では 66・221 で、前の下限 300 では行にならなかった）
一本の筆跡の下限 = 20   # 罫線が1本だけの欄（A-2）。11-11 の答案01 で、1語の空所は 34〜256（2字の語で 43）
外の筆跡の下限 = 60   # 切り抜きの外の筆跡（横は1つおき）。これより多ければ止める（D-038）
欄のないページも見る = True   # D-177。--試す では False にして、直しを外すと印が出ないことを見る
欄のないページの下限 = 400    # 欄も用紙の欄もないページの黒い画素（縦横1つおき・ページの縁 3% は見ない）。空欄の印と同じ目安


尾を数えない = True   # D-207。--試す では False にして、直しを外すと尾だけで止まることを見る


def 行の字の尾(img: 灰色, 枠, 行たち: list, 端=8) -> set:
    """行の切り抜きの下の端を越えて垂れた字の尾（g・p・y）の画素（ページの画素）。切り抜きの中を罫線の上の字まで切れずにつながり、
    切り抜きの下の端から行の高さの4割より下へ行かず、幅が行の高さの半分までの塊だけ（次の行に書いた字は、罫線との間が切れるか、もっと下まで来る・D-207）。"""
    出 = set()
    for r in 行たち:
        b = 行の枠(枠, r)
        x0, x1, y1 = int(b[0] * img.w), int(b[2] * img.w), int(b[3] * img.h)
        h = (b[3] - b[1]) * img.h / 1.47      # 行の枠 は行の高さの上 0.35・下 0.12 を足してある
        限 = int(y1 + 0.4 * h)
        黒い = {(x, y) for y in range(y1 + 1, min(img.h, 限 + 1)) for x in range(x0, min(img.w, x1 + 1)) if img(x, y) < 128}
        while 黒い:
            待 = [黒い.pop()]
            塊 = set(待)
            while 待:
                x, y = 待.pop()
                for q in ((x + dx, y + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)):
                    if q in 黒い:
                        黒い.discard(q)
                        塊.add(q)
                        待.append(q)
            xs = [x for x, _ in 塊]
            触れる = any(y == y1 + 1 and any(0 <= x + dx < img.w and img(x + dx, y1) < 128 for dx in (-1, 0, 1)) for x, y in 塊)
            if 触れる:   # 塊の近くだけで、切り抜きの下の端から罫線まで切れずに上れ、罫線の上にも字がある
                左, 右 = int(min(xs) - 0.4 * h), int(max(xs) + 0.4 * h)
                線y = lambda x: int(線のy(r["下"], x / img.w) * img.h)
                待 = [(x + dx, y1) for x, y in 塊 if y == y1 + 1 for dx in (-1, 0, 1) if img(min(max(x + dx, 0), img.w - 1), y1) < 128]
                見た, 届く = set(待), set()
                while 待:
                    x, y = 待.pop()
                    if y <= 線y(x) + 3:
                        届く.add(x)
                        continue
                    for q in ((x + dx, y + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)):
                        if q not in 見た and 左 <= q[0] <= 右 and 0 <= q[0] < img.w and q[1] <= y1 and img(*q) < 128:
                            見た.add(q)
                            待.append(q)
                触れる = any(img(x + dx, 線y(x) - 端 - dy) < 128 for x in 届く for dx in range(-4, 5) for dy in (0, 2, 4) if 0 <= x + dx < img.w)
            if 触れる and max(y for _, y in 塊) < 限 and max(xs) - min(xs) + 1 <= 0.5 * h:
                出 |= 塊
    return 出


def 切り抜きの外の筆跡(img: 灰色, 枠, 切り抜き: list, 端=8, 縁=8, 短い線=False, 右から=None, 除く=(), 尾=()):
    """欄の枠の中で、どの切り抜きにも入らない黒い画素の数と、その範囲（ページ割合）。罫線そのもの（上下 端 px）と枠の縁は数えない。
    除く: 罫線を探すときの注記の枠（行を求める と同じ線にする・D-177）。"""
    線 = 罫線を探す(img, 枠, 短い線=短い線, 右から=右から, 除く=除く)
    枠線上 = _枠線の上(img, 枠)
    x0, x1 = int(枠[0] * img.w) + 縁, int(枠[2] * img.w) - 縁
    y0, y1 = int(枠[1] * img.h) + 縁, int(枠[3] * img.h) - 縁
    R = [(b[0] * img.w, b[1] * img.h, b[2] * img.w, b[3] * img.h) for b in 切り抜き]
    縦線 = set()   # マス目の縦の線（線の間の高さの9割以上が黒い列）: 空のマスの行の線を筆跡に数えない（D-199）
    if 短い線 and マス目の短い行も見る:
        破線 = 破線の縦線(img, 枠, 線)
        for La, Lb in zip(線, 線[1:]):
            for x in range(x0, x1, 2):
                xf = x / img.w
                ya, yb = int(線のy(La, xf) * img.h) + 端, int(線のy(Lb, xf) * img.h) - 端
                if x in 破線:
                    縦線.update((x, y) for y in range(ya - 端, yb + 端 + 1))
                elif yb - ya >= 4 and sum(1 for y in range(ya, yb) if any(img(c, y) < 128 for c in ((x - 1, x, x + 1) if マス目の並びで補う else (x,)))) >= 0.9 * (yb - ya):
                    縦線.update((x, y) for y in range(ya - 端, yb + 端 + 1))
    n, xs, ys = 0, [], []
    for y in range(y0, y1):
        for x in range(x0, x1, 2):
            if img(x, y) >= 128:
                continue
            if (x, y) in 縦線 or (x, y) in 尾:
                continue
            if any(r[0] <= x <= r[2] and r[1] <= y <= r[3] for r in R):
                continue
            xf = x / img.w
            if any(abs(線のy(L, xf) * img.h - y) <= 端 for L in 線):
                continue
            if 枠線上 and 枠線上(x, y):   # D-249: 除いた解答欄の枠線
                continue
            n += 1
            xs.append(x)
            ys.append(y)
    範囲 = [round(min(xs) / img.w, 3), round(min(ys) / img.h, 3), round(max(xs) / img.w, 3), round(max(ys) / img.h, 3)] if n else None
    return n, 範囲


右の外も見る = True   # D-109（㉘）。--試す では False にして、直しを外すと落ちることを見る
右の外の限り = 0.93   # 用紙の大きな枠の右の線・スキャンの端より左だけ見る（ページ割合）
続きの間 = 0.012     # 切り抜きの右の端から続く筆跡とみなす空きの上限（ページ割合・約 7pt。手書きの字の間・英語の語の間より少し広い）
得点欄の中も右の外 = True   # D-349（稽古 ③ の仕込み S2）
右の外の幅 = 0.08     # 枠の右の外を見る幅の上限（ページ割合・約 48pt）。その前にほかの欄・用紙の欄（得点欄など）があればその手前まで


def 枠の右の外の筆跡(img: 灰色, 下: dict, e: dict, 行たち: list, 端=8):
    """欄の枠の右の外（行の切り抜きの右の端から、ほかの欄・用紙の欄の手前か 右の外の幅 まで）で、行の高さ（上下の罫線の間）にある黒い画素の数と範囲。
    枠が狭いと行の終わりの字が切り抜きの外に出て読み落とすが、切り抜きの外の筆跡は枠の中しか見ないので止まらなかった（名大英語特講の予行演習・D-109）。
    縦の線（用紙の枠の線・得点欄の線）は数えない: 行の高さの8割以上が黒い列。注記と欄の中の印刷の枠も数えない。"""
    枠 = e["枠"]
    a = 枠[2] + 0.01   # 行の切り抜きの右の端（行の枠）
    除く = [b for b in 欄の除く(下, e)]
    if 得点欄の中も右の外:   # D-349: 得点欄の上下の横の線は数えない（縦の線は列の決まりで外れる）
        除く += [[b[0] - 0.004, y - 0.004, b[2] + 0.004, y + 0.004] for u in 下.get("用紙の欄", []) if u.get("種類") == "得点欄" and u.get("ページ") == e["ページ"]
                for b in [u["枠"]] for y in (b[1], b[3])]
        除く += [[b[0] + 0.4 * (b[2] - b[0]), b[1] + 0.55 * (b[3] - b[1]), b[2] + 0.004, b[3] + 0.004] for u in 下.get("用紙の欄", [])
                if u.get("種類") == "得点欄" and u.get("ページ") == e["ページ"] for b in [u["枠"]]]   # 右下の印刷「／N点」
    n, xs, ys = 0, [], []
    for r in 行たち:
        top = min(線のy(r["上"], 枠[0]), 線のy(r["上"], 枠[2]))
        bot = max(線のy(r["下"], 枠[0]), 線のy(r["下"], 枠[2]))
        # 得点欄などは枠に食い込んでいることがある（左の端が枠の右の端より左）。右へ出ている箱は左の端の手前まで（食い込めば見る所はない）
        右 = min([a + 右の外の幅, 右の外の限り] + [b["枠"][0] for b in 下.get("用紙の欄", []) + 下["欄"]
                                  if b is not e and b.get("ページ") == e["ページ"] and b["枠"][2] > a and b["枠"][0] > (枠[0] + 枠[2]) / 2
                                  and b["枠"][1] < bot and b["枠"][3] > top
                                  and not (得点欄の中も右の外 and b.get("種類") == "得点欄")]) - 0.003   # D-349: 得点欄の中へ続く行の終わりの字も見る（枠の線は縦の線として数えない・離れた印刷は 続きの間 で切れる）
        x0, x1 = int(a * img.w), int(右 * img.w)
        # 切り抜きの右の端から続く筆跡だけ数える（行の終わりの字が端をまたぐ・すぐ外に続く）。端から離れて始まる黒（隣の欄の「(b)」などの
        # 印刷・得点欄の「／10点」）は数えない: 最初の黒が端から 続きの間 より右なら0、続く黒の間に 続きの間 より広い空きがあればそこまで
        最後 = x0
        for x in range(x0, x1, 2):
            if x - 最後 > 続きの間 * img.w:
                break
            xf = x / img.w
            y0, y1 = int(線のy(r["上"], xf) * img.h) + 端, int(線のy(r["下"], xf) * img.h) - 端
            if y1 <= y0 or x >= img.w:
                continue
            列 = [y for y in range(y0, y1) if img(x, y) < 128 and not any(b[0] <= xf <= b[2] and b[1] <= y / img.h <= b[3] for b in 除く)]
            if len(列) >= 0.5 * (y1 - y0):   # 縦の線（少し傾くと一部の行だけ黒い）
                continue
            if 列:
                最後 = x
            n += len(列)
            xs += [x] * len(列)
            ys += 列
    範囲 = [round(min(xs) / img.w, 3), round(min(ys) / img.h, 3), round(max(xs) / img.w, 3), round(max(ys) / img.h, 3)] if n else None
    return n, 範囲


左の外も見る = True   # D-346（稽古 ③ の仕込み S1）。--試す では False にして、直しを外すと印が出ないことを見る
左の外の限り = 0.05   # 用紙の大きな枠の左の線・スキャンの端より右だけ見る（ページ割合）


def 枠の左の外の筆跡(img: 灰色, 下: dict, e: dict, 行たち: list, 端=8):
    """欄の枠の左の外（行の切り抜きの左の端から、ほかの欄・用紙の欄の手前か 右の外の幅 まで左へ）で、行の高さにある黒い画素の数と範囲（D-346）。
    書き出しが枠の左の外に出た行の頭の字（稽古 ③ の S1）は、切り抜きの外の筆跡（枠の中しか見ない）でも 枠の右の外 でも拾えず、文頭の語が抜けて確定しうる。
    枠の右の外の筆跡 と同じ決まり: 切り抜きの左の端から 続きの間 より離れて始まる黒（小問番号の印刷など）は数えない・縦の線は数えない。"""
    枠 = e["枠"]
    a = 枠[0] - 0.01
    除く = [b for b in 欄の除く(下, e)]
    n, xs, ys = 0, [], []
    for r in 行たち:
        top = min(線のy(r["上"], 枠[0]), 線のy(r["上"], 枠[2]))
        bot = max(線のy(r["下"], 枠[0]), 線のy(r["下"], 枠[2]))
        左 = max([a - 右の外の幅, 左の外の限り] + [b["枠"][2] for b in 下.get("用紙の欄", []) + 下["欄"]
                                  if b is not e and b.get("ページ") == e["ページ"] and b["枠"][0] < a and b["枠"][2] < (枠[0] + 枠[2]) / 2
                                  and b["枠"][1] < bot and b["枠"][3] > top]) + 0.003
        x0, x1 = int(a * img.w), int(左 * img.w)
        最後 = x0
        for x in range(x0, x1, -2):
            if 最後 - x > 続きの間 * img.w:
                break
            xf = x / img.w
            y0, y1 = int(線のy(r["上"], xf) * img.h) + 端, int(線のy(r["下"], xf) * img.h) - 端
            if y1 <= y0 or x < 0:
                continue
            列 = [y for y in range(y0, y1) if img(x, y) < 128 and not any(b[0] <= xf <= b[2] and b[1] <= y / img.h <= b[3] for b in 除く)]
            if len(列) >= 0.5 * (y1 - y0):
                continue
            if 列:
                最後 = x
            n += len(列)
            xs += [x] * len(列)
            ys += 列
    範囲 = [round(min(xs) / img.w, 3), round(min(ys) / img.h, 3), round(max(xs) / img.w, 3), round(max(ys) / img.h, 3)] if n else None
    return n, 範囲


下の書き足しも見る = True   # 2026-11-26_英語3講座 の不具合メモ 2。--試す では False にして、直しを外すと落ちることを見る
マス目の短い行も見る = True   # D-199（名大英語A の I の4・20＋5 マス）。--試す では False にして、直しを外すと止まることを見る
下の小さな続きも見る = True   # D-199（名大英語A の II の5）。--試す では False にして、直しを外すと止まることを見る
小さな続きの高さ = 0.4   # 罫線の間隔に対する割合。最後の罫線のすぐ下の小さな続きの字（「つづける」で 0.45）。字の尾・点は 0.2 以下（D-199 で 81 答案を測った）
小さな続きの筆跡 = 200   # 黒い画素（横は1つおき）。続きの4字で 411。字の尾は 105 以下（同じ）
谷の下限 = 2           # 横の投影（横は1つおき）でこれ以下の画素の高さは行の間（谷）とみなす。行の端には 1〜2 の雑音がある
谷の幅 = 0.06          # 罫線の間隔に対する割合。これより狭い谷は字の中の隙間としてつなぐ（行の間の谷は答案02 で 0.13〜0.19）
行の高さの下限 = 0.3   # 罫線の間隔に対する割合。これより低い塊（字の尾・点）は近い塊につなぐ（短い1語の行でも 0.5 ほど）
線の割合 = 0.3        # 横の投影の1行で、見た画素のこの割合より多く黒ければ横の線（手書きの行は 1 割ほど）


def _塊に分ける(投影: list, P: float) -> list:
    """横の投影を、谷（谷の下限 以下）で筆跡の塊 [始め, 終わり, 筆跡] に分ける。谷の幅 より狭い谷はつなぐ。"""
    塊 = []
    for i, n in enumerate(投影):
        if n > 谷の下限:
            if 塊 and i - 塊[-1][1] - 1 < 谷の幅 * P:
                塊[-1][1] = i
                塊[-1][2] += n
            else:
                塊.append([i, i, n])
    return 塊


def _下の投影(img: 灰色, 枠, 最後, y1, 除く=(), 端=8, 縁=8, 線で打ち切る=False):
    """最後の罫線の下（罫線そのものの 端 px は除く）から y1（画素）まで、最後の罫線の傾きに沿った横の投影（横は1つおき）。
    返すのは (投影, y0, 横の線があったか)。線で打ち切る: 横の線（線の割合 以上）の行で止める（そこから下はほかの所）。"""
    W, H = img.w, img.h
    x0, x1 = int(枠[0] * W) + 縁, int(枠[2] * W) - 縁
    xm = (枠[0] + 枠[2]) / 2
    y0 = int(線のy(最後, xm) * H) + 端
    R = [(b[0] * W, b[1] * H, b[2] * W, b[3] * H) for b in 除く]
    ずれ = {x: int(round((線のy(最後, x / W) - 線のy(最後, xm)) * H)) for x in range(x0, x1, 2)}
    投影, 線あり = [], False
    for y in range(y0, y1):
        n = 0
        for x in range(x0, x1, 2):
            yy = y + ずれ[x]
            if 0 <= yy < H and img(x, yy) < 128 and not any(r[0] <= x <= r[2] and r[1] <= yy <= r[3] for r in R):
                n += 1
        if n >= 線の割合 * max(1, len(ずれ)):
            線あり = True
            if 線で打ち切る:
                break
        投影.append(n)
    return 投影, y0, 線あり


def 下の書き足しの行(img: 灰色, 枠, 最後, pitch, 除く=(), 端=8, 縁=8):
    """最後の罫線の下に、罫線なしで2行以上書き足した字（精読Ⅱ の答案・2026-11-26_英語3講座 の不具合メモ 2）を、
    筆跡の横の投影（最後の罫線の傾きに沿って数える）の谷で行に分ける。行の間が詰まっていて罫線の間隔の帯の境をまたぐので、
    帯を繰り返すのでなく、筆跡の塊ごとに1行にする。1行目の上は最後の罫線、行の境は谷の真ん中、最後の行の下は筆跡の終わりの少し下
    （傾きは最後の罫線と同じ）。返すのは行の (上, 下) の並び。
    次のときは None（今までどおり罫線の間隔ぶんの帯で1行だけ見る・今までの答案の行は変えない）:
    下に意味のある塊が1つ以下で、その塊が帯（と切り抜きの下の余白）に収まる。きれいに分けられない（間隔の1.6倍を越える塊がある）。
    下に横の線がある（マス目の短い行など・罫線のない書き足しではない）。"""
    W, H = img.w, img.h
    xm = (枠[0] + 枠[2]) / 2
    y1 = int(枠[3] * H) - 縁
    if y1 - (int(線のy(最後, xm) * H) + 端) < 4:
        return None
    投影, y0, 線あり = _下の投影(img, 枠, 最後, y1, 除く, 端, 縁)
    if 線あり:   # 下に横の線（マス目の短い行の線・印刷の線）がある: 罫線のない書き足しではない（今までどおり）
        return None
    P = pitch * H
    塊 = _塊に分ける(投影, P)
    # 低い塊（字の尾・点）は近い方の塊につなぐ。つなぐ先がなければ捨てる（捨てた筆跡は 確かめる の切り抜きの外が見る）
    変わった = True
    while 変わった and len(塊) > 1:
        変わった = False
        for k, c in enumerate(塊):
            if c[1] - c[0] + 1 >= 行の高さの下限 * P:
                continue
            前 = c[0] - 塊[k - 1][1] if k > 0 else None
            後 = 塊[k + 1][0] - c[1] if k + 1 < len(塊) else None
            j = k - 1 if 後 is None or (前 is not None and 前 <= 後) else k + 1
            a, b = sorted((k, j))
            塊[a:b + 1] = [[塊[a][0], 塊[b][1], 塊[a][2] + 塊[b][2]]]
            変わった = True
            break
    塊 = [c for c in 塊 if c[1] - c[0] + 1 >= 行の高さの下限 * P and c[2] > 行の下半分の下限]
    if not 塊:
        return None
    if len(塊) == 1 and 塊[0][1] <= P * (1 + 0.12) - 端:   # 1行で、帯と切り抜きの下の余白に収まる（今までどおり）
        return None
    if any(c[1] - c[0] + 1 > 1.6 * P for c in 塊):   # 谷のない高い塊は推測で割らない（今の止めに任せる）
        return None
    b = 最後[1]
    線 = lambda 画素: ((y0 + 画素) / H - b * xm, b)
    境 = [最後] + [線((塊[k][1] + 塊[k + 1][0]) / 2) for k in range(len(塊) - 1)] + [線(min(塊[-1][1] + 0.1 * P, y1 - y0 + 縁 - 1))]
    return list(zip(境, 境[1:]))


上の書き足しも見る = True   # D-285（C6 ②・C1 の数1）。--試す では False にして、直しを外すと上の書き足しが1行になり印も出ないことを見る
上の外の幅 = 0.04         # ページ割合（約 34pt・手書きの1行ほど）。印「最初の罫線の上」が枠の上の外を見る幅（上にほかの欄があればその下の縁まで）
上の谷の割合 = 0.1        # 上の書き足しは行の間が詰まり、字の尾と頭が重なって谷が 0 にならない（C1: 山 133・101 の間の谷 5）。山のこの割合以下を谷とみる


def _上の投影(img: 灰色, 枠, 線, ya: int, yb: int, 除く=(), 縁=8):
    """ya〜yb（画素・欄の真ん中での高さ）の横の投影。線（最初の罫線）の傾きに沿って数える（横は1つおき）。返すのは (投影, 横の線があったか)。"""
    W, H = img.w, img.h
    x0, x1 = int(枠[0] * W) + 縁, int(枠[2] * W) - 縁
    xm = (枠[0] + 枠[2]) / 2
    R = [(b[0] * W, b[1] * H, b[2] * W, b[3] * H) for b in 除く]
    ずれ = {x: int(round((線のy(線, x / W) - 線のy(線, xm)) * H)) for x in range(x0, x1, 2)}
    投影, 線あり = [], False
    for y in range(ya, yb):
        n = 0
        for x in range(x0, x1, 2):
            yy = y + ずれ[x]
            if 0 <= yy < H and img(x, yy) < 128 and not any(r[0] <= x <= r[2] and r[1] <= yy <= r[3] for r in R):
                n += 1
        if n >= 線の割合 * max(1, len(ずれ)):
            線あり = True
        投影.append(n)
    return 投影, 線あり


def _割合で塊(投影: list, P: float) -> list:
    """山の 上の谷の割合 以下を谷とみて塊 [始め, 終わり, 画素] に分け、塊の上下を薄い字の頭と尾まで広げる（となりとは間のいちばん低い所で分ける）。"""
    t = max(谷の下限, 上の谷の割合 * max(投影 or [0]))
    塊 = []
    for i, n in enumerate(投影):
        if n > t:
            if 塊 and i - 塊[-1][1] - 1 < 谷の幅 * P:
                塊[-1][1] = i
                塊[-1][2] += n
            else:
                塊.append([i, i, n])
    for k, c in enumerate(塊):
        上限 = 0 if k == 0 else min(range(塊[k - 1][1], c[0] + 1), key=lambda i: 投影[i])
        下限 = len(投影) - 1 if k + 1 == len(塊) else min(range(c[1], 塊[k + 1][0] + 1), key=lambda i: 投影[i])
        while c[0] > 上限 and 投影[c[0] - 1] > 谷の下限:
            c[0] -= 1
        while c[1] < 下限 and 投影[c[1] + 1] > 谷の下限:
            c[1] += 1
    return [c for c in 塊 if c[1] - c[0] + 1 >= 行の高さの下限 * P and c[2] > 行の下半分の下限]


def 上の書き足しの行(img: 灰色, 枠, 最初, pitch, 除く=(), 端=8, 縁=8):
    """最初の罫線の上に、罫線なしで2行以上書き足した字（通し稽古 名大英語 答案02 の 2-4・C1 の数1・D-285）を、枠の上の縁から最初の罫線までの
    横の投影（最初の罫線の傾きに沿う）の谷で行に分ける（下の書き足しの行 の上向き）。返すのは行の (上, 下) の並び。
    効くのは、枠を字の上まで広げた欄だけ（手順書 02 の A-3）。次のときは None（今までどおり 上の外 の帯1つ）:
    意味のある塊が1つ以下・間隔の1.6倍を越える塊がある・枠の上の縁と最初の罫線の間に横の線（用紙の枠線・印刷の線）がある。"""
    W, H = img.w, img.h
    xm = (枠[0] + 枠[2]) / 2
    ya, yb = int(枠[1] * H) + 縁, int(線のy(最初, xm) * H) - 端
    if yb - ya < 4:
        return None
    投影, 線あり = _上の投影(img, 枠, 最初, ya, yb, 除く, 縁)
    if 線あり:
        return None
    P = pitch * H
    塊 = _割合で塊(投影, P)
    if len(塊) < 2 or any(c[1] - c[0] + 1 > 1.6 * P for c in 塊):
        return None
    b = 最初[1]
    線 = lambda 画素: ((ya + 画素) / H - b * xm, b)
    頭 = 塊[0][0]
    while 頭 > 0 and 投影[頭 - 1] > 谷の下限:   # 帯の上は字の薄い頭まで（谷の割合で切った塊の外）
        頭 -= 1
    境 = [線(max(0, 頭 - 0.1 * P))] + [線((塊[k][1] + 塊[k + 1][0]) / 2) for k in range(len(塊) - 1)] + [最初]
    return list(zip(境, 境[1:]))


def 最初の罫線の上の行の数(img: 灰色, 下: dict, e: dict, 端=8, 縁=8):
    """上のほかの欄・用紙の欄の下の縁（なければ枠の上 上の外の幅）から最初の罫線までを1つの投影にし、谷で行の塊に分ける（枠の上の縁で切らない）。
    印刷の横の線（箱の上の辺など）があれば、その線の下から数え直す。返すのは (塊の数, 塊の上から最後から2つ目の下までの範囲 か None)。"""
    枠 = e["枠"]
    線 = 罫線を探す(img, 枠, 短い線=bool(e.get("マス目")), 右から=印刷の右(e), 除く=欄の除く(下, e))
    if len(線) < 2:
        return 0, None
    pitch = sorted(b[0] - a[0] for a, b in zip(線, 線[1:]))[(len(線) - 1) // 2]
    W, H = img.w, img.h
    P = pitch * H
    xm = (枠[0] + 枠[2]) / 2
    ほか = [b["枠"] for b in 下.get("用紙の欄", []) + 下["欄"]
          if b is not e and b.get("ページ") == e["ページ"] and b["枠"][0] < 枠[2] and b["枠"][2] > 枠[0] and b["枠"][3] <= 枠[1] + 0.003]
    限り = max([枠[1] - 上の外の幅, 0.03] + [b[3] for b in ほか])
    ya, yb = int(限り * H) + 2, int(線のy(線[0], xm) * H) - 端
    if yb - ya < 4:
        return 0, None
    除 = 欄の除く(下, e) + [u["枠"] for u in 下.get("用紙の欄", []) if u.get("ページ") == e["ページ"]]
    投影, 線あり = _上の投影(img, 枠, 線[0], ya, yb, 除, 縁)
    if 線あり:
        n線 = 線の割合 * max(1, len(range(int(枠[0] * W) + 縁, int(枠[2] * W) - 縁, 2)))
        i = max(i for i, v in enumerate(投影) if v >= n線) + 4
        ya, 投影 = ya + i, 投影[i:]
        if len(投影) < 4 or any(v >= n線 for v in 投影):
            return 0, None
    塊 = _割合で塊(投影, P)
    if len(塊) < 2:
        return len(塊), None
    return len(塊), [round((ya + 塊[0][0]) / H, 4), round((ya + 塊[-2][1]) / H, 4)]


def 最初の罫線の上の印(img: 灰色, 下: dict, e: dict, 行: list):
    """確かめる の印「最初の罫線の上」を出すなら (塊の数, 範囲)、出さないなら None。行の位置の帯で、最初の罫線より上の帯が塊の数だけあれば
    （枠を広げて 行 をやり直した・帯を直した）出さない（解ける印）。"""
    n, r = 最初の罫線の上の行の数(img, 下, e)
    if not r:
        return None
    線 = 罫線を探す(img, e["枠"], 短い線=bool(e.get("マス目")), 右から=印刷の右(e), 除く=欄の除く(下, e))
    xm = (e["枠"][0] + e["枠"][2]) / 2
    上の帯 = [q for q in 行 if 線のy(q["下"], xm) <= 線のy(線[0], xm) + 0.003]
    return None if len(上の帯) >= n else (n, r)


下の外も見る = True   # D-170。--試す では False にして、直しを外すと止まらないことを見る
下の外の幅 = 0.06     # 枠の下の外を見る幅の上限（ページ割合・約 50pt・手書きの行で1〜2行）。その前にほかの欄・用紙の欄があればその手前まで


def 枠の下の外の筆跡(img: 灰色, 下: dict, e: dict, 端=8):
    """罫線2本以上の欄で、枠の下の縁より外へ続く「行の形の筆跡」（読み取りの AI が枠を最後の罫線までで取り、
    その下に書いた行を読み落とす・2026-11-26_英語3講座 の不具合メモ 2 の続き・D-170）。黒い画素の数と範囲（ページ割合）を返す。
    最後の罫線から、枠の下の外（下の外の幅 か、下にあるほかの欄・用紙の欄の手前まで）まで横の投影を取り、塊（行の形）に分ける。
    数えるのは、高さが間隔の 行の高さの下限 倍以上の塊の、枠の下の縁より下で、しかも最後の罫線から間隔の半分より下の筆跡だけ
    （最後の行の字の尾 g・y・f は最後の罫線のすぐ下にしか出ない・了承済みの答案で2か所あった）。横の線の行で打ち切る（その下はほかの所）。
    スキャンは白黒の2値で印刷と筆跡を色で分けられないので、形（行の高さの塊）と場所で絞る。上と左の外は印刷の問題文が近く、見ない。"""
    枠 = e["枠"]
    線 = 罫線を探す(img, 枠, 短い線=bool(e.get("マス目")), 右から=印刷の右(e), 除く=欄の除く(下, e))
    if len(線) < 2:
        return 0, None
    間 = list(zip(線, 線[1:]))
    pitch = sorted(b[0] - a[0] for a, b in 間)[len(間) // 2]   # 行を求める と同じ
    W, H = img.w, img.h
    P = pitch * H
    ほか = [b["枠"] for b in 下.get("用紙の欄", []) + 下["欄"]
          if b is not e and b.get("ページ") == e["ページ"] and b["枠"][0] < 枠[2] and b["枠"][2] > 枠[0] and b["枠"][1] >= 枠[3] - 0.003]
    限り = min([枠[3] + 下の外の幅, 0.97] + [b[1] for b in ほか] + ([足(img)[1]] if 足(img) else []))   # 用紙の下の印刷の手前まで（D-228）
    投影, y0, _ = _下の投影(img, 枠, 線[-1], int(限り * H) - 2, 欄の除く(下, e), 端, 線で打ち切る=True)
    下端 = int(枠[3] * H) - y0
    始め = max(下端 + 1, int(0.5 * P) - 端)
    n, ys = 0, []
    for c in _塊に分ける(投影, P):
        if c[1] - c[0] + 1 < 行の高さの下限 * P or c[2] <= 行の下半分の下限 or c[1] <= 下端 + 0.003 * H:
            continue
        for i in range(max(c[0], 始め), c[1] + 1):
            if 投影[i]:
                n += 投影[i]
                ys.append(i)
    if n <= 外の筆跡の下限:
        return n, None
    return n, [round(枠[0], 3), round((y0 + min(ys)) / H, 3), round(枠[2], 3), round((y0 + max(ys)) / H, 3)]


罫線の下の続きも見る = True   # D-226（名大SecondA 2023 の 2-5・3-5）。--試す では False にして、直しを外すと行にならず・印も出ないことを見る
離れた筆跡の下限 = 60        # 本物の罫線の欄 632 のうち 60 を超えるのは 16（ほとんどが印刷の「( words)」など）・名大SecondA の2字は 99。 最後の罫線のすぐ下で、罫線の上の字とつながらない筆跡の画素。これより多ければ印「罫線の下の筆跡」


def 罫線の下の離れた筆跡(img: 灰色, 枠, 最後, pitch, 除く=(), 限り=None) -> tuple[int, int | None]:
    """最後の罫線のすぐ下（罫線の間隔ぶん・限り まで）の筆跡のうち、罫線の上の字とつながらない塊（字の尾でない物）の画素の数と、その下の端 y（画素）。
    点（高さが間隔の 0.1 倍より低い塊）と、帯の下の端に届く塊の下の続き（次の印刷）は数えない。"""
    W, H = img.w, img.h
    x0, x1 = int(枠[0] * W) + 8, int(枠[2] * W) - 8
    P = pitch * H
    線y = lambda x: int(round(線のy(最後, x / W) * H))
    下 = min(H - 1, int(線y((x0 + x1) // 2) + P), *([int(限り * H) - 2] if 限り else []))
    R = [(b[0] * W, b[1] * H, b[2] * W, b[3] * H) for b in 除く]
    黒い = {(x, y) for x in range(x0, x1) for y in range(線y(x) + 5, 下 + 1)
           if img(x, y) < 128 and not any(r[0] <= x <= r[2] and r[1] <= y <= r[3] for r in R)}
    n, 底 = 0, None
    while 黒い:
        待 = [黒い.pop()]
        塊 = list(待)
        while 待:
            x, y = 待.pop()
            for q in ((x + dx, y + dy) for dx in (-2, -1, 0, 1, 2) for dy in (-2, -1, 0, 1, 2)):
                if q in 黒い:
                    黒い.discard(q)
                    塊.append(q)
                    待.append(q)
        上端, 下端 = min(y for _, y in 塊), max(y for _, y in 塊)
        if 下端 - 上端 + 1 < 0.1 * P or (max(x for x, _ in 塊) - min(x for x, _ in 塊) > 0.5 * (x1 - x0)):   # 点・横の線
            continue
        尾 = any(y <= 線y(x) + 7 and any(img(x + dx, 線y(x) - dy) < 128 for dx in range(-4, 5) for dy in (8, 10, 12) if 0 <= x + dx < W) for x, y in 塊)
        if not 尾:
            n += len(塊)
            底 = max(底 or 0, 下端)
    return n, 底


def 下の小さな続き(img: 灰色, 枠, 最後, pitch, 除く=(), 端=8, 縁=8) -> bool:
    """最後の罫線のすぐ下に、小さく（帯の上半分に収まる大きさで）書き足した続きの字（名大英語A 2023 の II の5・D-199）。
    帯の下半分の筆跡で決める今の決まりでは行にならない。最後の罫線から帯の下（枠の下まで）の横の投影の塊に、
    高さが間隔の 小さな続きの高さ 倍以上で、筆跡が 小さな続きの筆跡 より多い物があれば行にする（字の尾・点はどちらにも届かない）。"""
    H = img.h
    xm = (枠[0] + 枠[2]) / 2
    y1 = min(int(枠[3] * H) - 縁, int((線のy(最後, xm) + pitch) * H))
    if y1 - (int(線のy(最後, xm) * H) + 端) < 4:
        return False
    投影, _, 線あり = _下の投影(img, 枠, 最後, y1, 除く, 端, 縁)
    if 線あり:
        return False
    P = pitch * H
    return any(c[1] - c[0] + 1 >= 小さな続きの高さ * P and c[2] > 小さな続きの筆跡 for c in _塊に分ける(投影, P))


小さい2行も分ける = True   # B1 案3（D-305）: 罫線2本の間に半分ほどの高さの字が2行あれば、谷で2行に分けて印（分けた欄には必ず印）
小2_端 = 3              # 罫線のすぐ近く（画素）は数えない
小2_小さい = 0.55       # 塊の高さが帯の高さのこの割合以下なら「小さい」
小2_上の端 = 0.03       # 上の塊が帯の上の端からこれより近くで始まれば、上の行の字の尾（2行にしない）
小2_上の広がり = 0.4    # 上の塊が欄の幅のこの割合より狭ければ 2 行にしない（字の尾・点・挿入の印）
小2_下の広がり = 0.15
小2_谷の幅 = 0.04       # 帯の高さに対する割合。2つの塊の間の谷がこれより狭ければ1行
小2_塊の高さ = 0.12     # 帯の高さに対する割合。これより低い塊（字の尾・点・下線の切れ端）は数えない


def _小2_広がり(img: 灰色, 枠, ya, c, 升=20) -> float:
    """塊（投影の [始め, 終わり]）の高さの中で、黒が1つでもある 升 画素の列の割合（欄の縁 8 画素を除く）。"""
    W = img.w
    x0, x1 = int(枠[0] * W) + 8, int(枠[2] * W) - 8
    cols = set()
    for y in range(ya + c[0], ya + c[1] + 1):
        for x in range(x0, x1, 2):
            if img(x, y) < 128:
                cols.add(x // 升)
    return len(cols) / max(1, (x1 - x0) // 升)


def _小2_塊に分ける(投影, P) -> list:
    """山の 1 割（と 谷の下限）より上を塊にし、小2_谷の幅 より狭い谷はつなぐ。小2_塊の高さ より低い・画素が 行の下半分の下限 以下の塊は数えない。"""
    t = max(谷の下限, 0.1 * max(投影 or [0]))
    塊 = []
    for i, n in enumerate(投影):
        if n > t:
            if 塊 and i - 塊[-1][1] - 1 < 小2_谷の幅 * P:
                塊[-1][1] = i
                塊[-1][2] += n
            else:
                塊.append([i, i, n])
    return [c for c in 塊 if c[1] - c[0] + 1 >= 小2_塊の高さ * P and c[2] > 行の下半分の下限]


def 小さい2行(img: 灰色, 枠, 上, 下, 除く=()) -> float | None:
    """B1 案3: 帯（上・下の罫線）の中の筆跡の横の投影を谷で塊に分け、意味のある塊がちょうど2つで、どちらも帯の高さの 小2_小さい 以下なら、
    2つの間の谷の高さ（ページ割合・欄の真ん中で）。ほかは None。"""
    H = img.h
    xm = (枠[0] + 枠[2]) / 2
    ya, yb = int(線のy(上, xm) * H) + 小2_端, int(線のy(下, xm) * H) - 小2_端
    if yb - ya < 10:
        return None
    投影, 線あり = _上の投影(img, 枠, 上, ya, yb, 除く)
    if 線あり:
        return None
    P = (yb - ya) + 2 * 小2_端
    塊 = _小2_塊に分ける(投影, P)
    if len(塊) != 2 or any(c[1] - c[0] + 1 > 小2_小さい * P for c in 塊) or 塊[1][0] - 塊[0][1] - 1 < 小2_谷の幅 * P:
        return None
    if 塊[0][0] < 小2_上の端 * P or _小2_広がり(img, 枠, ya, 塊[0]) < 小2_上の広がり or _小2_広がり(img, 枠, ya, 塊[1]) < 小2_下の広がり:
        return None
    谷 = min(range(塊[0][1], 塊[1][0] + 1), key=lambda i: 投影[i])
    return (ya + 谷) / H


def 行を求める(img: 灰色, 枠, 除く=(), 短い線=False, 右から=None, 下の続き=False) -> dict:
    """罫線と筆跡だけから行を求める。最後の罫線の下（最初の罫線の上）に罫線の間隔ぶんの筆跡があれば1行足す。
    最後の罫線の下に罫線なしで2行以上書き足してあれば、筆跡の横の投影で行に分ける（下の書き足しの行・2026-11-26_英語3講座 の不具合メモ 2）。
    罫線が1本だけの欄（英語の空所・英作文の下線・A-2）は、枠の上端から罫線までを1行にする（上の線は罫線と同じ傾き）。
    罫線が2本以上の欄は、間（足す行も）の下半分の筆跡で決める（短い行も行にし、上の行のはみ出しだけの間は行にしない・D-067）。
    除く: 生徒の注記の枠と欄の中の印刷の枠（行の筆跡に数えない・D-067・不具合メモ 2）。短い線: マス目の欄。"""
    足枠 = 足(img)
    if 足枠 and 枠[3] > 足枠[1]:   # 枠が用紙の下の印刷（D-228）にかかる: 印刷を筆跡に数えず、枠も印刷の手前で終わる物として見る
        除く = list(除く) + [足枠]
        枠 = [枠[0], 枠[1], 枠[2], max(枠[1] + 0.005, 足枠[1])]
    線 = 罫線を探す(img, 枠, 短い線=短い線, 右から=右から, 除く=除く)
    T = 薄い字のしきい(img, 枠) if 薄い字も読む and not 短い線 else None   # B1 案4（D-304）
    墨 = 濃くした灰色(img, T) if T else img
    間 = list(zip(線, 線[1:]))
    if len(線) == 1:
        a, b = 線[0]
        上 = (枠[1] - b * (枠[0] + 枠[2]) / 2, b)   # 枠の上端（欄の中ほどで）を通り、罫線と平行
        行 = [g for g in [(上, 線[0])] if 筆跡(墨, 枠, *g, 除く=除く) > 一本の筆跡の下限]   # 空所の1語（2字の語など）は筆跡が少ない
        # 罫線の下へ続けて書いた字（1本の下線の欄の英文・和訳の書き足し・A-12 予行演習・D-097）: 枠を罫線の下まで広げたときだけ、
        # 罫線の下に同じ高さの行を1つ足す（罫線2本以上の欄の「下の外」と同じ。ふつうの枠は罫線のすぐ下で終わるので足さない）
        下の外 = (線[0], (線[0][0] + (線[0][0] - 上[0]), b))
        if 行 and 線のy(下の外[1], 0.5) <= 枠[3] + 0.01 and 筆跡(墨, 枠, *下の外, 除く=除く, 下半分=True) > 行の下半分の下限:
            行.append(下の外)
    else:
        破線 = 破線の縦線(img, 枠, 線) if 短い線 and マス目の短い行も見る else frozenset()
        縦 = 短い線 and マス目の短い行も見る   # マス目の欄: 空のマスの縦の線を筆跡に数えない（D-199）
        行 = [g for g in 間 if 筆跡(墨, 枠, *g, 除く=除く, 下半分=True, 縦線を除く=縦, 破線=破線) > 行の下半分の下限]
    if len(線) >= 2:
        pitch = sorted(b[0] - a[0] for a, b in 間)[len(間) // 2]
        下の外 = (線[-1], (線[-1][0] + pitch, 線[-1][1]))
        上の外 = ((線[0][0] - pitch, 線[0][1]), 線[0])
        書き足し = 下の書き足しの行(墨, 枠, 線[-1], pitch, 除く) if 下の書き足しも見る and not 短い線 else None   # マス目の欄は今までどおり
        上書き = 上の書き足しの行(墨, 枠, 線[0], pitch, 除く) if 上の書き足しも見る and not 短い線 else None   # D-285: 枠を上の字の上まで広げた欄だけで効く
        for g in ((上の外,) if 上書き is None else ()) + ((下の外,) if 書き足し is None else ()):   # 足す行は欄の枠の中だけ（枠の外の印刷や記名欄の字を行にしない）
            中 = 線のy(g[0], 0.5) >= 枠[1] - 0.01 and 線のy(g[1], 0.5) <= 枠[3] + 0.01
            if g is 上の外 and 枠の線を除く and not 中:
                # D-249: 上の行の帯の下半分（筆跡を数える所）が枠の中なら見る。前は解答欄の枠線（1.4 間隔上など）が 1 行目の上の線になり、
                # 枠の上を最初の罫線のすぐ上に取った欄でも 1 行目が行になった（予行演習_ハイレベル国公立大英語03 の 1-問1）
                中 = (線のy(g[0], 0.5) + 線のy(g[1], 0.5)) / 2 >= 枠[1] - 0.01 and 線のy(g[1], 0.5) <= 枠[3] + 0.01
            h = g
            if g is 上の外 and 枠の線を除く and 線のy(g[0], 0.5) < 枠[1]:
                # D-249: 枠の上にはみ出す分（枠の上の矢印や設問の印刷）は数えない。枠の中だけで下半分を見る
                h = ((枠[1] - g[1][1] * 0.5, g[1][1]), g[1])
            if 中 and (筆跡(墨, 枠, *h, 除く=除く, 下半分=True, 縦線を除く=縦, 破線=破線) > 行の下半分の下限
                      or (g is 下の外 and 下の小さな続きも見る and not 短い線 and 下の小さな続き(墨, 枠, 線[-1], pitch, 除く))):
                行.append(g)
        行 += 書き足し or []
        行 += 上書き or []
        if 下の続き and 罫線の下の続きも見る and not any(g[0] == 線[-1] for g in 行):
            # 読み取りの AI が画像で「最後の罫線のすぐ下の小さな書き足し」と見た欄（欄の 罫線の下の続き・D-226）だけ、筆跡があれば1行足す。行の下は筆跡の終わり
            n, 底 = 罫線の下の離れた筆跡(墨, 枠, 線[-1], pitch, 除く)
            if n > 離れた筆跡の下限:
                xm = (枠[0] + 枠[2]) / 2
                行.append((線[-1], (min(底 / img.h + 0.1 * pitch, 線のy(線[-1], xm) + pitch) - 線[-1][1] * xm, 線[-1][1])))
        行.sort(key=lambda g: g[0][0])
    分けた = []
    if 小さい2行も分ける and len(線) >= 2 and not 短い線:   # B1 案3（D-305）: 上下とも罫線の帯だけ
        新 = []
        xm = (枠[0] + 枠[2]) / 2
        for g in 行:
            y = 小さい2行(img, 枠, g[0], g[1], 除く) if (g[0] in 線 and g[1] in 線) else None
            if y is None:
                新.append(g)
            else:
                m = (y - g[0][1] * xm, g[0][1])
                分けた.append(len(新) + 1)
                新 += [(g[0], m), (m, g[1])]
        行 = 新
    if 足枠:   # 足した行の帯が用紙の下の印刷へ入らないように、印刷の手前で終わらせる（下線が印刷の下に引かれた・浜医A 2023 の大問3）
        xm = (枠[0] + 枠[2]) / 2
        行 = [(u, (足枠[1] - d[1] * xm, d[1])) if 線のy(d, xm) > 足枠[1] > 線のy(u, xm) else (u, d) for u, d in 行]
    rd = lambda r: [round(r[0], 5), round(r[1], 5)]
    return {"罫線の数": len(線), "筆跡のある行数": len(行), "行": [{"上": rd(a), "下": rd(b)} for a, b in 行],
            "欄の筆跡": 筆跡(墨, 枠, (枠[1], 0), (枠[3], 0), 端=0), **({"薄い字のしきい": T} if T else {}),
            **({"小さい2行": 分けた} if 分けた else {})}


# ---------- 印刷の英文に書き込んだカッコの欄（長文読解・今週の不具合メモ 10・A-11） ----------
カッコの字 = "()[]<>"
_読めない印 = re.compile(r"[\[［]\s*(?:[^\[\]［］\n]{0,6}(?:読め|読み取れ|判読|不明)[^\[\]［］\n]{0,6}|[?？]+)\s*[\]］]")


def カッコを除く(t: str) -> str:
    """カッコの欄の行から、生徒のカッコと読めない字の印を除き、空白を1つにそろえた物（＝印刷の英文の行のはず）。"""
    t = _読めない印.sub(" ", t)
    t = re.sub(r"[()\[\]<>]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return re.sub(r"\s+([,.;:!?])", r"\1", t)


def 印刷の行を求める(img: 灰色, 枠, 除く=(), page=None) -> dict:
    """罫線のない欄（カッコの欄・A-11）で、印刷の英文の1行を読み取りの1行にする。字の芯（印刷の字の上下）は、旗 カッコの行を字の並びで（D-249・今の形）なら
    行ごとの白黒の切れ目の数で探す（文字認識は日本語の行を除く・薄い短い行を補うのにだけ使う）。旗を切ると前の形: Mac の文字認識で探し、
    なければ濃さで探す（行ごとの黒の数がいちばん多い行の 35% 以上。数語だけの短い行は見落とす）。芯の間のすき間の真ん中までを1行の上下にする
    （カッコは字の上下に 1.5 倍ほどはみ出すので、帯は広く取る。書き込み位置の 行の絵 が上下の数画素を削っても、カッコの縦の線が残る）。"""
    x0, x1 = int(枠[0] * img.w), int(枠[2] * img.w)
    y0, y1 = int(枠[1] * img.h), int(枠[3] * img.h)
    R = [(b[0] * img.w, b[1] * img.h, b[2] * img.w, b[3] * img.h) for b in 除く]
    if カッコの行を字の並びで:   # D-249
        芯, 求め方, 端 = 字の並びで印刷の行(img, 枠, 除く, R, page)
        芯 = [[a - y0, b - y0] for a, b in 芯]
    else:
        端 = []
        芯 = 文字認識の芯(page, 枠, 除く, img) if page is not None else None
        求め方 = "文字認識"
        if 芯 is None:   # 文字認識がない（Mac 以外）: 濃さだけで探す。数語だけの短い行は見落として「行の数」で止まる
            芯, 求め方 = 濃さの芯(img, x0, x1, y0, y1, R), "濃さ"
    行 = []
    for k, (a, b) in enumerate(芯):
        h = b - a + 1
        上の間 = (a - 芯[k - 1][1]) / 2 if k > 0 else None
        下の間 = (芯[k + 1][0] - b) / 2 if k + 1 < len(芯) else None
        上の間 = 上の間 if 上の間 is not None else (下の間 if 下の間 is not None else 1.2 * h)
        下の間 = 下の間 if 下の間 is not None else 上の間
        top = max(0, a - 上の間 * 0.95) + y0
        bot = min(y1 - y0, b + 下の間 * 0.95) + y0
        行.append({"上": [round(top / img.h, 5), 0.0], "下": [round(bot / img.h, 5), 0.0]})
    out = {"罫線の数": 0, "筆跡のある行数": len(行), "行": 行, "カッコ": True, "行の求め方": 求め方,
           "欄の筆跡": 筆跡(img, 枠, (枠[1], 0), (枠[3], 0), 端=0)}
    if 端:
        out["枠の端にかかる印刷の行"] = 端
    return out


# ---------- D-249: カッコの欄の印刷の行を、字の並びで探す（2026-12-03_英語5講座 の不具合メモ 3） ----------
カッコの行を字の並びで = True   # --試す では False にして、直しを外すと 2 行にまたがる大きなカッコで行が落ちる・枠の差で変わることを見る
カッコで文字認識を使う = True   # --試す では False にして、文字認識のない所（Mac 以外）でも字の並びだけで探せることを見る
カッコの余白 = 0.03             # 枠の上下にこれだけ広げて測る（枠の 0.01 の差で結果が変わらないように。行に数えるのは芯の真ん中が枠の中の物だけ）


def _切れ目の数(img: 灰色, x0, x1, y0, y1, R) -> list:
    """行ごとの、白から黒へ変わる所の数（印刷の英文の字の行は 30〜100、カッコの縦の線だけの行は 10 まで）。R（除く）は白にして数える。"""
    bn = _二値(img, 128)
    W = img.w
    out = []
    for y in range(y0, y1):
        row = bytearray(bn[y * W + x0: y * W + x1])
        for r in R:
            if r[1] <= y <= r[3]:
                a, b = max(0, int(r[0]) - x0), min(len(row), int(r[2]) - x0 + 1)
                if a < b:
                    row[a:b] = bytes(b - a)
        out.append(bytes(row).count(b"\x00\x01") + (1 if row and row[0] else 0))
    return out


def 字の並びで印刷の行(img: 灰色, 枠, 除く, R, page=None):
    """カッコの欄の印刷の英文の行の芯 [上, 下]（ページの画素）・求め方・枠の端にかかる芯（ページ割合の [上, 下]）。
    欄の枠を上下に カッコの余白 だけ広げた所で、行ごとの切れ目の数が多い帯（いちばん多い行の 25% か 10 以上、またはまわりの 3 倍か 8 以上・5 行以上）を字の行の芯にする
    （カッコは縦の線なので、2行にまたがる大きなカッコでも切れ目は少ない。前の Mac の文字認識は、大きなカッコで2行を1行にし、枠の 0.01 の差で変わった）。
    数語だけの短い行は切れ目が少ないので、Mac の文字認識（同じ広げた所）で英字が2つ以上読めた塊が芯のない所にあり、そこに少しでも字の切れ目があれば足す。
    文字認識で日本語の多い芯（日本語 2 字以上・英字がその数以下）は除く（【 】の指示の行・和訳の欄の字・D-249）。
    行に数えるのは芯の真ん中が枠の中の物だけ。芯が枠の上下の端にかかれば返す（確かめる が止める・枠を行と行の間で取り直す）。"""
    W, H = img.w, img.h
    x0, x1 = int(枠[0] * W), int(枠[2] * W)
    Y0, Y1 = int(max(0, 枠[1] - カッコの余白) * H), int(min(1, 枠[3] + カッコの余白) * H)
    数 = _切れ目の数(img, x0, x1, Y0, Y1, R)
    芯 = []
    if 数 and max(数) > 0:
        T = max(10, 0.25 * max(数))
        # 数語だけの短い行（「… words). 【 】」の英文の側など・切れ目 15〜20）: まわり ±40 行の真ん中の値（カッコの線だけの行）の 3 倍か 8 以上も芯にする
        局 = [sorted(数[max(0, k - 40): k + 41])[len(数[max(0, k - 40): k + 41]) // 2] for k in range(len(数))]
        for k, n in enumerate(数):
            if n >= T or n >= max(8, 3 * 局[k]):
                if 芯 and k - 芯[-1][1] <= 3:
                    芯[-1][1] = k
                else:
                    芯.append([k, k])
        芯 = [c for c in 芯 if c[1] - c[0] + 1 >= 5]
    求め方 = "字の並び"
    塊 = 文字認識の塊(page, [枠[0], Y0 / H, 枠[2], Y1 / H], 除く) if page is not None else None
    if 塊:
        h = sorted(b - a + 1 for a, b in 芯)[len(芯) // 2] if 芯 else 15
        重なる = lambda c: [q for q in 塊 if c[0] - 0.6 * h <= q[0] <= c[1] + 0.6 * h]
        # 日本語の多い芯（【 】の指示の行・和訳の欄の字・行の間の日本語のメモ）は印刷の英文の行でない（英字が日本語の字の数以下）
        芯 = [c for c in 芯 if not (重なる(c) and sum(q[2] for q in 重なる(c)) >= 2 and sum(q[1] for q in 重なる(c)) <= sum(q[2] for q in 重なる(c)))]
        for m, 英, 日 in 塊:
            if 英 < 2 or any(c[0] - 0.6 * h <= m <= c[1] + 0.6 * h for c in 芯):
                continue
            近く = 数[max(0, m - 5): m + 6]
            if 近く and sum(近く) / len(近く) >= 3:   # 字のない所（カッコの線だけ・生徒の書き込みの切れ端）は足さない
                芯.append([max(0, m - h // 2), min(len(数) - 1, m + h // 2)])
                求め方 = "字の並び＋文字認識"
        芯.sort()
    y0, y1 = int(枠[1] * H), int(枠[3] * H)
    中 = [[a + Y0, b + Y0] for a, b in 芯 if y0 <= (a + b) / 2 + Y0 <= y1]
    端 = [[round((a + Y0) / H, 4), round((b + Y0) / H, 4)] for a, b in 芯 if a + Y0 < y0 < b + Y0 or a + Y0 < y1 < b + Y0]
    return 中, 求め方, 端


def 文字認識の芯(page, 枠, 除く, img) -> list | None:
    """印刷の英文の行ごとの字の芯 [上, 下]（枠の上からの画素・img の解像度）。Mac の文字認識で読んだ字のかたまりを、高さの真ん中の近い物どうしで1行にまとめる。
    除く（注記の枠）は白く塗ってから読む。文字認識がなければ None。"""
    import subprocess
    if not 文字認識がある():
        return None
    W, H = page.rect.width, page.rect.height
    pix = page.get_pixmap(dpi=DPI, clip=fitz.Rect(枠[0] * W, 枠[1] * H, 枠[2] * W, 枠[3] * H), colorspace=fitz.csGRAY)
    for b in 除く:
        ix0, iy0 = int((b[0] - 枠[0]) / (枠[2] - 枠[0]) * pix.width), int((b[1] - 枠[1]) / (枠[3] - 枠[1]) * pix.height)
        ix1, iy1 = int((b[2] - 枠[0]) / (枠[2] - 枠[0]) * pix.width) + 1, int((b[3] - 枠[1]) / (枠[3] - 枠[1]) * pix.height) + 1
        r = fitz.IRect(max(0, ix0), max(0, iy0), min(pix.width, ix1), min(pix.height, iy1))
        if not r.is_empty:
            # 切り出した画像の座標は切り出した所（pix.x, pix.y）から始まる。0 から数えた四角のままでは何も塗られない（今週の不具合メモ 14）
            pix.set_rect(r + (pix.x, pix.y, pix.x, pix.y), (255,))
    with tempfile.TemporaryDirectory() as t:
        p = Path(t) / "欄.png"
        pix.save(p)
        try:
            res = json.loads(subprocess.run([str(文字認識), str(p)], capture_output=True, text=True, check=True).stdout)
        except Exception:
            return None
    塊 = []
    for o in res:
        ys = [(c["y0"], c["y1"]) for c in o["chars"] if c["c"].isalnum()]
        if len(ys) < 2:   # カッコ1つ・点だけの読み（生徒の書き込みの切れ端）は行にしない
            continue
        ys.sort()
        a = sorted(y for y, _ in ys)[len(ys) // 2]
        b = sorted(y for _, y in ys)[len(ys) // 2]
        塊.append([a * pix.height, b * pix.height])
    塊.sort(key=lambda c: (c[0] + c[1]) / 2)
    行 = []
    for c in 塊:
        if 行 and abs((c[0] + c[1]) / 2 - (行[-1][0] + 行[-1][1]) / 2) < 0.5 * (行[-1][1] - 行[-1][0]):
            行[-1] = [min(行[-1][0], c[0]), max(行[-1][1], c[1])]
        else:
            行.append(list(c))
    return [[int(a), int(b)] for a, b in 行]   # img と同じ DPI で、枠の上からの画素


def 文字認識の塊(page, 枠, 除く) -> list | None:
    """Mac の文字認識で読んだ塊ごとの (高さの真ん中〈枠の上からの画素・DPI〉, 英字の数, 日本語の字の数)。除く（注記の枠）は白く塗る。
    字そのものは返さない（D-249: 印刷の英文の行か、日本語の行かを分けるだけに使う）。文字認識がなければ None。"""
    import subprocess
    if not 文字認識がある() or not カッコで文字認識を使う:
        return None
    W, H = page.rect.width, page.rect.height
    pix = page.get_pixmap(dpi=DPI, clip=fitz.Rect(枠[0] * W, 枠[1] * H, 枠[2] * W, 枠[3] * H), colorspace=fitz.csGRAY)
    for b in 除く:
        ix0, iy0 = int((b[0] - 枠[0]) / (枠[2] - 枠[0]) * pix.width), int((b[1] - 枠[1]) / (枠[3] - 枠[1]) * pix.height)
        ix1, iy1 = int((b[2] - 枠[0]) / (枠[2] - 枠[0]) * pix.width) + 1, int((b[3] - 枠[1]) / (枠[3] - 枠[1]) * pix.height) + 1
        r = fitz.IRect(max(0, ix0), max(0, iy0), min(pix.width, ix1), min(pix.height, iy1))
        if not r.is_empty:
            pix.set_rect(r + (pix.x, pix.y, pix.x, pix.y), (255,))
    with tempfile.TemporaryDirectory() as t:
        p = Path(t) / "欄.png"
        pix.save(p)
        try:
            res = json.loads(subprocess.run([str(文字認識), str(p)], capture_output=True, text=True, check=True).stdout)
        except Exception:
            return None
    out = []
    for o in res:
        cs = o.get("chars") or []
        if not cs:
            continue
        a = sorted(c["y0"] for c in cs)[len(cs) // 2]
        b = sorted(c["y1"] for c in cs)[len(cs) // 2]
        out.append((int((a + b) / 2 * pix.height), sum(1 for c in cs if c["c"].isascii() and c["c"].isalpha()),
                    sum(1 for c in cs if not c["c"].isascii() and c["c"].isalnum())))
    return out


def 濃さの芯(img: 灰色, x0, x1, y0, y1, R) -> list:
    数 = [sum(1 for x in range(x0, x1, 2) if img(x, y) < 128 and not any(r[0] <= x <= r[2] and r[1] <= y <= r[3] for r in R))
         for y in range(y0, y1)]
    芯 = []
    if 数 and max(数) > 0:
        下限 = 0.35 * max(数)
        for k, n in enumerate(数):
            if n >= 下限:
                if 芯 and k - 芯[-1][1] <= 3:
                    芯[-1][1] = k
                else:
                    芯.append([k, k])
        高さ = sorted(b - a + 1 for a, b in 芯)[len(芯) // 2]
        芯 = [c for c in 芯 if c[1] - c[0] + 1 >= 0.5 * 高さ]   # 生徒の長い横線などの細い帯は字の行にしない
    return 芯


def _英数(t: str) -> str:
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKC", t).lower())


I_を同じに = True   # D-323（2026-12-10 の案件の不具合メモ 4）。--試す では False にして、直しを外すと I と 1・| の読み違いで印が出ることを見る


def _一字のI(x: str, 認識: bool = False) -> str:
    """1字だけの語の I・1・l・|・｜・! を同じ語（i）にする（文字認識が印刷の I を 1 や縦線に読む・カッコに接した I も）。長い語の中の字は変えない。
    文字認識の側だけは、1字だけの - ・ー も I とみなす（行の頭の I を横棒に読む）。"""
    if I_を同じに and (re.fullmatch(r"[!]*[1lIi|｜丨!][!]*", x) or (認識 and x in ("-", "ー", "—"))):
        return "i"
    return x


def 語の食い違い(読み: str, 認識: str) -> list[str]:
    """読みの語のうち、文字認識の語の並びに対応する語がない物（語ごとに並べて照らす）。文字認識の雑音（カッコと重なった字の読み違い・
    余分な語）は見逃し、写し違い（old と new）・語の抜けを拾う。対応する語は字の半分以上が同じなら同じ語とみなす（us と JS・reach と reacp）。"""
    import difflib
    語 = lambda t, 認=False: [w for w in (_英数(_一字のI(x, 認)) for x in re.split(r"[\s,.;:?()\[\]<>（）［］〈〉]+", t)) if w]
    a, b = 語(読み), 語(認識, True)
    out = []
    for op, i0, i1, j0, j1 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "delete":
            out += a[i0:i1]
        elif op == "insert":   # 印刷にあって読みにない語（写し忘れ）。2字以下は文字認識の雑音（カッコの読み違い）とみなす
            out += [f"（抜け: {w}）" for w in b[j0:j1] if len(w) >= 3]
        elif op == "replace":
            # 文字認識は語をつなげたり分けたりするので、読みの語が相手の塊の中に半分以上の字で現れるかで見る
            相手 = "".join(b[j0:j1])
            for w in a[i0:i1]:
                m = difflib.SequenceMatcher(None, w, 相手, autojunk=False)
                if sum(x.size for x in m.get_matching_blocks()) * 2 < len(w) or (len(w) >= 3 and m.find_longest_match(0, len(w), 0, len(相手)).size * 2 < len(w)):
                    out.append(w)
    return out


def 印刷の英文を読む(doc, e: dict, v: dict | None) -> list:
    """カッコの欄の行ごとに、印刷の英文を Mac の文字認識で読む（確かめる の印だけに使う。文字認識がなければ None）。"""
    if not v or not 文字認識がある() or len(v["行"]) != len(e["行"]):
        return [None] * len(e["行"])
    import subprocess
    page = doc[e["ページ"] - 1]
    W, H = page.rect.width, page.rect.height
    out = []
    with tempfile.TemporaryDirectory() as t:
        for r in v["行"]:
            b = 行の枠(e["枠"], r, 0, 0)
            p = Path(t) / "行.png"
            page.get_pixmap(dpi=200, clip=fitz.Rect(b[0] * W, b[1] * H, b[2] * W, b[3] * H)).save(p)
            try:
                res = json.loads(subprocess.run([str(文字認識), str(p)], capture_output=True, text=True, check=True).stdout)
            except Exception:
                out.append(None)
                continue
            out.append(" ".join(o["text"] for o in sorted(res, key=lambda o: min([c["x0"] for c in o["chars"]] or [0]))))
    return out


def 行の枠(枠, 行, 余白上=0.35, 余白下=0.12):
    """行の切り抜きの範囲（ページ割合）。上下の罫線から求め、手書きのはみ出しに余白を足す。確認画面も同じ物を使う。"""
    x0, x1 = 枠[0] - 0.01, 枠[2] + 0.01
    top = min(線のy(行["上"], x0), 線のy(行["上"], x1))
    bot = max(線のy(行["下"], x0), 線のy(行["下"], x1))
    h = bot - top
    return [max(0, x0), max(0, top - 余白上 * h), min(1, x1), min(1, bot + 余白下 * h)]


# ---------- 画像 ----------
回転をならす_読み取り = True   # 2026-11-26_英語3講座 の不具合メモ 3・D-177。--試す では False にして、直しを外すと落ちることを見る


def 見たとおり(doc: fitz.Document) -> fitz.Document:
    """回転の印（/Rotate 90・180・270）のあるページを、見たとおりの向きの回転なしのページに置き直した写し（組版と同じ部品・D-140）。
    目盛り・枠・拡大は線や切り出しの座標が回転の前の向きなので、写しで描かないと90度ずれる（不具合メモ 3）。
    行・切り抜き・確認画面はページの絵（回転の後）で見るので、もとから正しい。原本のファイルは変えない。"""
    if not 回転をならす_読み取り:
        return doc
    sys.path.insert(0, str(ここ / "道具"))
    import 赤入れ部品
    return 赤入れ部品.回転をならす(doc)


def 目盛り画像(pdf: Path, 出力: Path):
    (出力 / "作業").mkdir(parents=True, exist_ok=True)
    doc = 見たとおり(fitz.open(pdf))
    for i, page in enumerate(doc):
        W, H = page.rect.width, page.rect.height
        sh = page.new_shape()
        for k in range(1, 20):
            v = k / 20
            c = (0.1, 0.4, 1) if k % 2 == 0 else (0.6, 0.8, 1)
            sh.draw_line((v * W, 0), (v * W, H))
            sh.finish(color=c, width=0.4)
            sh.draw_line((0, v * H), (W, v * H))
            sh.finish(color=c, width=0.4)
        sh.commit()
        for k in range(2, 20, 2):
            v = k / 20
            page.insert_text((v * W + 1, 8), f"{v:.1f}", fontsize=6, color=(0.1, 0.4, 1))
            page.insert_text((1, v * H - 1), f"{v:.1f}", fontsize=6, color=(0.1, 0.4, 1))
        page.get_pixmap(dpi=100).save(出力 / "作業" / f"目盛り_p{i + 1}.png")
    print(f"{len(doc)} ページの目盛り付き画像: {出力 / '作業'}")


def 枠を重ねる(pdf: Path, 下書き: dict, 位置: dict, 出力: Path):
    doc = 見たとおり(fitz.open(pdf))
    for i, page in enumerate(doc):
        W, H = page.rect.width, page.rect.height
        R = lambda b: fitz.Rect(b[0] * W, b[1] * H, b[2] * W, b[3] * H)
        for e in 下書き["欄"]:
            if e["ページ"] != i + 1:
                continue
            page.draw_rect(R(e["枠"]), color=(0.9, 0, 0), width=1.2)
            page.insert_text((e["枠"][0] * W + 2, e["枠"][1] * H - 2), e["欄ID"], fontsize=8, color=(0.9, 0, 0))
            for k, r in enumerate(位置.get(e["欄ID"], {}).get("行", [])):
                page.draw_rect(R(行の枠(e["枠"], r, 0, 0)), color=(0, 0.6, 0), width=0.6)
                page.insert_text((e["枠"][2] * W + 2, 線のy(r["下"], e["枠"][2]) * H - 2), str(k + 1), fontsize=6, color=(0, 0.6, 0))
            for q in e.get("印刷", []):   # 数えから外した印刷（不具合メモ 2）: 紫の点線で見せる
                page.draw_rect(R(q["枠"]), color=(0.6, 0, 0.8), width=0.8, dashes="[2] 0")
        for u in 下書き.get("用紙の欄", []):
            if u["ページ"] == i + 1:
                page.draw_rect(R(u["枠"]), color=(0, 0.3, 1), width=0.8)
                page.insert_text((u["枠"][0] * W + 1, u["枠"][3] * H + 7), u["種類"] + (f" {u['設問ID']}" if u.get("設問ID") else ""), fontsize=6, color=(0, 0.3, 1))
        page.get_pixmap(dpi=90).save(出力 / "作業" / f"枠_p{i + 1}.png")


def 注記の枠(下: dict, ページ: int) -> list:
    """そのページの生徒の注記の枠（行の筆跡・切り抜きの外の筆跡に数えない・D-067）。"""
    return [n["枠"] for n in 下.get("注記", []) if n["ページ"] == ページ]


def 除いた注記(下: dict) -> list:
    return [{"注記ID": n["注記ID"], "ページ": n["ページ"], "枠": n["枠"]} for n in 下.get("注記", [])]


def 欄の除く(下: dict, e: dict) -> list:
    """行の筆跡・切り抜きの外の筆跡に数えない枠: そのページの生徒の注記と、欄の中の印刷（マス目の「60字」など・不具合メモ 2）。"""
    return 注記の枠(下, e["ページ"]) + [p["枠"] for p in e.get("印刷", []) + e.get("行の終わりの印刷", [])] + 食い込む得点欄(下, e)


小問番号も見る = True   # D-240。--試す では False にして、直しを外すと止まらないことを見る
用紙の欄の重なりも見る = True   # D-283（C6 D2 の 2）。--試す では False にして、直しを外すと止まらないことを見る
欄と小問番号も見る = True   # D-282（B4 案1 A・A2・B）。--試す では False にして、直しを外すと止まらないことを見る


def 欄と小問番号(d: dict) -> list:
    """欄と小問番号の照らし（D-282・測る役 B4 の案1 A・A2・B）。読み取りの値どうしだけを見る（画像・文字認識なし）。
    小問番号の枠が1つでもある下書きだけ。止めの (説明) の並びを返す。
     A  欄ごとに「その欄より前の小問番号」（前のページの物か、同じページで上の端が欄の下の端より上・左の端が欄の右の端より左の物）の
        うち (ページ, 上) がいちばん後ろの物の設問ID が欄の設問ID と同じ（違えば欄ID・設問ID の取り違えかページ違い・前に1つも
        なくても・同じ所に2つ以上でも止め）。
     A2 いちばん後ろの小問番号が前のページにある欄は、同じ設問のほかの欄が1つ前のページか同じページにあるとき（続きのページ）だけ通す。
     B  同じページで設問ID の違う2つの小問番号の枠がほとんど重なる（小さい方の 8 割より）なら止め（枠の写し違い）。"""
    出 = []
    小 = [u for u in d.get("用紙の欄", []) if u.get("種類") == "小問番号"]
    if not 小:
        return 出
    for e in d["欄"]:
        f, p = e["枠"], e["ページ"]
        前 = [u for u in 小 if u["ページ"] < p or (u["ページ"] == p and u["枠"][1] < f[3] and u["枠"][0] < f[2])]
        どこ = f"欄 {e['欄ID']}（{p}ページ）"
        if not 前:
            出.append(f"{どこ}: この欄より前に小問番号の枠がない（欄のページ・枠か、小問番号の枠の書き違い）。用紙の印刷の番号を目盛りの画像で見て直し、行からやり直す")
            continue
        k = max((u["ページ"], u["枠"][1]) for u in 前)
        近 = {u.get("設問ID") for u in 前 if (u["ページ"], u["枠"][1]) == k}
        if len(近) > 1:
            出.append(f"{どこ}: すぐ前の小問番号の枠が同じ所に {len(近)} つ（設問 {'・'.join(sorted(map(str, 近)))}）。小問番号の枠の写し違い。用紙の印刷の番号を目盛りの画像で見て直す")
        elif 近 != {e.get("設問ID")}:
            出.append(f"{どこ}: 設問ID は {e.get('設問ID')} だが、すぐ前の小問番号は {next(iter(近))}（{k[0]}ページ）。"
                     "欄ID・設問ID の取り違えか、欄のページ違い。用紙の印刷の番号を目盛りの画像で見て直し、行からやり直す")
        elif k[0] < p and not any(x is not e and x.get("設問ID") == e.get("設問ID") and p - 1 <= x["ページ"] <= p for x in d["欄"]):
            出.append(f"{どこ}: このページに設問 {e.get('設問ID')} の小問番号がなく、1つ前のページに同じ設問の欄もない（小問番号は {k[0]}ページ）。"
                     "欄のページ違いか、続きのページの欄なら同じ設問の前の欄のページを見る")
    面 = lambda q: (q[2] - q[0]) * (q[3] - q[1])
    for i, a in enumerate(小):
        for b in 小[i + 1:]:
            if a["ページ"] != b["ページ"] or a.get("設問ID") == b.get("設問ID"):
                continue
            x0, y0 = max(a["枠"][0], b["枠"][0]), max(a["枠"][1], b["枠"][1])
            x1, y1 = min(a["枠"][2], b["枠"][2]), min(a["枠"][3], b["枠"][3])
            if x1 > x0 and y1 > y0 and (x1 - x0) * (y1 - y0) > 0.8 * min(面(a["枠"]), 面(b["枠"])):
                出.append(f"小問番号 {a.get('設問ID')} と {b.get('設問ID')} の枠が {a['ページ']}ページの同じ所（どちらかの枠の写し違い）。用紙の印刷の番号を目盛りの画像で見て直す")
    return 出
得点欄の線も除く = True   # D-233（都立大英語特講）。--試す では False にして、直しを外すと得点欄の線が行に数えられることを見る


def 食い込む得点欄(下: dict, e: dict) -> list:
    """マス目の欄の枠の右に食い込む得点欄（線ごと・ページ割合 0.004 広げる）。行と行の間に得点欄の上の線がかかると、字のない間が1行に数えられた。
    得点欄の左の端が欄の真ん中より右にあるときだけ（欄の中の生徒の字は除かない）。"""
    if not 得点欄の線も除く or not e.get("マス目"):
        return []
    f = e["枠"]
    return [[b[0] - 0.004, b[1] - 0.004, b[2] + 0.004, b[3] + 0.004] for u in 下.get("用紙の欄", []) for b in [u["枠"]]
            if u.get("種類") == "得点欄" and u.get("ページ") == e["ページ"] and (f[0] + f[2]) / 2 < b[0] < f[2] and b[1] < f[3] and b[3] > f[1]]


def 除いた印刷(下: dict) -> dict:
    return {e["欄ID"]: [p["枠"] for p in e.get("印刷", []) + e.get("行の終わりの印刷", [])] for e in 下["欄"] if e.get("印刷") or e.get("行の終わりの印刷")}


def 印刷の右(e: dict):
    """行の頭の印刷の右の端の一番左（罫線を印刷の右から探す・A-12 予行演習の2講座目）。なければ None（今までどおり）。"""
    q = [x["右"] for x in e.get("行の頭の印刷", []) if isinstance(x.get("右"), (int, float))]
    return min(q) if q else None


手の行も使う = True   # D-345。--試す では False にして、直しを外すと 手の行 を使わない（行の数で止まる）ことを見る


def 手の行の形(e: dict) -> str | None:
    """欄の 手の行（[[上の左, 上の右, 下の左, 下の右], …]・ページの高さの割合・枠の左右の端での y）が使える形か。使えなければ理由。"""
    h = e.get("手の行")
    f = e["枠"]
    if not (isinstance(h, list) and h and all(isinstance(r, list) and len(r) == 4 and all(isinstance(v, (int, float)) for v in r) for r in h)):
        return "手の行 は [[上の左, 上の右, 下の左, 下の右], …]（ページの高さの割合）の並び"
    for k, r in enumerate(h):
        if not (r[0] < r[2] and r[1] < r[3]):
            return f"{k + 1} 本目の帯の上が下より下にある"
        if min(r) < f[1] - 0.01 or max(r) > f[3] + 0.01:
            return f"{k + 1} 本目の帯が欄の枠の上下の外"
        if k and (r[0] < h[k - 1][2] - 0.002 or r[1] < h[k - 1][3] - 0.002):
            return f"{k + 1} 本目の帯が前の帯と重なる（上から順に・重ねない）"
    return None


def 手の行の位置(img, e: dict) -> dict:
    """手の行 を 行の位置 の形（y = a + b*x の上下）にする（D-345）。"""
    f = e["枠"]
    w = (f[2] - f[0]) or 1
    線 = lambda yl, yr: [round(yl - (yr - yl) / w * f[0], 5), round((yr - yl) / w, 5)]
    行 = [{"上": 線(r[0], r[1]), "下": 線(r[2], r[3])} for r in e["手の行"]]
    return {"罫線の数": 0, "筆跡のある行数": len(行), "行": 行, "手の行": True,
            "欄の筆跡": 筆跡(img, f, (f[1], 0), (f[3], 0), 端=0)}


def 行の位置を作る(答案: Path):
    下 = 読む(答案 / "読み取り_下書き.json")
    pdf = 原本(答案, 下)
    doc = fitz.open(pdf)
    imgs = {}
    位置 = {}
    for e in 下["欄"]:
        if e["種類"] in ("文",):
            img = imgs.setdefault(e["ページ"], 灰色(doc[e["ページ"] - 1]))
            if e.get("手の行") and 手の行も使う:   # D-345: 道具が行を作れない欄（罫線のないページ・ゆがんだ写真）に AI が書いた帯
                位置[e["欄ID"]] = 手の行の位置(img, e)
                continue
            位置[e["欄ID"]] = 印刷の行を求める(img, e["枠"], 欄の除く(下, e), doc[e["ページ"] - 1]) if e.get("カッコ") else \
                行を求める(img, e["枠"], 欄の除く(下, e), 短い線=bool(e.get("マス目")), 右から=印刷の右(e), 下の続き=bool(e.get("罫線の下の続き")))
        elif e["種類"] == "記号":
            # 下線1本の上に記号を書く欄（選択の答え「B」など）も、罫線があれば行の位置を作る（誤りの記号に下線を引くため・A-12 予行演習の5講座目・D-105。
            # 前は記号の欄に行の位置がなく、記号に指摘を付けると書き込み位置が KeyError で落ちた）。罫線がない・筆跡の行が1つでない欄（丸で囲む形など）は作らない
            img = imgs.setdefault(e["ページ"], 灰色(doc[e["ページ"] - 1]))
            v = 行を求める(img, e["枠"], 欄の除く(下, e))
            if v["罫線の数"] >= 1 and v["筆跡のある行数"] == 1:
                位置[e["欄ID"]] = v
    if 左の外も見る:   # D-346: 行ごとの枠の左の外の筆跡（同じ課題のほかの答案と照らし、どの答案にもある所は印刷とみなす）
        for e in 下["欄"]:
            v = 位置.get(e["欄ID"])
            if e["種類"] == "文" and v and v.get("行") and not e.get("カッコ"):
                img = imgs.setdefault(e["ページ"], 灰色(doc[e["ページ"] - 1]))
                v["左の外の行"] = _左の外の測り(img, 下, e, v["行"])
    out = {"説明": "プログラムが罫線と筆跡から求めた行の位置（ページ割合・y = a + b*x）。読み取りの行数は使っていない。確認画面と書き込み位置が使う。",
           "原本のSHA256": SHA(pdf), "欄": 位置}
    if 下.get("注記"):   # 行の筆跡から除いた注記の枠（下書きの注記を変えたら 行 から作り直す・確かめる が比べる）
        out["除いた注記"] = 除いた注記(下)
    if 除いた印刷(下):   # 同じく欄の中の印刷の枠とマス目（不具合メモ 2）
        out["除いた印刷"] = 除いた印刷(下)
    if any(e.get("マス目") for e in 下["欄"]):
        out["マス目"] = sorted(e["欄ID"] for e in 下["欄"] if e.get("マス目"))
    if any(e.get("カッコ") for e in 下["欄"]):
        out["カッコ"] = sorted(e["欄ID"] for e in 下["欄"] if e.get("カッコ"))
    if 手の行も使う and any(e.get("手の行") for e in 下["欄"]):
        out["手の行"] = {e["欄ID"]: e["手の行"] for e in 下["欄"] if e.get("手の行")}
    書く(答案 / "行の位置.json", out)
    (答案 / "作業").mkdir(exist_ok=True)
    枠を重ねる(pdf, 下, 位置, 答案)
    for k, v in 位置.items():
        print(f"{k}: 罫線 {v['罫線の数']} 本・筆跡のある行 {v['筆跡のある行数']}")
    print(f"枠を重ねた画像: {答案 / '作業'}/枠_p<n>.png（自分で見て、枠と行がずれていないか確かめる）")


点々の割合の線 = 0.30   # D-328: 行の帯の黒い画素のうち、まわり8つの黒が2つ以下の割合。本物 165 答案の真ん中 0.085・2026-12-10 の答案07（薄い鉛筆の1ビットのスキャン）0.357・0.30 以上は 3
点々も見る = True       # D-328。--試す では False にして、直しを外すと印が出ないことを見る
濃く見る_dpi = 200   # 濃い絵: 原本の白黒のスキャンと同じ細かさで描き、黒を1画素広げて点をつなぐ


def 濃い絵(page: fitz.Page, r: fitz.Rect, dpi: int) -> fitz.Pixmap:
    """見るためだけの絵（2026-12-10 の不具合メモ 3・D-328）。薄い鉛筆が白黒2値のスキャンで点々になった字を、原本と同じ細かさで描いて黒を
    まわり1画素へ広げ（点がつながる）、元の絵と半分ずつ重ねて（つないだ所は灰色・元の点は黒＝輪の中が埋まっても元の形が分かる）から dpi の大きさにする。
    行の位置・筆跡の数えには使わない（切り抜き --濃く・拡大 --濃く だけ）。"""
    p = page.get_pixmap(dpi=濃く見る_dpi, clip=r, colorspace=fitz.csGRAY)
    w, h, s = p.width, p.height, p.samples
    横 = bytearray(len(s))
    for y in range(h):
        行 = s[y * w:(y + 1) * w]
        for x in range(w):
            横[y * w + x] = min(行[max(0, x - 1):x + 2])
    出 = bytearray(len(s))
    for x in range(w):
        列 = 横[x::w]
        for y in range(h):
            出[y * w + x] = (min(列[max(0, y - 1):y + 2]) + s[y * w + x]) // 2
    q = fitz.Pixmap(fitz.csGRAY, w, h, bytes(出), False)
    k = dpi / 濃く見る_dpi
    return fitz.Pixmap(q, max(1, round(w * k)), max(1, round(h * k)), None)


def 点々の割合(img: 灰色, 帯たち: list) -> tuple[int, int]:
    """帯（ページ割合の [x0, y0, x1, y1]）の中の黒い画素（128 より暗い）の数と、そのうち まわり8つの黒が2つ以下の数。"""
    W, H, s = img.w, img.h, img.s
    全 = 点 = 0
    for b in 帯たち:
        x0, y0, x1, y1 = max(1, int(b[0] * W)), max(1, int(b[1] * H)), min(W - 1, int(b[2] * W)), min(H - 1, int(b[3] * H))
        for y in range(y0, y1):
            o = y * W
            for x in range(x0, x1):
                if s[o + x] < 128:
                    全 += 1
                    n = (s[o - W + x - 1] < 128) + (s[o - W + x] < 128) + (s[o - W + x + 1] < 128) + (s[o + x - 1] < 128) + (s[o + x + 1] < 128) \
                        + (s[o + W + x - 1] < 128) + (s[o + W + x] < 128) + (s[o + W + x + 1] < 128)
                    if n <= 2:
                        点 += 1
    return 全, 点


def 切り抜く(答案: Path, 濃く: bool = False):
    """濃く: 点々の字を濃い絵（濃い絵・D-328）で 作業/行_濃く/ に切り抜く（作業/行/ はそのまま）。"""
    下 = 読む(答案 / "読み取り_下書き.json")
    位置 = 読む(答案 / "行の位置.json")["欄"]
    doc = fitz.open(原本(答案, 下))
    out = 答案 / "作業" / ("行_濃く" if 濃く else "行")
    out.mkdir(parents=True, exist_ok=True)
    n = 0

    def 切る(ページ, b, 名):
        nonlocal n
        page = doc[ページ - 1]
        W, H = page.rect.width, page.rect.height
        r = fitz.Rect(b[0] * W, b[1] * H, b[2] * W, b[3] * H)
        (濃い絵(page, r, 切り抜きDPI) if 濃く else page.get_pixmap(dpi=切り抜きDPI, clip=r)).save(out / f"{名}.png")
        n += 1

    for e in 下["欄"]:
        if e["種類"] == "文" and e["欄ID"] in 位置:
            for k, r in enumerate(位置[e["欄ID"]]["行"]):
                切る(e["ページ"], 行の枠(e["枠"], r), f"{e['欄ID']}_{k + 1}")
        else:
            切る(e["ページ"], e["枠"], f"{e['欄ID']}_欄")
    for u in 下.get("用紙の欄", []):
        if u["種類"] in ("一言欄", "記名欄"):
            切る(u["ページ"], u["枠"], u["種類"])
    for k in 下.get("注記", []):   # 生徒の注記（D-067）。枠の周りを少し広げて切る（矢印の先を見るため）
        b = k["枠"]
        切る(k["ページ"], [max(0, b[0] - 0.02), max(0, b[1] - 0.01), min(1, b[2] + 0.02), min(1, b[3] + 0.01)], f"注記_{k['注記ID']}")
    print(f"{n} 枚: {out}")


# ---------- 拡大して見直す（D-045） ----------
def 拡大(答案: Path, 指定: list[str], dpi=400, 濃く: bool = False) -> Path:
    """行を高い解像度で切り出し、縦に並べた1枚の画像にする（AI が字の形を見直す・同じ生徒の同じ字と比べる）。
    指定は「欄ID:行（1から）」。例: 1-(1):3 2:1。出力は 作業/拡大/<指定をつないだ名>.png。"""
    下 = 読む(答案 / "読み取り_下書き.json")
    位置 = 読む(答案 / "行の位置.json")["欄"]
    src = 見たとおり(fitz.open(原本(答案, 下)))
    欄 = {e["欄ID"]: e for e in 下["欄"]}
    片 = []
    for x in 指定:
        i, r = x.rsplit(":", 1)
        e = 欄[i]
        n = len(位置[i]["行"])
        if not r.isdigit() or not 1 <= int(r) <= n:   # 予行演習_ハイパー長文 の不具合メモ 1: 0 を渡すと [-1] で黙って最後の行を出していた
            raise SystemExit(f"拡大: {x} の行は1から {n} まで（行は1から数える）")
        b = 行の枠(e["枠"], 位置[i]["行"][int(r) - 1])
        pg = src[e["ページ"] - 1]
        W, H = pg.rect.width, pg.rect.height
        片.append((e["ページ"] - 1, fitz.Rect(b[0] * W, b[1] * H, b[2] * W, b[3] * H), f"{i} の {r} 行目　{e['行'][int(r) - 1] if 0 < int(r) <= len(e['行']) else '（字なし）'}"))
    幅 = max(r.width for _, r, _ in 片)
    out = fitz.open()
    高さ = sum(r.height + 14 for _, r, _ in 片)
    pg = out.new_page(width=幅, height=高さ)
    pg.insert_font(fontname="zen", fontfile=_フォント())
    y = 0
    for n, r, 名 in 片:
        pg.insert_text((2, y + 10), 名, fontsize=7, fontname="zen", color=(0.2, 0.4, 0.8))
        if 濃く:   # D-328: 点々の字を濃い絵で（行の位置には使わない）
            pg.insert_image(fitz.Rect(0, y + 13, r.width, y + 13 + r.height), pixmap=濃い絵(src[n], r, dpi))
        else:
            pg.show_pdf_page(fitz.Rect(0, y + 13, r.width, y + 13 + r.height), src, n, clip=r)
        y += r.height + 14
    d = 答案 / "作業" / "拡大"
    d.mkdir(parents=True, exist_ok=True)
    出 = d / ("_".join(x.replace(":", "-") for x in 指定)[:74] + ("_濃く" if 濃く else "") + ".png")
    pg.get_pixmap(dpi=dpi).save(出)
    print(f"{出}（{len(片)} 行・{dpi}dpi）")
    return 出


# ---------- 資料（解答解説など） ----------
def 段落に分ける(page: fitz.Page, 行も=False) -> list[dict]:
    """文字の層を段落に分ける。行も=True なら段落ごとに文の行（\n で区切った1つずつ）の枠も返す（確認画面が行の切り抜きに使う・D-038）。"""
    W, H = page.rect.width, page.rect.height
    行の枠 = {}
    if 行も:
        for bd in page.get_text("dict")["blocks"]:
            if bd.get("type") == 0:
                行の枠[bd["number"]] = [l["bbox"] for l in bd["lines"]]
    lines = sorted([b for b in page.get_text("blocks") if b[6] == 0 and b[4].strip()], key=lambda b: (round(b[1], 1), b[0]))
    if not lines:
        return []
    hs = sorted(b[3] - b[1] for b in lines)
    lh = hs[len(hs) // 2]
    groups, cur = [], [lines[0]]
    for b in lines[1:]:
        gap = b[1] - cur[-1][3]
        head = b[4].lstrip().startswith(("【", "〔", "［", "■", "●"))
        if gap > 0.8 * lh or head:
            groups.append(cur)
            cur = [b]
        else:
            cur.append(b)
    groups.append(cur)
    out = []
    for g in groups:
        x0 = min(b[0] for b in g); y0 = min(b[1] for b in g); x1 = max(b[2] for b in g); y1 = max(b[3] for b in g)
        文 = "\n".join(b[4].rstrip("\n") for b in g)
        段 = {"枠": [round(max(0, x0 / W - 0.005), 4), round(max(0, y0 / H - 0.004), 4),
                    round(min(1, x1 / W + 0.005), 4), round(min(1, y1 / H + 0.004), 4)], "文": 文}
        if 行も:
            枠たち = []
            for b in g:
                n = len(b[4].rstrip("\n").split("\n"))
                bb = 行の枠.get(b[5], [])
                if len(bb) != n:   # 字形の行と文の行が合わないときは、ブロックを均等に分ける
                    h = (b[3] - b[1]) / n
                    bb = [(b[0], b[1] + h * j, b[2], b[1] + h * (j + 1)) for j in range(n)]
                枠たち += [[round(max(0, r[0] / W - 0.006), 4), round(max(0, r[1] / H - 0.003), 4),
                           round(min(1, r[2] / W + 0.006), 4), round(min(1, r[3] / H + 0.003), 4)] for r in bb]
            段["行の枠"] = 枠たち
        out.append(段)
    return out


def 資料の下書き(課題: Path, pdf: Path):
    pdf = pdf.resolve()
    if 根(課題) not in pdf.parents:
        raise SystemExit("原本は案件の中に置く")
    doc = fitz.open(pdf)
    (課題 / "作業").mkdir(parents=True, exist_ok=True)
    ページ = []
    for i, page in enumerate(doc):
        段 = 段落に分ける(page)
        for k, s in enumerate(段):
            s["段落ID"] = f"p{i + 1}-{k + 1}"
            s["種類"] = "配点" if 配点の段落か(s["文"]) == "短い" else "その他"   # D-171: 番号が先の配点も（AI が画像で確かめる）
            s["文"] = 文字の層の字を開く(s["文"])
            化け = [m.start() for m in 化けの形(s["文"])]
            if 化け:
                s["あやしい"] = [{"字": [j, j + 1], "候補": list(化けの候補.get(s["文"][j], []))} for j in 化け]
        ページ.append({"ページ": i + 1, "文字の層": bool(段), "段落": [{k: s[k] for k in ("段落ID", "種類", "枠", "文", "あやしい") if k in s} for s in 段]})
        page.get_pixmap(dpi=110).save(課題 / "作業" / f"資料_p{i + 1}.png")
    d = {"課題ID": 課題.name, "道具": 道具の版(), "原本": {"ファイル": str(pdf.relative_to(根(課題))), "SHA256": SHA(pdf), "ページ数": len(doc)}, "ページ": ページ}
    書く(課題 / "資料読み取り_下書き.json", d)
    n = sum(len(p["段落"]) for p in ページ)
    print(f"資料読み取り_下書き.json: {len(ページ)} ページ・{n} 段落（文字の層のないページ {sum(not p['文字の層'] for p in ページ)}）。"
          f"これは下書き。AI が 作業/資料_p<n>.png と見比べて直し、種類を付ける（手順書 §B）")


def 道具の版() -> str:
    import subprocess
    try:
        return subprocess.run(["git", "-C", str(ここ), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip() or "不明"
    except Exception:
        return "不明"


# ---------- 言い換えの下線の印（D-260・不具合メモ 8） ----------
言い換えの印を見る = True   # --試す では False にして、直しを外すと閉じない印が止まらないことを見る


def 言い換えの印の誤り(t: str) -> str:
    """解答例・解説の中の「言い換えの対象を示す下線」の印 ［言い換え］…［/言い換え］ の開け閉め。誤りがなければ空。"""
    深 = 0
    for m in re.finditer(r"［(/?)言い換え］", t):
        if m.group(1):
            if 深 == 0:
                return "［/言い換え］ の前に ［言い換え］ がない"
            深 -= 1
        else:
            if 深:
                return "［言い換え］ が閉じる前にまた開いている"
            深 += 1
    return "［言い換え］ が閉じていない" if 深 else ""


# ---------- 凍結 ----------
止めがあれば凍結しない = True   # D-205（典型演習‐英作文の役: コマンドを続けて回し、確かめる の止めに気づかず凍結・確定まで進んだ）。--試す では False にして、直しを外すと凍結できることを見る


# ---------- 用紙の欄の枠が印刷の線の外へ出ていないか（今週の不具合メモ 14・D-250） ----------
講評の字 = 9.0          # 組版が講評を刷る字の大きさ（pt）。答案のページを組む.py はここを使う
講評の行送り = 12.6
講評の箱の内 = (4.0, 15.0, 4.0, 4.0)   # 組版が講評の字を置く箱: 講評欄の枠から 左・上・右・下 へ pt（上は「●講評」の印刷）
線を見る欄 = ("講評欄", "一言欄", "総得点欄", "添削者欄")   # 手順書 02: 印刷の線を画素で測って線の内側に取る欄
欄の枠の線を見る = True   # D-250。--試す では False にして、直しを外すと講評欄の広い枠が下書きで止まらないことを見る


def 講評の箱(枠: list, W: float, H: float) -> fitz.Rect:
    """組版が講評の字を置く箱（pt）。組版（答案のページを組む.py の 講評の行）と下書きの検査で同じ物。"""
    l, t, r, b = 講評の箱の内
    return fitz.Rect(枠[0] * W + l, 枠[1] * H + t, 枠[2] * W - r, 枠[3] * H - b)


def 講評の行の帯(箱: fitz.Rect) -> list:
    """講評の行ごとの字の体の高さの帯（pt）。組版の最後の検査が線を見る所（刷った字の箱の上 +1・下 −3）と同じ。行は欄に入る数だけ・幅は箱いっぱい。"""
    return [fitz.Rect(箱.x0, y - 講評の字 + 2, 箱.x1, y - 1)
            for k in range(int(箱.height // 講評の行送り)) for y in [箱.y0 + 講評の字 + k * 講評の行送り]]


def 帯の中の線(img: 灰色, r: fitz.Rect, W: float, 横も: bool = True, 割合: float = 0.8) -> list:
    """帯 r（pt）の中の、帯の高さの 割合 以上が黒い列（縦の線）と、帯の幅の 割合 以上が黒い行（横の線）。組版の 線にかかる と同じ数え方。
    [(名, 始め, 終わり)]（つながった列・行ごと。ページ割合）。"""
    k = DPI / 72   # 組版の ページの絵 と同じ倍率（端の画素をそろえる）。img は 灰色(page)＝DPI で作った物
    x0, x1 = max(0, int(r.x0 * k)), min(img.w, int(r.x1 * k))
    y0, y1 = max(0, int(r.y0 * k)), min(img.h, int(r.y1 * k))
    if x1 - x0 < 3 or y1 - y0 < 3:
        return []
    s, w = img.s, img.w
    def 続き(並び):
        out = []
        for v in 並び:
            if out and v == out[-1][1] + 1:
                out[-1][1] = v
            else:
                out.append([v, v])
        return out
    列 = [x for x in range(x0, x1) if sum(1 for y in range(y0, y1) if s[y * w + x] < 128) >= 割合 * (y1 - y0)]
    出 = [("縦の線", a / img.w, (b + 1) / img.w) for a, b in 続き(列)]
    if 横も:
        行 = [y for y in range(y0, y1) if sum(1 for x in range(x0, x1) if s[y * w + x] < 128) >= 割合 * (x1 - x0)]
        出 += [("横の線", a / img.h, (b + 1) / img.h) for a, b in 続き(行)]
    return 出


def 用紙の欄の線(doc: fitz.Document, 用紙の欄: list, imgs: dict | None = None) -> list:
    """講評欄・一言欄・総得点欄・添削者欄の枠の中に印刷の線があるか（枠が線の外まで広い）。[(重さ, 欄, 中身)]。
    講評欄は組版と同じ所（講評の字の帯）で縦も横も見て「止める」（組版が「講評の字が縦の線にかかる」で止まる所）。
    ほかの欄は枠の 1.5pt 内側で縦の線だけを見て「印」（一言欄の罫線などの横の線は数えない）。"""
    imgs = {} if imgs is None else imgs
    出 = []
    for u in 用紙の欄:
        if u.get("種類") not in 線を見る欄 or not (1 <= u.get("ページ", 0) <= len(doc)):
            continue
        page = doc[u["ページ"] - 1]
        W, H = page.rect.width, page.rect.height
        img = imgs.setdefault(u["ページ"], 灰色(page))
        f = u["枠"]
        if u["種類"] == "講評欄":
            帯, 横も, 重さ = 講評の行の帯(講評の箱(f, W, H)), True, "止める"
        else:
            帯, 横も, 重さ = [fitz.Rect(f[0] * W + 1.5, f[1] * H + 1.5, f[2] * W - 1.5, f[3] * H - 1.5)], False, "印"
        見た = {}
        for r in 帯:
            for 名, a, b in 帯の中の線(img, r, W, 横も):
                縦 = 名 == "縦の線"
                中 = (f[0] + f[2]) / 2 if 縦 else (f[1] + f[3]) / 2
                側 = ("左" if (a + b) / 2 < 中 else "右") if 縦 else ("上" if (a + b) / 2 < 中 else "下")
                x = 見た.setdefault((名, 側), [a, b])
                x[0], x[1] = min(x[0], a), max(x[1], b)
        for (名, 側), (a, b) in sorted(見た.items()):
            端 = {"左": f"枠の左を {b:.4f} より右に", "右": f"枠の右を {a:.4f} より左に", "上": f"枠の上を {b:.4f} より下に", "下": f"枠の下を {a:.4f} より上に"}[側]
            出.append((重さ, u, f"{u['種類']}（{u['ページ']} ページ・枠 {[round(v, 4) for v in f]}）の{側}寄りに{名}（{a:.4f}〜{b:.4f}）がある。"
                              f"枠が印刷の線の外まで広い。線の内側に取り直す（{端}）" + ("。このままでは組版が「講評の字が線にかかる」で止まる" if 重さ == "止める" else "")))
    return 出


def _いちばん長い続き(黒たち: list, 間: int = 2) -> int:
    """黒の並びで、間 画素までの切れ目を越えて続くいちばん長い黒の長さ（画素）。"""
    best = cur = gap = 0
    for b in 黒たち:
        if b:
            cur = cur + 1 + gap if cur else 1
            gap = 0
            best = max(best, cur)
        elif cur:
            gap += 1
            if gap > 間:
                cur = gap = 0
    return best


def 枠の中の線(img: 灰色, 枠: list, 内: float = 1.5, 割合: float = 0.4) -> list:
    """枠の 内 pt 内側に、枠の辺の 割合 以上まっすぐ続く黒（印刷の線）があるか。[(名, ページ割合の位置, 長さの割合)]。
    得点欄の枠が上下左右にずれて、印刷の枠の線を中に含む形（今週の不具合メモ 15: 答案12 の 2-(2) は上へ約 0.017 ずれ、上の線が枠の中）。
    帯の中の線（高さの 8 割が黒い列）と違い、斜めにずれた小さな枠でも線を拾うように、1 本の行・列の続いた長さで見る（上下・左右 1 画素の傾きは許す）。
    今は 確定の後に直す.py --欄の枠 得点欄 の新しい枠の確かめだけが使う（下書きの検査には入れていない・D-252: 了承済みの用紙にも枠の中の線が多い）。"""
    k = DPI / 72
    pw, ph = img.w / k, img.h / k   # ページの pt
    x0, x1 = max(0, int((枠[0] * pw + 内) * k)), min(img.w, int((枠[2] * pw - 内) * k))
    y0, y1 = max(0, int((枠[1] * ph + 内) * k)), min(img.h, int((枠[3] * ph - 内) * k))
    if x1 - x0 < 5 or y1 - y0 < 5:
        return []
    s, w = img.s, img.w
    def 黒(x, y):
        return 0 <= y < img.h and 0 <= x < w and s[y * w + x] < 128
    出 = []
    for y in range(y0, y1):
        n = _いちばん長い続き([黒(x, y) or 黒(x, y - 1) or 黒(x, y + 1) for x in range(x0, x1)])
        if n >= 割合 * (x1 - x0):
            出.append(("横の線", y / img.h, n / (x1 - x0)))
    for x in range(x0, x1):
        n = _いちばん長い続き([黒(x, y) or 黒(x - 1, y) or 黒(x + 1, y) for y in range(y0, y1)])
        if n >= 割合 * (y1 - y0):
            出.append(("縦の線", x / img.w, n / (y1 - y0)))
    return 出


def 辺の線までの距離(img: 灰色, 枠: list, 探す: float = 0.025, 割合: float = 0.6) -> dict:
    """枠の辺ごとに、辺の ±探す（ページ割合）で辺に平行にまっすぐ続く線（辺の 割合 以上）までのいちばん近い距離。なければ None。
    枠を印刷の線から測ったか（線の内側すぐか）を見る（得点欄を直すとき・D-252）。"""
    s, w, h = img.s, img.w, img.h
    def 黒(x, y):
        return 0 <= y < h and 0 <= x < w and s[y * w + x] < 128
    X0, X1, Y0, Y1 = int(枠[0] * w), int(枠[2] * w), int(枠[1] * h), int(枠[3] * h)
    出 = {}
    for 名, 辺, 縦 in (("上", 枠[1], False), ("下", 枠[3], False), ("左", 枠[0], True), ("右", 枠[2], True)):
        best = None
        n全, c = (w, int(辺 * w)) if 縦 else (h, int(辺 * h))
        for v in range(max(0, c - int(探す * n全)), min(n全, c + int(探す * n全))):
            if 縦:
                n, 長 = _いちばん長い続き([黒(v, y) or 黒(v - 1, y) or 黒(v + 1, y) for y in range(Y0, Y1)]), Y1 - Y0
            else:
                n, 長 = _いちばん長い続き([黒(x, v) or 黒(x, v - 1) or 黒(x, v + 1) for x in range(X0, X1)]), X1 - X0
            if 長 > 0 and n >= 割合 * 長:
                d = abs(v / n全 - 辺)
                best = d if best is None else min(best, d)
        出[名] = best
    return 出


# ---------- 用紙の箱: 印刷の線で閉じた欄の枠・吸いつける・用紙の型（D-259） ----------
# 得点欄・総得点欄・添削者欄・講評欄・一言欄は、印刷の線で囲まれた箱。枠を目盛りで読んだり前の答案から写したりすると、
# スキャンごとの伸び縮み・傾きでページの下ほどずれる（今週の不具合メモ 15: 答案09・10 の下の4欄が 12〜16pt・答案12 の 2-(2) の得点欄が 14pt）。
# 道具が線から箱を探し、枠を箱の内側に置く（吸いつける）。講座・回ごとの「用紙の型」は、1件目の答案で吸いつけた枠と、ページの箱（目印）から作り、
# 2件目からはページの箱を型の箱に合わせた伸び縮み（横と縦の倍率と位置）で写してから、もう一度線に吸いつける（前の答案の枠をそのまま写さない）。
箱の欄 = ("得点欄", "総得点欄", "添削者欄", "講評欄", "一言欄")   # 印刷の線で囲まれた用紙の欄
下の開いた欄 = ("一言欄",)   # 下の線がなく、左右の縦の線の終わりで閉じる箱がある（黄金の読解法など）。ずれの数えで下の辺を見ない
枠のずれを見る = True   # D-259。--試す では False にして、直しを外すと伸びたスキャンの下の欄のずれが印にならないことを見る
型で合わせる = True     # D-259。--試す では False にして、直しを外すと（見出しの位置だけで写す前のやり方）枠が下の欄でずれることを見る
ずれの印 = 6.0          # pt。枠の片側が線の外・反対側が内にずれた量（横・縦の小さい方）がこれより大きければ印（了承済みの本物 457 欄で最大 4.6・直す前の答案09・10・12 で 12.5〜16.4）
箱の帯 = 9              # 傾いた線を拾うため、この数の行（列）のどれかが黒ければ黒と数える（答案08 の講評欄は 5 では拾えない）
箱の内 = 1.5            # pt。吸いつけた枠を、線のすぐ内側からさらにこれだけ内に置く（枠の中の線 と同じ幅。傾いた線の端にかけない）
箱のしきい = 160        # 灰色のこれより暗い画素を線に数える（薄い罫線も拾う）
_箱の01 = bytes((1 if v < 箱のしきい else 0) for v in range(256))
_箱の字 = bytes.maketrans(b"\x00\x01", b"01")
_箱の続き = re.compile(rb"1(?:0{0,3}1)*")


def _箱の走り(n: int, 長さ: int, 最小: int) -> list:
    b = n.to_bytes(長さ, "big").translate(_箱の字)
    return [(m.start(), m.end()) for m in _箱の続き.finditer(b) if m.end() - m.start() >= 最小]


def _箱の線をまとめる(走り: list) -> list:
    """隣り合う帯の重なる走りを1本の線に。[(始め, 終わり, 左, 右)]（画素）。帯で拾ったので、始め＝線のいちばん上の行 − (帯−1)・終わり＝線のいちばん下の行。"""
    線 = []
    for v, a, e in sorted(走り):
        for L in 線:
            if v - L[1] <= 1 and min(e, L[3]) - max(a, L[2]) > 0.5 * min(e - a, L[3] - L[2]):
                L[1] = v
                L[2], L[3] = min(L[2], a), max(L[3], e)
                L[4].append((v, a, e))
                break
        else:
            線.append([v, v, a, e, [(v, a, e)]])
    return [tuple(L) for L in 線]


def _線の端(L, a, b, 下側: bool) -> int:
    """線 L の、区間 [a, b]（線に沿った向きの画素）の中だけで見た端の行（列）。下側＝線のいちばん下（右）の行・そうでなければいちばん上（左）の行。
    長い線が傾いていても、箱の内側を線の全体の端でなく、その箱の所の線の端で決める（答案08 の下の欄は 1.3 度で、長い線の端では 7pt 狭くなる）。
    帯で重ねると線のすぐ内の印刷の見出しの字も線につながるので、辺の多くにかかる切れ端だけで見る。"""
    要る = min(0.7 * (b - a), 250)   # 箱の辺の多くにかかる切れ端だけ（線のすぐ内の見出しの字「総得点」「●講評」の切れ端は短い）
    vs = [v for v, x0, x1 in L[4] if min(b, x1) - max(a, x0) >= 要る]
    if not vs:
        return L[1] if 下側 else L[0] + 箱の帯 - 1
    return max(vs) if 下側 else min(vs) + 箱の帯 - 1


def 箱の線(img: 灰色, 窓: list, 横の最小: int, 縦の最小: int) -> tuple[list, list]:
    """窓（画素 [x0, y0, x1, y1]）の中の、まっすぐ続く横の線 [(上, 下, 左, 右)] と縦の線 [(左, 右, 上, 下)]（画素）。
    箱の帯 の行（列）を重ねて見るので、少し傾いた線も1本に拾う。切れ目は 3 画素まで許す。"""
    x0, y0, x1, y1 = 窓
    s, w = img.s, img.w
    行 = [int.from_bytes(s[y * w + x0: y * w + x1].translate(_箱の01), "big") for y in range(y0, y1)]
    列 = [int.from_bytes(bytes(s[y0 * w + x: y1 * w + x: w]).translate(_箱の01), "big") for x in range(x0, x1)]
    def 帯で(並び, 長さ, 最小, 始め):
        出 = []
        for i in range(len(並び) - 箱の帯 + 1):
            n = 0
            for j in range(箱の帯):
                n |= 並び[i + j]
            出 += [(始め + i, a, e) for a, e in _箱の走り(n, 長さ, 最小)]
        return 出
    # 1つの帯では短い切れ端（大きく傾いた長い線: 答案08 の講評欄は 1.7 度）も拾い、隣の帯の切れ端とつないでから長さで選ぶ
    短 = lambda n: min(n, max(40, n // 3))
    横 = [(v, x0 + a, x0 + e) for v, a, e in 帯で(行, x1 - x0, 短(横の最小), y0)]
    縦 = [(v, y0 + a, y0 + e) for v, a, e in 帯で(列, y1 - y0, 短(縦の最小), x0)]
    return ([L for L in _箱の線をまとめる(横) if L[3] - L[2] >= 横の最小],
            [L for L in _箱の線をまとめる(縦) if L[3] - L[2] >= 縦の最小])


def _覆う(線, a, b) -> float:
    return max(0, min(b, 線[3]) - max(a, 線[2])) / max(1, b - a)


def _内側(img: 灰色, l, t, r, b=None, 開いた下: int | None = None) -> list:
    """左の線 l・上の線 t・右の線 r と、下の線 b（下の開いた箱は 開いた下 の画素の行）から、線のすぐ内側の箱（ページ割合）。
    それぞれの線の端は、箱の辺の所だけで見る（傾いた長い線）。"""
    左, 右 = l[1] + 1, r[0] + 箱の帯 - 1
    上 = _線の端(t, 左, 右, True) + 1
    下 = 開いた下 if b is None else _線の端(b, 左, 右, False)
    左 = _線の端(l, 上, 下, True) + 1
    右 = _線の端(r, 上, 下, False)
    return [左 / img.w, 上 / img.h, 右 / img.w, 下 / img.h]


def 箱の候補(img: 灰色, 枠: list, 広げ: float = 0.05, 覆い: float = 0.95) -> list:
    """枠（ページ割合）のまわり 広げ の中で、4 本の線で閉じた箱と、下の開いた箱（左右の縦の線が同じ高さで終わる）の内側（ページ割合）。"""
    W, H = img.w, img.h
    fx0, fy0, fx1, fy1 = 枠[0] * W, 枠[1] * H, 枠[2] * W, 枠[3] * H
    窓 = [max(0, int(fx0 - 広げ * W)), max(0, int(fy0 - 広げ * H)), min(W, int(fx1 + 広げ * W)), min(H, int(fy1 + 広げ * H))]
    横, 縦 = 箱の線(img, 窓, int(0.5 * (fx1 - fx0)), int(0.5 * (fy1 - fy0)))
    出 = []
    for i, t in enumerate(横):
        for b in 横[i + 1:]:
            if b[0] - t[1] < 0.3 * (fy1 - fy0):
                continue
            for j, l in enumerate(縦):
                for r in 縦[j + 1:]:
                    if r[0] - l[1] < 0.3 * (fx1 - fx0):
                        continue
                    if min(_覆う(t, l[1], r[0]), _覆う(b, l[1], r[0]), _覆う(l, t[1], b[0]), _覆う(r, t[1], b[0])) < 覆い:
                        continue
                    if any(t[1] < h[0] and h[1] < b[0] and _覆う(h, l[1], r[0]) >= 覆い and min(h[0] - t[1], b[0] - h[1]) < 0.012 * H for h in 横) or \
                       any(l[1] < v[0] and v[1] < r[0] and _覆う(v, t[1], b[0]) >= 覆い and min(v[0] - l[1], r[0] - v[1]) < 0.012 * W for v in 縦):
                        continue   # 辺のすぐ内にもう1本の線＝隣の箱との二重の線をまたいだ物（総得点欄の下と添削者欄の上の間 5pt）
                    出.append(_内側(img, l, t, r, b))
    for t in 横:   # 下の開いた箱
        for j, l in enumerate(縦):
            for r in 縦[j + 1:]:
                if r[0] - l[1] < 0.3 * (fx1 - fx0) or _覆う(t, l[1], r[0]) < 覆い:
                    continue
                if l[2] > t[1] + 箱の帯 + 2 or r[2] > t[1] + 箱の帯 + 2 or abs(l[3] - r[3]) > 0.015 * H:
                    continue
                下 = min(l[3], r[3])
                if 下 - t[1] < 0.3 * (fy1 - fy0) or any(abs(b[0] - 下) < 0.01 * H and _覆う(b, l[1], r[0]) >= 覆い for b in 横):
                    continue
                出.append(_内側(img, l, t, r, 開いた下=下))
    return 出


def 吸いつく箱(img: 灰色, 枠: list, 広げ: float = 0.05, 大きさ: list | None = None, 許し: float = 4.0, 傾き: float = 0.0) -> list | None:
    """枠にいちばん近い箱（4 辺のずれの和が小さい物）の内側（ページ割合）。なければ None。
    大きさ [幅, 高さ]（ページ割合）を渡すと、それと 許し pt 以上違う箱は選ばない（型で写すとき）。"""
    best = None
    pw, ph = img.w * 72 / DPI, img.h * 72 / DPI
    for c in 箱の候補(img, 枠, 広げ):
        if 大きさ and (abs((c[2] - c[0]) - 大きさ[0]) * pw > 許し + 傾き * 大きさ[1] * ph or abs((c[3] - c[1]) - 大きさ[1]) * ph > 許し + 傾き * 大きさ[0] * pw):
            continue
        d = sum(abs(c[k] - 枠[k]) for k in range(4))
        if best is None or d < best[0]:
            best = (d, c)
    return best[1] if best else None


def 内に置く(箱: list, W: float, H: float) -> list:
    """吸いつけた箱（線のすぐ内側）から 箱の内 pt 内に置いた枠（ページ割合・小数4桁）。"""
    return [round(箱[0] + 箱の内 / W, 4), round(箱[1] + 箱の内 / H, 4), round(箱[2] - 箱の内 / W, 4), round(箱[3] - 箱の内 / H, 4)]


def 枠のずれ(枠: list, 箱: list, 種類: str, W: float, H: float) -> tuple[float, float]:
    """枠が箱から片側は外・反対側は内へずれた量（pt）。(横, 縦)。小さい・大きいだけ（両側が内・両側が外）はずれに数えない。
    下の開いた欄は縦を見ない（下の線がなく、了承済みの枠も下はまちまち・横のずれで拾う）。"""
    左, 右, 上, 下 = (枠[0] - 箱[0]) * W, (箱[2] - 枠[2]) * W, (枠[1] - 箱[1]) * H, (箱[3] - 枠[3]) * H   # 正＝枠の辺が箱の内側
    横 = min(abs(左), abs(右)) if 左 * 右 < 0 else 0.0
    縦 = 0.0 if 種類 in 下の開いた欄 else (min(abs(上), abs(下)) if 上 * 下 < 0 else 0.0)
    return round(横, 1), round(縦, 1)


def 用紙の欄のずれ(doc: fitz.Document, 用紙の欄: list, imgs: dict | None = None) -> list:
    """箱の欄の枠が印刷の線からずれていないか。[(欄, 中身)]（印）。箱が見つからない欄も出す。"""
    imgs = {} if imgs is None else imgs
    出 = []
    for u in 用紙の欄:
        if u.get("種類") not in 箱の欄 or not (1 <= u.get("ページ", 0) <= len(doc)):
            continue
        page = doc[u["ページ"] - 1]
        W, H = page.rect.width, page.rect.height
        img = imgs.setdefault(u["ページ"], 灰色(page))
        名 = f"{u['種類']}{'（' + u['設問ID'] + '）' if u.get('設問ID') else ''}（{u['ページ']} ページ・枠 {[round(v, 4) for v in u['枠']]}）"
        c = 吸いつく箱(img, u["枠"])
        if c is None:
            出.append((u, f"{名}のまわりに、印刷の線で囲まれた箱が見つからない。作業/枠_p{u['ページ']}.png で枠が線のすぐ内側かを見る（線が薄い・切れている・大きく傾いた用紙）"))
            continue
        横, 縦 = 枠のずれ(u["枠"], c, u["種類"], W, H)
        if max(横, 縦) > ずれの印:
            出.append((u, f"{名}が印刷の線から 横 {横}pt・縦 {縦}pt ずれている（片側が線の外・反対側が内）。"
                          f"`吸いつける 答案/<答案ID>` で線の内側の {内に置く(c, W, H)} に直す（直したら 行 からやり直す）"))
    return 出


型の傾きの上限 = 0.5   # 度。型はこれより傾いたページのある答案から作らない（傾いた箱は線の内側が縮み、ほかの答案の箱と大きさが合わない・答案08 の5ページは 1.3 度。本物 745 ページの 90% は 0.32 度以下）


def ページの傾き(img: 灰色) -> float:
    """ページのいちばん長い横の線の傾き（度・向きは見ない）。帯で拾った線の高さの余り（帯の幅と線の太さを除く）から。線がなければ 0。"""
    横, _ = 箱の線(img, [0, 0, img.w, img.h], int(0.3 * img.w), 10 ** 9)
    if not 横:
        return 0.0
    L = max(横, key=lambda L: L[3] - L[2])
    return round(math.degrees(math.atan(max(0, (L[1] - L[0]) - (箱の帯 - 1) - 3) / (L[3] - L[2]))), 2)


def ページの箱(img: 灰色, 最小: float = 0.025, 間: int = 4) -> list:
    """ページ全体の、4 本の線で閉じた箱の内側（ページ割合）。辺が 最小 未満の物は数えない。型の目印（見出しの表・QR の角・欄）に使う。
    角で線が触れ合う物だけを組み、間に同じ左右の線に触る横の線がある物（小さい箱に分かれる）は数えない。"""
    W, H = img.w, img.h
    横, 縦 = 箱の線(img, [0, 0, W, H], int(最小 * W), int(最小 * H))
    def 触る(h, v):
        return h[2] - 間 <= v[1] and v[0] <= h[3] + 間 and v[2] - 間 - 箱の帯 <= h[1] and h[0] <= v[3] + 間
    出 = []
    for j, l in enumerate(縦):
        上たち = [h for h in 横 if 触る(h, l)]
        for r in 縦[j + 1:]:
            if r[0] - l[1] < 最小 * W:
                continue
            共 = [h for h in 上たち if 触る(h, r)]
            for i, t in enumerate(共):
                for b in 共[i + 1:]:
                    if b[0] - t[1] < 最小 * H or any(t[1] < h[0] and h[1] < b[0] for h in 共):
                        continue
                    出.append([round(v, 5) for v in _内側(img, l, t, r, b)])
    return 出


def _合わせ(型の箱: list, 箱たち: list, W: float, H: float, 許し: float = 2.5, 傾き: float = 0.0, 外す前の候補=None, 候補を使う=None) -> tuple[list, list]:
    """型のページの箱を、この答案のページの箱に合わせる伸び縮み [ax, bx, ay, by]（x' = ax*x + bx・ページ割合）と、合った組 [(型, 答案)]。
    大きさが近く（4pt＋3% 以内）・近い（0.06 以内）組を候補にし、1組（位置だけ）と2組（倍率も・離れた2組だけ）から立てた案のうち、
    いちばん多くの組が 許し pt 以内に重なる案を選んで、その組で最小二乗に求め直す（少しの組が外れても、ページの下のずれを捨てない）。"""
    def 写す(f, T):
        return [T[0] * f[0] + T[1], T[2] * f[1] + T[3], T[0] * f[2] + T[1], T[2] * f[3] + T[3]]
    def 残り(m, d, T):
        t = 写す(m, T)
        return max(abs(t[k] - d[k]) * (W if k % 2 == 0 else H) for k in range(4))
    候補 = []
    for m in 型の箱:
        for d in 箱たち:
            for k, L in ((0, W), (1, H)):
                ほか = (m[3 - k] - m[1 - k]) * (H if k == 0 else W)   # 傾いた箱は線の内側が、もう一方の辺の長さ × 傾き だけ縮む
                if abs((d[k + 2] - d[k]) - (m[k + 2] - m[k])) * L > 4 + 0.03 * (m[k + 2] - m[k]) * L + 傾き * ほか:
                    break
            else:
                if max(abs(d[k] - m[k]) for k in range(4)) <= 0.06:
                    候補.append((m, d))
    if 候補を使う is not None:
        候補 = 候補を使う
    if not 候補:
        return [1.0, 0.0, 1.0, 0.0], []
    if 型の動かない目印を外す and 外す前の候補 is None:   # D-329: 型とぴったり（0.6pt 以内）同じ所の目印は、スキャンの外で押される印（QR の角など）。
        動かない = [(m, d) for m, d in 候補 if max(abs(d[k] - m[k]) * (W if k % 2 == 0 else H) for k in range(4)) < 0.6]   # スキャンの中身がずれても動かないので、
        ほか = [c for c in 候補 if c not in 動かない]                                                                   # ほかに2つ以上合えば、それで合わせる
        if 動かない and len(ほか) >= 2:
            T, 組 = _合わせ(型の箱, 箱たち, W, H, 許し, 傾き, 外す前の候補=候補, 候補を使う=ほか)
            if len(組) >= 2:
                return T, 組
    def 解く(組):
        T = []
        for ks in ((0, 2), (1, 3)):
            xs = [m[k] for m, d in 組 for k in ks]
            ys = [d[k] for m, d in 組 for k in ks]
            n = len(xs)
            mx, my = sum(xs) / n, sum(ys) / n
            sxx = sum((x - mx) ** 2 for x in xs)
            a = None if max(xs) - min(xs) < 型の倍率の広がり or sxx == 0 else sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
            T += [a, (mx, my)]
        for i in (0, 2):   # 測れない軸（目印が 0.4 より広がらない）は、もう一方の軸の倍率を借りる（スキャンの伸び縮みは縦横ほぼ同じ・D-324）。両方測れなければ 1
            if T[i] is None:
                T[i] = (T[2 - i] if T[2 - i] is not None and 型の倍率を借りる else 1.0)
            mx, my = T[i + 1]
            T[i + 1] = my - T[i] * mx
        return T
    def 合う組(T):
        組, 使った = [], set()
        for r, m, d in sorted((残り(m, d, T), m, d) for m, d in 候補 if 残り(m, d, T) <= 許し):
            if id(m) in 使った or id(d) in 使った:
                continue
            使った |= {id(m), id(d)}
            組.append((m, d))
        return 組
    案たち = [解く([c]) for c in 候補]
    案たち += [解く([c1, c2]) for i, c1 in enumerate(候補) for c2 in 候補[i + 1:]
               if c1[0] is not c2[0] and c1[1] is not c2[1] and max(abs(c1[0][1] - c2[0][1]), abs(c1[0][0] - c2[0][0])) >= 型の倍率の広がり]
    def 広がり(g):   # 合った組の目印が上下・左右に広がる大きさ（ページ割合・0.05 刻み）。引き分けは広く散らばる組を選ぶ（ページの上の端だけの動かない目印より、
        if not 型の倍率を借りる or len(g) < 2:   # 欄の並ぶ所の目印に合わせる・D-324）
            return 0
        return round(max(max(m[3] for m, _ in g) - min(m[1] for m, _ in g), max(m[2] for m, _ in g) - min(m[0] for m, _ in g)) / 0.05)
    best = max(((len(g), 広がり(g), -sum(残り(m, d, T) for m, d in g), T, g) for T in 案たち for g in [合う組(T)]), key=lambda x: (x[0], x[1], x[2]))
    組 = best[4]
    T = 解く(組)
    組 = 合う組(T) or 組
    return 解く(組), 組


型の倍率を借りる = True   # D-324（2026-12-10 の案件の不具合メモ 2: 縦だけ 1.05 に伸ばし横は 1.0 のまま → 欄が横に約 22pt ずれた）。--試す では False にして、直しを外すとずれることを見る
型の動かない目印を外す = True   # D-329（答案12 の 4 ページ: 中身が 11pt ずれ、上の角の印3つだけが型とぴったり合って勝った）。--試す では False
型の倍率の広がり = 0.25   # ページ割合。倍率はこれより離れた目印から測る（D-324 で 0.4 → 0.25: 得点欄3つが 0.36 しか広がらないページで倍率を測れず、上の動かない目印に負けて伸び縮みなしで写した）
型の吸いつきの差の上限 = 4.0   # pt。写した箱と吸いついた箱がこれより違うページは、写し方（伸び縮み・位置）がずれている → 答案の欄も同じだけずれうるので疑いに出す（D-324）
吸いつきの差も疑いの所に = True   # D-324 追い: 上の疑いを 作業/型の疑い.json の「答案の欄を見るページ」に書き、確かめる が印「用紙の型」にする
型の疑いのファイル名 = "型の疑い.json"   # 答案/<ID>/作業/ の中（D-262）
小問番号のずれを見る = True   # D-383（モデル分けの検証 試し2 の不具合メモ 1）。--試す では False にして、直しを外すと疑いが出ないことを見る
小問番号のずれの上限 = 3.0   # pt。小問番号の印刷の字が、型の答案と比べてこれより動いたページは、小問番号の枠を字に合わせて動かし、答案の欄を見るページにする


def _字の中心(img: "灰色", 枠: list, W: float, H: float, 余白: float = 6.0):
    """枠を 余白 pt 広げた中の黒（印刷の字）の上下左右の真ん中（pt）。黒が少なければ None。"""
    x0, x1 = max(0, int((枠[0] - 余白 / W) * img.w)), min(img.w, int((枠[2] + 余白 / W) * img.w))
    y0, y1 = max(0, int((枠[1] - 余白 / H) * img.h)), min(img.h, int((枠[3] + 余白 / H) * img.h))
    xs, ys = [], []
    for y in range(y0, y1):
        for i, v in enumerate(img.s[y * img.w + x0: y * img.w + x1]):
            if v < 128:
                xs.append(x0 + i)
                ys.append(y)
    if len(xs) < 15:
        return None
    return (min(xs) + max(xs)) / 2 / img.w * W, (min(ys) + max(ys)) / 2 / img.h * H


def 小問番号のずれ(型: dict, 型の原本: fitz.Document, doc: fitz.Document, imgs: dict, 写す) -> dict:
    """D-383: ページごとに、小問番号の印刷の字が 型の答案より動いた量（pt・(横, 縦)・設問の中の真ん中）。
    箱の欄は線に吸いつけて直るが、小問番号と答案の欄は写したまま。目印の箱（右の得点欄など）が合っても、左の番号と欄だけ数 pt ずれることがある
    （12-10 の基礎演習2 の答案02: 箱の吸いつきは 0 なのに、番号が 4〜5pt 上）。字の中心と枠の中心の差を、型の答案と比べる。"""
    出 = {}
    for p in sorted({u["ページ"] for u in 型["用紙の欄"] if u["種類"] == "小問番号"}):
        page = doc[p - 1]
        W, H = page.rect.width, page.rect.height
        型の絵 = 灰色(型の原本[p - 1])
        ds = []
        for u in 型["用紙の欄"]:
            if u["種類"] != "小問番号" or u["ページ"] != p:
                continue
            c = 写す(u["枠"], p)
            a, b = _字の中心(型の絵, u["枠"], W, H), _字の中心(imgs[p], c, W, H)
            if a and b:
                ds.append(((b[0] - (c[0] + c[2]) / 2 * W) - (a[0] - (u["枠"][0] + u["枠"][2]) / 2 * W),
                           (b[1] - (c[1] + c[3]) / 2 * H) - (a[1] - (u["枠"][1] + u["枠"][3]) / 2 * H)))
        if ds:
            ds.sort(key=lambda d: d[0])
            dx = ds[len(ds) // 2][0]
            ds.sort(key=lambda d: d[1])
            出[p] = (dx, ds[len(ds) // 2][1], len(ds))
    return 出


def 型のファイル(答案: Path, 課題ID: str) -> Path:
    return 根(答案) / "課題" / 課題ID / "用紙の型.json"


_型で写す欄の項目 = ("欄ID", "設問ID", "ページ", "枠", "向き", "種類", "マス目", "カッコ", "印刷", "行の頭の印刷", "行の終わりの印刷")


def 型を作る(答案: Path) -> Path:
    """1件目の答案の下書き（用紙の欄を 吸いつける の後）から、講座・回の用紙の型を 課題/<課題ID>/用紙の型.json に作る。
    箱の欄の枠が線に吸いついていなければ断る（目盛りで読んだ枠を型にしない）。"""
    下 = 読む(答案 / "読み取り_下書き.json")
    doc = fitz.open(原本(答案, 下))
    imgs, 欄たち, ずれ = {}, [], []
    for u in 下.get("用紙の欄", []):
        x = {k: u[k] for k in ("種類", "設問ID", "ページ", "枠") if k in u}
        if u["種類"] in 箱の欄:
            page = doc[u["ページ"] - 1]
            img = imgs.setdefault(u["ページ"], 灰色(page))
            c = 吸いつく箱(img, u["枠"])
            if c is None or max(abs(a - b) for a, b in zip(内に置く(c, page.rect.width, page.rect.height), u["枠"])) > 0.002:
                ずれ.append(f"{u['種類']}（{u['ページ']} ページ）")
            else:
                x["箱"] = [round(v, 5) for v in c]
        欄たち.append(x)
    if ずれ:
        raise SystemExit("箱の欄の枠が線に吸いついていない: " + "・".join(ずれ) + "。先に `吸いつける` を回し、作業/枠_p<n>.png で見てから型を作る")
    傾き = {i + 1: ページの傾き(imgs.setdefault(i + 1, 灰色(doc[i]))) for i in range(len(doc))}
    if max(傾き.values()) > 型の傾きの上限:
        raise SystemExit(f"傾いたページがある（{ {p: t for p, t in 傾き.items() if t > 型の傾きの上限} } 度・上限 {型の傾きの上限} 度）。"
                         "同じ課題のほかの答案（傾きの小さい物）で型を作る")
    型 = {"説明": "講座・回の用紙の型（D-259）。印刷の線から測った箱の欄と、ページの箱（目印）。2件目からは `型 当てる` が目印で伸び縮みを合わせて写し、線に吸いつける。答案の字は入れない",
          "課題ID": 下["課題ID"], "作った答案": 答案.name, "原本のSHA256": 下["原本"]["SHA256"], "ページ数": len(doc), "道具": 道具の版(),
          "ページ": {str(i + 1): {"箱": ページの箱(imgs.setdefault(i + 1, 灰色(doc[i]))), "傾き": 傾き[i + 1]} for i in range(len(doc))},
          "用紙の欄": 欄たち,
          "欄": [{k: e[k] for k in _型で写す欄の項目 if k in e} for e in 下["欄"]]}
    誤り = _形().確かめる("用紙の型", 型)
    if 誤り:
        raise SystemExit("用紙の型の形が違う: " + "・".join(誤り[:3]))
    p = 型のファイル(答案, 下["課題ID"])
    p.parent.mkdir(parents=True, exist_ok=True)
    書く(p, 型)
    print(f"用紙の型を作った: {p.relative_to(根(答案))}（{len(型['用紙の欄'])} 用紙の欄・{len(型['欄'])} 欄・目印の箱 {sum(len(v['箱']) for v in 型['ページ'].values())}）")
    return p


def 型を当てる(答案: Path, 上書き: bool = False) -> int:
    """同じ課題の型を、この答案の下書きの 用紙の欄 と 欄（枠だけ・行は空）に写す。ページごとに目印の箱で伸び縮みを合わせ、箱の欄は線に吸いつける。
    疑い（箱が見つからない・型と大きさが違う・目印が合わない）があれば 1 を返す。"""
    pd = 答案 / "読み取り_下書き.json"
    下 = 下書きの頭(答案)   # D-384: なければ 案件.json から頭を書く
    if (答案 / "読み取り.json").exists():
        raise SystemExit("確定した答案には当てない（確定の後は 確定の後に直す.py --欄の枠）")
    if (下.get("用紙の欄") or any(e.get("行") for e in 下.get("欄", []))) and not 上書き:
        raise SystemExit("下書きに用紙の欄か読んだ行がある。型で置き換えるときだけ --上書き（読んだ行は消える）")
    型p = 型のファイル(答案, 下["課題ID"])
    if not 型p.exists():
        raise SystemExit(f"{型p.relative_to(根(答案))} がない（1件目の答案で `型 作る`）")
    型 = 読む(型p)
    doc = fitz.open(原本(答案, 下))
    if len(doc) != 型["ページ数"]:
        raise SystemExit(f"ページ数が型と違う（型 {型['ページ数']}・この答案 {len(doc)}）。型を使わず、目盛りで枠を読む")
    imgs, 合わせ, 疑い, 傾きたち, 疑いの所 = {}, {}, [], {}, []
    for i in range(len(doc)):
        page = doc[i]
        W, H = page.rect.width, page.rect.height
        img = imgs.setdefault(i + 1, 灰色(page))
        型の箱 = 型["ページ"][str(i + 1)]["箱"]
        傾き = math.radians(型["ページ"][str(i + 1)].get("傾き", 0) + ページの傾き(img))
        傾きたち[i + 1] = 傾き
        if 型で合わせる:
            T, 組 = _合わせ(型の箱, ページの箱(img), W, H, 傾き=傾き)
        else:   # 前のやり方（見出しの位置だけで写す）: いちばん上の目印の箱の位置の差だけ
            _, 組 = _合わせ(sorted(型の箱, key=lambda f: f[1])[:1], ページの箱(img), W, H)
            T = [1.0, (組[0][1][0] - 組[0][0][0]) if 組 else 0.0, 1.0, (組[0][1][1] - 組[0][0][1]) if 組 else 0.0]
        合わせ[i + 1] = (T, len(組))
        if 型で合わせる and 型の箱 and len(組) < 2:
            疑い.append(f"{i + 1} ページ: 目印の箱が {len(組)} つしか合わない（型と用紙が違うか、スキャンが大きくずれた）")
            疑いの所.append({"ページ": i + 1, "理由": f"このページの目印の箱が {len(組)} つしか型と合わなかった"})
    def 写す(f, p):
        T = 合わせ[p][0]
        return [round(min(1, max(0, v)), 4) for v in (T[0] * f[0] + T[1], T[2] * f[1] + T[3], T[0] * f[2] + T[1], T[2] * f[3] + T[3])]
    用紙, 吸いつきの差 = [], {}
    for u in 型["用紙の欄"]:
        x = {k: u[k] for k in ("種類", "設問ID", "ページ") if k in u}
        page = doc[u["ページ"] - 1]
        W, H = page.rect.width, page.rect.height
        x["枠"] = 写す(u["枠"], u["ページ"])
        if "箱" in u:
            種 = 写す(u["箱"], u["ページ"])
            c = 吸いつく箱(imgs[u["ページ"]], 種, 広げ=0.02, 大きさ=[種[2] - 種[0], 種[3] - 種[1]], 傾き=傾きたち[u["ページ"]]) if 型で合わせる else None
            if c is not None:
                x["枠"] = 内に置く(c, W, H)
                差 = max(abs(c[k] - 種[k]) * (W if k % 2 == 0 else H) for k in range(4))
                吸いつきの差[u["ページ"]] = max(吸いつきの差.get(u["ページ"], 0.0), 差)
            elif 型で合わせる:
                疑い.append(f"{u['種類']}{'（' + u['設問ID'] + '）' if u.get('設問ID') else ''}（{u['ページ']} ページ）: 型と同じ大きさの箱が線から見つからない（写した位置のまま）")
                疑いの所.append({k: u[k] for k in ("種類", "設問ID", "ページ") if k in u} | {"理由": "型と同じ大きさの箱が印刷の線から見つからなかった"})
        用紙.append(x)
    欄 = []
    for e in 型["欄"]:
        x = json.loads(json.dumps(e))
        x["枠"] = 写す(e["枠"], e["ページ"])
        for k in x.get("印刷", []) + x.get("行の終わりの印刷", []):
            k["枠"] = 写す(k["枠"], e["ページ"])
        for k in x.get("行の頭の印刷", []):
            T = 合わせ[e["ページ"]][0]
            k["右"] = round(T[0] * k["右"] + T[1], 4)
        if x.get("種類") == "空欄":
            x["種類"] = "文"
        x["行"] = []
        欄.append(x)
    答案の欄を見る = []
    if 小問番号のずれを見る:   # D-383
        元d = 根(答案) / "答案" / 型["作った答案"] / "読み取り_下書き.json"
        try:
            型の原本 = fitz.open(原本(元d.parent, 読む(元d)))
        except (Exception, SystemExit):   # 型の答案が案件にない（型だけ写した）ときは見ない
            型の原本 = None
        if 型の原本 is not None and len(型の原本) == len(doc):
            for p, (dx, dy, n) in 小問番号のずれ(型, 型の原本, doc, imgs, 写す).items():
                if max(abs(dx), abs(dy)) <= 小問番号のずれの上限:
                    continue
                W, H = doc[p - 1].rect.width, doc[p - 1].rect.height
                for x in 用紙:
                    if x["種類"] == "小問番号" and x["ページ"] == p:
                        x["枠"] = [round(min(1, max(0, v + (dx / W if k % 2 == 0 else dy / H))), 4) for k, v in enumerate(x["枠"])]
                答案の欄を見る.append({"ページ": p, "差": round(max(abs(dx), abs(dy)), 1), "理由": "小問番号"})
                疑い.append(f"{p} ページ: 小問番号の印刷の字が型の答案より 横 {dx:+.1f}pt・縦 {dy:+.1f}pt 動いていた（{n} つの中ほど）。小問番号の枠は字に合わせて動かした。"
                          f"答案の欄（解答欄・カッコの欄）の枠も同じだけずれうる → 作業/枠_p{p}.png で答案の欄を線と字に合わせて直す（D-383）")
    for p, 差 in sorted(吸いつきの差.items()):   # D-324: 箱の欄は線に吸いつけて直るが、答案の欄は写したまま → 同じページの答案の欄を AI が見直す
        if 型で合わせる and 差 > 型の吸いつきの差の上限:
            T = 合わせ[p][0]
            if 吸いつきの差も疑いの所に:   # 言うだけでは了承の前に見落とす → 確かめる が AI への印に（確認画面の 疑い には入れない: 画面は吸いつけ直した箱の欄を出すだけで、ずれうる答案の欄は出ない）
                答案の欄を見る.append({"ページ": p, "差": round(差, 1)})
            疑い.append(f"{p} ページ: 写した箱の欄が線から最大 {差:.1f}pt 離れていた（倍率 横 {T[0]:.4f} 縦 {T[2]:.4f}）。箱の欄は吸いつけたが、"
                      f"答案の欄（解答欄・カッコの欄）の枠も同じだけずれうる → 作業/枠_p{p}.png で答案の欄を線と字に合わせて直す")
    下["用紙の欄"], 下["欄"] = 用紙, 欄
    書く(pd, 下)
    (答案 / "作業").mkdir(exist_ok=True)   # D-262: 疑いを残す（確認画面が、疑いのあった箱の欄だけ本人に出す）。疑いがなければ空にする
    書く(答案 / "作業" / 型の疑いのファイル名, {"説明": "型 当てる の疑い（D-262）。確認画面がこの箱の欄（ページだけの物はそのページの箱の欄全部）を本人に出す。型 当てる のたびに書き直す",
                                         "型": 型["作った答案"], "疑い": 疑いの所,
                                         "答案の欄を見るページ": 答案の欄を見る})   # D-324 追い: 確かめる の印「用紙の型」（確認画面は使わない）
    for p, (T, n) in sorted(合わせ.items()):
        print(f"{p} ページ: 目印の箱 {n} 組・倍率 横 {T[0]:.4f} 縦 {T[2]:.4f}・位置 横 {T[1] * doc[p - 1].rect.width:+.1f}pt 縦 {T[3] * doc[p - 1].rect.height:+.1f}pt")
    print(f"型（{型['作った答案']}）から 用紙の欄 {len(用紙)}・欄 {len(欄)} を写した。欄の枠は生徒の字に合わせて見直す（下・右の書き足し・空欄・記号）。次は 行 → 作業/枠_p<n>.png を見る")
    for q in 疑い:
        print("  疑い: " + q)
    return 1 if 疑い else 0


# ---------- 長文の用紙の枠の下書き（カッコの欄＋和訳の欄・D-330・2026-12-10 の案件の不具合メモ 6） ----------
# 長文読解・黄金の読解法・スイスイの用紙は、設問ごとに「小問番号（印刷の字）→ 印刷の英文（カッコを書く）→ 和訳の罫線の組＋右に得点欄の箱」が並び、
# 最後のページの下に一言・総得点・添削者・講評の箱がある。1件目の答案はこれまで AI が目盛りで全部測っていた（今回は作業の台本で測った）。
# 道具が下書きを作り、AI は 作業/枠_p<n>.png で見て直す（読む人の決め方の違う辺＝カッコの欄の右と上下・和訳の欄の上は直す前提）。
長文の下書きを作る = True   # --試す では False にして、直しを外すと下書きができないことを見る


def _線の左右(img: 灰色, a: float, b: float = 0.0, x0=0.03, x1=0.97, 間=6) -> tuple[float, float]:
    """横の線 y = a + b*x（ページ割合・罫線を探す の形）の、いちばん長い黒の続きの左右（ページ割合）。上下 2 画素まで見る。"""
    W, H = img.w, img.h
    いちばん, st, 終, 空 = (0, 0), None, 0, 0
    for X in range(int(x0 * W), int(x1 * W)):
        Y = int((a + b * X / W) * H)
        if any(0 <= Y + d < H and img(X, Y + d) < 140 for d in (-2, -1, 0, 1, 2)):
            if st is None:
                st = X
            空, 終 = 0, X
        elif st is not None:
            空 += 1
            if 空 > 間:
                if 終 - st > いちばん[1] - いちばん[0]:
                    いちばん = (st, 終)
                st = None
    if st is not None and 終 - st > いちばん[1] - いちばん[0]:
        いちばん = (st, 終)
    return いちばん[0] / W, いちばん[1] / W


def _字の塊たち(img: 灰色, x0, x1, y0, y1, 濃さ=110, 最小=3, 間=3) -> list:
    """[x0,x1]×[y0,y1] の中の字の塊（行の並びで分ける）の外枠たち（ページ割合・上から）。"""
    W, H = img.w, img.h
    X0, X1, Y0, Y1 = int(x0 * W), int(x1 * W), int(y0 * H), int(y1 * H)
    行 = [sum(1 for X in range(X0, X1) if img(X, Y) < 濃さ) >= 最小 for Y in range(Y0, Y1)]
    出, i = [], 0
    while i < len(行):
        if not 行[i]:
            i += 1
            continue
        j = i
        while j + 1 < len(行) and any(行[j + 1:j + 1 + 間]):
            j += 1
        xs = [X for Y in range(Y0 + i, Y0 + j + 1) for X in range(X0, X1) if img(X, Y) < 濃さ]
        出.append([min(xs) / W, (Y0 + i) / H, (max(xs) + 1) / W, (Y0 + j + 1) / H])
        i = j + 1
    return 出


def _番号の左右(img: 灰色, b, x0=0.07, x1=0.35, 間=0.01, 細い=0.006) -> list:
    """番号の行の帯で、左から最初の字の塊（間 より狭い切れ目はつなぐ・細い 未満の縦の汚れは除く）の左右に直す。"""
    W, H = img.w, img.h
    Y0, Y1 = int(b[1] * H), int(b[3] * H)
    列 = [any(img(X, Y) < 110 for Y in range(Y0, Y1)) for X in range(int(x0 * W), int(x1 * W))]
    塊, st, 終, 空 = [], None, 0, 0
    for i, v in enumerate(列 + [False] * int(間 * W + 2)):
        if v:
            if st is None:
                st = i
            空, 終 = 0, i
        elif st is not None:
            空 += 1
            if 空 > 間 * W:
                塊.append((st, 終))
                st = None
    塊 = [(a, e) for a, e in 塊 if (e - a + 1) / W >= 細い]
    if not 塊:
        return b
    a, e = 塊[0]
    return [x0 + a / W, b[1], x0 + (e + 1) / W, b[3]]


def _長文のページ(img: 灰色):
    """ページの 得点欄の箱・下の箱・見出しの線・和訳の罫線の組。"""
    箱 = ページの箱(img, 最小=0.012)
    得点 = sorted([b for b in 箱 if b[0] > 0.78 and 0.05 < b[2] - b[0] < 0.09 and 0.035 < b[3] - b[1] < 0.07], key=lambda b: b[1])
    下 = [b for b in 箱 if b[1] > 0.7 and b[2] - b[0] > 0.07 and b[3] - b[1] > 0.04]
    下 = [b for b in 下 if not any(c is not b and b[0] - 0.003 <= c[0] and c[2] <= b[2] + 0.003 and b[1] - 0.003 <= c[1] and c[3] <= b[3] + 0.003 for c in 下)]
    線 = []
    for a, b in 罫線を探す(img, [0.19, 0.15, 0.83, 0.97], pad=0):
        線.append((a + b * 0.5, *_線の左右(img, a, b)))
    見出し = [t for t in 線 if t[2] - t[1] > 0.75 and t[0] < 0.3]
    頭 = max([t[0] for t in 見出し] or [0.15])
    和訳 = [t for t in 線 if t[0] > 頭 + 0.02 and 0.15 < t[1] < 0.3 and 0.3 < t[2] - t[1] < 0.72 and t[2] < 0.87]
    組 = []
    for t in sorted(和訳):
        if 組 and t[0] - 組[-1][-1][0] < 0.07:
            組[-1].append(t)
        else:
            組.append([t])
    return 得点, 下, 見出し, 組


def 長文の枠の案(doc: fitz.Document, 設問: list[str]) -> tuple[dict, list[str]]:
    """長文の用紙（カッコの欄＋和訳の欄）の 用紙の欄 と 欄 の案と、疑いの文。和訳の罫線の組を設問に前から当てる。"""
    r4 = lambda v: round(v, 4)
    用, 欄, 疑い, ps = [], [], [], []
    for i in range(len(doc)):
        img = 灰色(doc[i])
        ps.append((i + 1, img, *_長文のページ(img)))
    全 = [(p, g) for p, img, 得点, 下, 見, 組 in ps for g in 組]
    if len(全) != len(設問):
        疑い.append(f"和訳の罫線の組 {len(全)} と設問 {len(設問)} の数が違う（組を前から設問に当てた）→ 全部のページを目盛りで見て直す")
    前の底 = {}
    for k, (p, g) in enumerate(全):
        q = 設問[k] if k < len(設問) else f"?{k + 1}"
        _, img, 得点, 下, 見, 組 = ps[p - 1]
        ys = [t[0] for t in g]
        P = statistics.median([b - a for a, b in zip(ys, ys[1:])]) if len(ys) > 1 else 0.048
        頭 = 前の底.get(p, max([t[0] for t in 見] or [0.2]))
        和上 = ys[0] - P
        塊 = [b for b in _字の塊たち(img, 0.07, 0.124, 頭 + 0.01, 和上 - 0.01) if b[3] - b[1] > 0.006]
        字の高さ = [b for b in 塊 if b[3] - b[1] <= 0.018]   # 大問の見出し（箱の数字）より低い「(1)」
        n = (字の高さ or 塊 or [None])[0]
        if n:
            n = _番号の左右(img, n)
            用.append({"種類": "小問番号", "設問ID": q, "ページ": p, "枠": [r4(n[0] - 0.004), r4(n[1] - 0.004), r4(n[2] + 0.003), r4(n[3] + 0.004)]})
        else:
            疑い.append(f"{q}（{p} ページ）: 小問番号の字が見つからない → 目盛りで読む")
        左, 右 = min(t[1] for t in g), max(t[2] for t in g)
        sb = [b for b in 得点 if 和上 < b[3] and b[1] < ys[-1] + P]
        if len(sb) == 1:
            b = sb[0]
            用.append({"種類": "得点欄", "設問ID": q, "ページ": p, "枠": [r4(b[0] + 0.0015), r4(b[1] + 0.0015), r4(b[2] - 0.0015), r4(b[3] - 0.0015)]})
            右 = min(右, b[0] - 0.009)
        else:
            疑い.append(f"{q}（{p} ページ）: 得点欄の箱が {len(sb)} → 目盛りで読む")
        カ上 = (n[1] - 0.01) if n else 頭 + 0.01
        欄.append({"欄ID": f"{q}-カッコ", "設問ID": q, "ページ": p, "枠": [r4((n[2] + 0.004) if n else 0.126), r4(カ上), 0.93, r4(和上 - 0.025)],
                   "向き": "横", "種類": "文", "カッコ": True, "行": []})
        欄.append({"欄ID": q, "設問ID": q, "ページ": p, "枠": [r4(左 - 0.005), r4(和上), r4(右), r4(ys[-1] + 0.003)], "向き": "横", "種類": "文", "行": []})
        前の底[p] = ys[-1]
    見 = ps[0][4]
    if 見:   # 記名欄は見出しの線から（右上の箱はスキャンの外の印で紙と一緒に動かない）
        h = min(見)
        用.insert(0, {"種類": "記名欄", "ページ": 1, "枠": [r4(h[1] - 0.004), r4(h[0] - 0.162), r4(h[1] + 0.61), r4(h[0] - 0.013)]})
    else:
        疑い.append("1 ページ: 見出しの線がなく記名欄が決まらない → 目盛りで読む")
    p, img, 得点, 下, 見, 組 = ps[-1]
    下 = sorted(下, key=lambda b: b[0])
    if len(下) >= 3:
        右の箱 = 下[-1]
        中 = sorted([b for b in 下[:-1] if b[0] > 0.2], key=lambda b: b[1])
        名 = []
        if 下[0][0] < 0.2:
            名.append(("一言欄", 下[0]))
        elif 中:
            l = (min(見)[1] + 0.002) if 見 else 0.05
            名.append(("一言欄", [l, 中[0][1], 中[0][0] - 0.009, 中[-1][3]]))
        if len(中) >= 2:
            名 += [("総得点欄", 中[0]), ("添削者欄", 中[-1])]
        else:
            疑い.append(f"{p} ページ: 総得点欄・添削者欄の箱が決まらない → 目盛りで読む")
        名.append(("講評欄", 右の箱))
        for nm, b in 名:
            用.append({"種類": nm, "ページ": p, "枠": [r4(v) for v in b]})
    else:
        疑い.append(f"{p} ページ: 下の箱（一言・総得点・添削者・講評）が足りない → 目盛りで読む")
    return {"用紙の欄": 用, "欄": 欄}, 疑い


下書きの頭を作る = True   # D-384（モデル分けの検証 試し2 の不具合メモ 2）。--試す では False にして、直しを外すと下書きがないとき止まることを見る


def 下書きの頭(答案: Path) -> dict:
    """答案の 読み取り_下書き.json を読む。まだなければ、案件.json（受付が書いた）から頭（答案ID・課題ID・道具・原本）だけの下書きを書いて返す
    （欄・用紙の欄は空。あなたからの一言・記名は読む時に AI が書く。書かないと 確かめる が形で止める）。D-384: 長文・型 当てる の前に AI が手で頭を書いていた。"""
    pd = 答案 / "読み取り_下書き.json"
    if pd.exists():
        return 読む(pd)
    if not 下書きの頭を作る:
        raise SystemExit(f"答案/{答案.name}/読み取り_下書き.json がない（下書きの頭〈答案ID・課題ID・原本・道具〉を先に書く）")
    案 = 根(答案) / "案件.json"
    if not 案.exists():
        raise SystemExit(f"答案/{答案.name}/読み取り_下書き.json も 案件.json もない（受付の後に使う・手順書 01）")
    行 = [f for f in 読む(案)["ファイル"] if f.get("答案ID") == 答案.name and f.get("種類") == "答案"]
    if len(行) != 1:
        raise SystemExit(f"案件.json に {答案.name} の答案の行が {len(行)} つ（1 つのときだけ下書きの頭を書く）")
    f = 行[0]
    pdf = 根(答案) / f["受領"]
    if SHA(pdf) != f["SHA256"]:
        raise SystemExit(f"{f['受領']} の SHA256 が 案件.json と違う（手順書 02 の A の 1 で止める）")
    下 = {"答案ID": 答案.name, "課題ID": f["課題ID"], "道具": 道具の版(),
         "原本": {"ファイル": f["受領"], "SHA256": f["SHA256"], "ページ数": len(fitz.open(pdf))}, "欄": [], "用紙の欄": []}
    答案.mkdir(parents=True, exist_ok=True)
    書く(pd, 下)
    print(f"下書きの頭を書いた: 答案/{答案.name}/読み取り_下書き.json（答案ID・課題ID・道具・原本。あなたからの一言・記名は読む時に書く・D-384）")
    return 下


def 長文の下書き(答案: Path, 設問: list[str] | None = None, 上書き: bool = False) -> int:
    """1件目の答案の下書きに、長文の用紙の 用紙の欄 と 欄（枠だけ・行は空）を書く。設問は 課題/<課題ID>/基準.json の順（なければ引数）。
    疑いがあれば 1 を返す。この後は 吸いつける → 行 → 作業/枠_p<n>.png で枠を見て直す → 型 作る。"""
    if not 長文の下書きを作る:
        raise SystemExit("長文の下書きは切ってある（長文の下書きを作る = False）")
    pd = 答案 / "読み取り_下書き.json"
    下 = 下書きの頭(答案)   # D-384: なければ 案件.json から頭を書く
    if (答案 / "読み取り.json").exists():
        raise SystemExit("確定した答案には書かない（確定の後は 確定の後に直す.py --欄の枠）")
    if (下.get("用紙の欄") or 下.get("欄")) and not 上書き:
        raise SystemExit("下書きに用紙の欄か欄がある。案で置き換えるときだけ --上書き（読んだ行は消える）")
    if 型のファイル(答案, 下["課題ID"]).exists():
        print(f"！ {型のファイル(答案, 下['課題ID']).relative_to(根(答案))} がある → 2件目からは `型 当てる` を使う（この案は1件目のため）")
    if not 設問:
        基 = 根(答案) / "課題" / 下["課題ID"] / "基準.json"
        if not 基.exists():
            raise SystemExit(f"{基.relative_to(根(答案))} がない。設問IDを前から順に --設問 1-(1),1-(2),… で渡す")
        設問 = [x["設問ID"] for x in 読む(基)["設問"]]
    doc = fitz.open(原本(答案, 下))
    案, 疑い = 長文の枠の案(doc, 設問)
    下["用紙の欄"], 下["欄"] = 案["用紙の欄"], 案["欄"]
    書く(pd, 下)
    print(f"長文の用紙の下書きを書いた: 用紙の欄 {len(案['用紙の欄'])}・欄 {len(案['欄'])}（カッコの欄 {sum(1 for e in 案['欄'] if e.get('カッコ'))}）。"
          "次は 吸いつける → 行 → 作業/枠_p<n>.png で全部の枠を見て直す（カッコの欄の右と上下・和訳の欄の上は読む人が決める・書き足しも見る）→ 型 作る")
    for t in 疑い:
        print("  疑い: " + t)
    return 1 if 疑い else 0


def 吸いつける(答案: Path) -> int:
    """下書きの箱の欄の枠を、まわりの印刷の線の箱の内側に置き直す。前の 用紙の欄 は 作業/吸いつける前_<時刻>.json に残す。
    箱が見つからない欄はそのまま（1 を返す・作業/枠_p<n>.png で見る）。"""
    pd = 答案 / "読み取り_下書き.json"
    if (答案 / "読み取り.json").exists():
        raise SystemExit("確定した答案は 確定の後に直す.py --欄の枠（本人の了承）で直す")
    下 = 読む(pd)
    doc = fitz.open(原本(答案, 下))
    (答案 / "作業").mkdir(exist_ok=True)
    書く(答案 / "作業" / f"吸いつける前_{time.strftime('%Y%m%d_%H%M%S')}.json", {"用紙の欄": 下.get("用紙の欄", [])})
    imgs, 変えた, ない = {}, 0, []
    for u in 下.get("用紙の欄", []):
        if u["種類"] not in 箱の欄:
            continue
        page = doc[u["ページ"] - 1]
        c = 吸いつく箱(imgs.setdefault(u["ページ"], 灰色(page)), u["枠"])
        名 = f"{u['種類']}{'（' + u['設問ID'] + '）' if u.get('設問ID') else ''}（{u['ページ']} ページ）"
        if c is None:
            ない.append(名)
            continue
        新 = 内に置く(c, page.rect.width, page.rect.height)
        if 新 != u["枠"]:
            print(f"{名}: {u['枠']} → {新}")
            u["枠"], 変えた = 新, 変えた + 1
    書く(pd, 下)
    print(f"吸いつけた: {変えた} 欄を変えた。" + ("得点欄を変えたら 行 からやり直す（食い込む得点欄）。" if 変えた else ""))
    for n in ない:
        print(f"  箱が見つからない（そのまま）: {n}。作業/枠_p<n>.png で線のすぐ内側かを見る")
    if 変えた and (答案 / "下書きの記録.json").exists():
        print("  凍結した下書きを変えた: 確かめる の後に `凍結 --作り直した` で凍結し直す")
    return 1 if ない else 0


def 凍結の前に確かめる(フォルダ: Path, 理由: str | None = None) -> dict:
    """コマンドの 凍結 の前: 確かめる が止めなら凍結しない。どうしても止めのまま凍結するときは --止めのまま <理由>（本人に言う・記録に残す）。"""
    if not 止めがあれば凍結しない:
        return {}
    止 = [f"[{x[1]}] {x[2]}" for x in 確かめる(フォルダ) if x[0] == "止める"]
    if 止 and not (理由 or "").strip():
        raise SystemExit("確かめる が止めなので凍結しない（直してから凍結する）:\n  " + "\n  ".join(止))
    return {"止めのまま": {"理由": 理由.strip(), "止め": 止}} if 止 else {}


def 凍結(フォルダ: Path, 作り直した=False, 足す: dict | None = None):
    名 = "読み取り_下書き.json" if (フォルダ / "読み取り_下書き.json").exists() else "資料読み取り_下書き.json"
    p = フォルダ / 名
    if not p.exists():
        raise SystemExit("下書きがない")
    記録p = フォルダ / "下書きの記録.json"
    if 記録p.exists() and not 作り直した:
        前 = 読む(記録p)
        if 前.get("SHA256") != SHA(p):
            raise SystemExit("前に凍結した下書きと違う（凍結の後に下書きを変えた）。作り直したときだけ --作り直した")
    書く(記録p, {"ファイル": 名, "SHA256": SHA(p), "凍結した時刻": time.strftime("%Y-%m-%dT%H:%M:%S"),
               "説明": "AI の下書きの SHA256。本人が確定した後、下書きと確定の差で AI の読み違いを数える。凍結の後に下書きを変えない", **(足す or {})})
    print(f"凍結した: {名} {SHA(p)[:12]}…")


# ---------- 確かめる ----------
def _形():
    import importlib.util
    spec = importlib.util.spec_from_file_location("形式", ここ / "道具" / "形式を確かめる.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m



写しを見る = True   # D-280。--試す では False にして、直しを外すと向きを直した写しで読めない（受付で止まる）ことを見る
_受付の型 = None


def _受付():
    global _受付の型
    if _受付の型 is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("受け付ける", Path(__file__).resolve().parent / "受け付ける.py")
        _受付の型 = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_受付の型)
    return _受付の型

罫線の数を照らす = True   # B1 案6（D-306）: 罫線の数が、同じ課題のほかの答案の同じ欄（最も多い数）より少なければ印（止めない）
照らさない案件の頭 = ("試し_", "予行演習_下見", "開発_確かめ")


def ほかの答案の罫線の数(フォルダ: Path, 課題ID: str) -> dict:
    """B1 案6: 同じ課題のほかの答案（今の案件のほかの答案と、ほかの案件の答案）の 行の位置.json の 罫線の数。{欄ID: [数]}"""
    出 = {}
    案件たち = 根(フォルダ).parent
    for 位p in 案件たち.glob("*/答案/*/行の位置.json"):
        a = 位p.parent
        if a.resolve() == Path(フォルダ).resolve() or a.parent.parent.name.startswith(照らさない案件の頭):
            continue
        下p = a / "読み取り.json" if (a / "読み取り.json").exists() else a / "読み取り_下書き.json"
        try:
            if 読む(下p).get("課題ID") != 課題ID:
                continue
            for k, v in 読む(位p)["欄"].items():
                if v and not v.get("カッコ") and not v.get("手の行") and "罫線の数" in v:   # 手の行（D-345）の 0 本は数えない
                    出.setdefault(k, []).append(v["罫線の数"])
        except Exception:
            continue
    return 出


def ほかの答案の左の外(フォルダ: Path, 課題ID: str) -> dict:
    """D-346: 同じ課題のほかの答案の 行の位置.json の 左の外の行。{欄ID: [[[k, 左, 右], …], …]}"""
    出 = {}
    案件たち = 根(フォルダ).parent
    for 位p in 案件たち.glob("*/答案/*/行の位置.json"):
        a = 位p.parent
        if a.resolve() == Path(フォルダ).resolve() or a.parent.parent.name.startswith(照らさない案件の頭):
            continue
        下p = a / "読み取り.json" if (a / "読み取り.json").exists() else a / "読み取り_下書き.json"
        try:
            if 読む(下p).get("課題ID") != 課題ID:
                continue
            位 = 読む(位p)["欄"]
            持つ = [v["左の外の行"] for v in 位.values() if v and "左の外の行" in v]
            if not 持つ or any(not isinstance(y, list) for o in 持つ for y in o):   # 前の道具で作った 行の位置.json（なし・行の番号だけの形）: その場で測る（書き込まない）
                位 = _左の外をその場で(a)
            for k, v in 位.items():
                if v and "左の外の行" in v:
                    出.setdefault(k, []).append(v["左の外の行"])
        except Exception:
            continue
    return 出


左の外の同じ所 = 0.012   # D-350: 印刷とみなす、枠の左の端から測った字の左の端のずれの上限（ページ割合・約 7pt）。本物の案件の印刷「和訳：」の対 82 で 95% が 0.007 以下・いちばん大きくて 0.010（ページの上の端からだとスキャンのずれで 0.019 まで動く）


def _左の外の測り(img, 下, e, 行たち) -> list:
    """D-346・D-350: 行ごとの枠の左の外の筆跡 [[行の番号, 左の端, 右の端], …]（筆跡が 外の筆跡の下限 を超える行だけ・端は欄の枠の左の端から測る）"""
    出 = []
    for k, r in enumerate(行たち):
        n, 範 = 枠の左の外の筆跡(img, 下, e, [r])
        if n > 外の筆跡の下限:
            出.append([k, round(範[0] - e["枠"][0], 4), round(範[2] - e["枠"][0], 4)])
    return 出


def _同じ左の外(k, x0, x1, o) -> bool:
    """D-350: ほかの答案（か欄）の 左の外の行 o に、同じ行の番号で左右の端もほぼ同じ所があるか（印刷は同じ所に出る・同じ狭い型の枠で
    全員の行の頭が外に出ても、手書きの端はそろわないので印刷とみなさない）。前の形（行の番号だけの並び）は照らさない。"""
    return any(isinstance(y, list) and y[0] == k and abs(y[1] - x0) <= 左の外の同じ所 for y in o)   # 右の端は切り抜きの端から続く所なのでどれもほぼ同じ（見ない）


_左の外の控え: dict = {}


def 試しの一時フォルダ(仕事):
    """D-391: 試しの全部を、この回だけの一時フォルダの中で回す。ほかの答案の罫線の数・左の外（D-306・D-346）は案件の隣のフォルダを見るので、
    作り話の案件をシステムの一時フォルダにじかに作ると、別の回が残した作り話の案件（同じ課題ID）を「ほかの答案」に数えて結果が変わっていた。"""
    import shutil as _sh
    元 = tempfile.tempdir
    基 = tempfile.mkdtemp(prefix="試し_")
    tempfile.tempdir = 基
    try:
        return 仕事()
    finally:
        tempfile.tempdir = 元
        _sh.rmtree(基, ignore_errors=True)


def _左の外をその場で(a: Path) -> dict:
    """D-346: 左の外の行 のない 行の位置.json の答案を、その場で測る（ファイルには書かない・同じ答案は1回だけ）。{欄ID: {"左の外の行": [...]}}"""
    鍵 = str(Path(a).resolve())
    if 鍵 in _左の外の控え:
        return _左の外の控え[鍵]
    出 = {}
    try:
        下 = 読む(a / "読み取り.json" if (a / "読み取り.json").exists() else a / "読み取り_下書き.json")
        位 = 読む(a / "行の位置.json")["欄"]
        doc = fitz.open(根(a) / 下["原本"]["ファイル"])
        imgs = {}
        for e in 下["欄"]:
            v = 位.get(e["欄ID"])
            if e.get("種類") == "文" and v and v.get("行") and not e.get("カッコ") and e["ページ"] <= len(doc):
                img = imgs.setdefault(e["ページ"], 灰色(doc[e["ページ"] - 1]))
                出[e["欄ID"]] = {"左の外の行": _左の外の測り(img, 下, e, v["行"])}
    except Exception:
        出 = {}
    _左の外の控え[鍵] = 出
    return 出


def 罫線の数の印(フォルダ: Path, d: dict | None = None, 位置: dict | None = None) -> list[str]:
    """B1 案6（D-306）: 罫線の数が、同じ課題のほかの答案の同じ欄の最頻より少ない文の欄の印の文。確かめる（読み取りのすぐ後）と
    警告の一覧を作る.py（案件の全部の答案を読んだ後・その時に読み終わった答案と照らし直す）の両方が使う。"""
    フォルダ = Path(フォルダ)
    if not 罫線の数を照らす:
        return []
    if d is None:
        p = フォルダ / "読み取り.json" if (フォルダ / "読み取り.json").exists() else フォルダ / "読み取り_下書き.json"
        if not p.exists():
            return []
        d = 読む(p)
    if 位置 is None:
        if not (フォルダ / "行の位置.json").exists():
            return []
        位置 = 読む(フォルダ / "行の位置.json")["欄"]
    ほか = ほかの答案の罫線の数(フォルダ, d.get("課題ID"))
    出 = []
    for e in d.get("欄", []):
        vv = 位置.get(e["欄ID"])
        if ほか.get(e["欄ID"]) and e.get("種類") == "文" and vv and not vv.get("カッコ") and not vv.get("手の行") and not e.get("マス目"):
            数たち = ほか[e["欄ID"]]
            M = max(set(数たち), key=lambda n: (数たち.count(n), n))
            if vv.get("罫線の数", 0) < M:
                出.append(f"欄 {e['欄ID']}: 罫線が {vv.get('罫線の数', 0)} 本（同じ課題のほかの答案 {len(数たち)} 件の同じ欄は多くが {M} 本）。"
                         "罫線が薄いか消えている所の行の切り抜き（帯が字の半分から始まる・下の空いた行が入る）を見て、ずれていれば読み取りで聞く")
    return 出


罫線のない欄も傾きを言う = True   # D-311。--試す では False にして、直しを外すと罫線 0 本の欄が「傾き」と言わないことを見る
下線1本の消し線も除く = True   # D-312。--試す では False にして、直しを外すと消し線が罫線のまま止まることを見る
行の位置の原本も照らす = True   # D-307: 傾きや逆さの写しを作り直した後に、古い原本で作った帯で黙って通らない


型を通したかも見る = True   # D-329（2026-12-10 の不具合メモ 6: 黄金_04 の2件目の答案12 が 型 作る／当てる を通さなかった）。--試す では False


def 型を通していない印(フォルダ: Path, d: dict) -> list[str]:
    """同じ案件に同じ課題の答案がほかにあるのに、用紙の型がない・この答案が型から写していない（作業/型の疑い.json がない）なら、その文。"""
    if not 型を通したかも見る:
        return []
    根d = 根(フォルダ)
    ほか = [p.parent.name for p in (根d / "答案").glob("*/読み取り_下書き.json")
            if p.parent.name != フォルダ.name and (_j := _読めれば(p)) and _j.get("課題ID") == d.get("課題ID")]
    if not ほか:
        return []
    型p = 型のファイル(フォルダ, d["課題ID"])
    if not 型p.exists():
        return [f"同じ課題の答案がほかに {len(ほか)} 件あるのに 課題/{d['課題ID']}/用紙の型.json がない。1件目で `吸いつける` → `型 作る`、2件目から `型 当てる`"
                "（手順書 02 の A の 3。全部の答案が傾いていて型が作れないときは印のまま進み、記録に書く）"]
    型 = _読めれば(型p) or {}
    if 型.get("作った答案") != フォルダ.name and not (フォルダ / "作業" / 型の疑いのファイル名).exists():
        return [f"課題/{d['課題ID']}/用紙の型.json（{型.get('作った答案')} から作った）があるのに、この答案は `型 当てる` を通していない（作業/{型の疑いのファイル名} がない）。"
                "`型 当てる 答案/<答案ID> --上書き` で写し、疑いを見てから枠を生徒の字に合わせる"]
    return []


def 型の答案の欄の印(フォルダ: Path) -> list[str]:
    """型 当てる で写した箱が線から離れたページ（作業/型の疑い.json の 答案の欄を見るページ）: 答案の欄も同じだけずれうる（D-324 追い）。"""
    j = _読めれば(フォルダ / "作業" / 型の疑いのファイル名) or {}
    return [f"{x['ページ']} ページ: 型を当てたとき、"
            + (f"小問番号の印刷の字が型の答案より {x['差']}pt 動いていた（小問番号の枠は動かした・D-383）。" if x.get("理由") == "小問番号"
               else f"写した箱の欄が線から最大 {x['差']}pt 離れていた。")
            + f"答案の欄（解答欄・カッコの欄）の枠も同じだけずれうる → 作業/枠_p{x['ページ']}.png で線と字に合わせて見る（直したら印のまま進む）"
            for x in j.get("答案の欄を見るページ", [])]


def _読めれば(p: Path):
    try:
        return 読む(p)
    except Exception:
        return None


def 確かめる(フォルダ: Path) -> list[tuple[str, str, str]]:
    出 = []
    止 = lambda 決, 何: 出.append(("止める", 決, 何))
    印 = lambda 決, 何: 出.append(("印", 決, 何))
    形 = _形()
    左の外のほか = None   # D-346
    if (フォルダ / "読み取り_下書き.json").exists():
        d = 読む(フォルダ / "読み取り_下書き.json")
        for e in 形.確かめる("読み取り", d):
            止("形", e)
        if 出:
            return 出
        pdf = 原本(フォルダ, d)
        if not pdf.exists():
            止("原本", f"{d['原本']['ファイル']} がない")
            return 出
        if SHA(pdf) != d["原本"]["SHA256"]:
            止("原本", "原本の SHA256 が違う（受領/ を上書きしていないか本人に聞く・止めのまま・手順書 02 の落ちたとき）")
        受付 = 根(フォルダ) / "案件.json"   # 受付（手順書 01）の記録と食い違わない（確認画面は 課題ID で答案を分ける・A-2）
        if 受付.exists():
            記 = [x for x in 読む(受付)["ファイル"] if x.get("答案ID") == フォルダ.name]
            if not 記:
                止("受付", f"{フォルダ.name} は受付の記録（案件.json）にない")
            elif 記[0]["課題ID"] != d.get("課題ID"):
                止("受付", f"受付の記録では 課題ID {記[0]['課題ID']}（下書きは {d.get('課題ID')}）")
            elif 写しを見る:   # D-280: 受付が向きを直した写し（読む写し）を書いていれば、その写しで読んだか・写しが原本＋回転と合うか
                for e in _受付().写しを確かめる(根(フォルダ), 記[0], d["原本"]["ファイル"]):
                    止("受付", e)
            elif 記[0]["受領"] != d["原本"]["ファイル"]:
                止("受付", f"受付の記録では 原本 {記[0]['受領']}（下書きは {d['原本']['ファイル']}）")
        if len(fitz.open(pdf)) != d["原本"]["ページ数"]:
            止("原本", "ページ数が違う")
        ID = [e["欄ID"] for e in d["欄"]]
        for x in sorted({x for x in ID if ID.count(x) > 1}):
            止("欄", f"欄ID {x} が重なっている")
        位置 = 読む(フォルダ / "行の位置.json")["欄"] if (フォルダ / "行の位置.json").exists() else None
        if 位置 is None:
            止("行の位置", "行の位置.json がない（行 を先に）")
        elif 行の位置の原本も照らす and (o := 読む(フォルダ / "行の位置.json").get("原本のSHA256")) and o != SHA(pdf):   # D-307
            止("行の位置", "行の位置.json が今の原本（読む写し）で作った物でない（写しを作り直した後か）→ 行 からやり直す")
        doc = fitz.open(pdf)
        imgs = {}
        頁の傾き = {}   # D-311: ページごとに、罫線のある文の欄でいちばん傾いた (向きつきの度, 欄ID)
        if 位置 is not None and 罫線のない欄も傾きを言う:
            for e2 in d["欄"]:
                v2 = 位置.get(e2["欄ID"])
                if e2["種類"] == "文" and v2 and not v2.get("カッコ") and v2.get("行") and v2.get("罫線の数", 0) >= 2 and 1 <= e2["ページ"] <= len(doc):
                    pr2 = doc[e2["ページ"] - 1].rect
                    θ2 = 傾きの向き * math.degrees(math.atan(v2["行"][0]["下"][1] * pr2.height / pr2.width))
                    if abs(θ2) > abs(頁の傾き.get(e2["ページ"], (0.0, ""))[0]):
                        頁の傾き[e2["ページ"]] = (θ2, e2["欄ID"])
        if 位置 is not None:   # B1 案6（D-306）
            for 文 in 罫線の数の印(フォルダ, d, 位置):
                印("罫線の数", 文)
        for e in d["欄"]:
            どこ = f"欄 {e['欄ID']}"
            for a in e.get("あやしい", []):
                if not (0 <= a["行"] < len(e["行"])) or not (0 <= a["字"][0] < a["字"][1] <= len(e["行"][a["行"]])):
                    止("あやしい", f"{どこ}: 行 {a['行']} の字 {a['字']} が行の外")
            if e["種類"] == "文" and 位置 is not None:
                v = 位置.get(e["欄ID"])
                if e.get("手の行") and 手の行も使う:   # D-345
                    x = 手の行の形(e)
                    if x:
                        止("手の行", f"{どこ}: {x}")
                    elif not (v and v.get("手の行")):
                        止("行の位置", f"{どこ}: 手の行 を書いたのに 行の位置.json がそれで作られていない（行・切り抜き からやり直す）")
                    else:
                        印("手の行", f"{どこ}: 行の帯 {len(e['手の行'])} 本は AI が手で書いた（道具が罫線と筆跡から作れなかった）。作業/枠_p{e['ページ']}.png で、"
                                   "帯が行の字を上下に切らずに 1 行ずつ包むかを見る。切り抜きの外の止めが出たら帯を直す")
                if not v:
                    止("行の位置", f"{どこ}: 行の位置がない")
                elif v["筆跡のある行数"] != len(e["行"]):
                    止("行の数", f"{どこ}: 読み取り {len(e['行'])} 行・筆跡のある行 {v['筆跡のある行数']} 行（行の抜けか、余分な行。切り抜きを見直す）")
                for k, t in enumerate(e["行"]):
                    if not t.strip():
                        止("行の数", f"{どこ}: {k + 1} 行目が空")
                if v and v.get("枠の端にかかる印刷の行") and カッコの行を字の並びで:   # D-249
                    止("カッコの枠", f"{どこ}: 枠の上か下の端が印刷の字の行（ページの高さの {v['枠の端にかかる印刷の行']}）にかかる。行の数が枠のわずかな差で変わるので、"
                                    "枠の上下を印刷の行と行の間（カッコの上下の端の外）で取り直して 行 からやり直す（手順書 02 の カッコの欄）")
                if v and not v.get("カッコ") and v.get("行") and 傾いた薄い線も探す:   # D-249: 罫線の傾き（傾きの上限 を越えると、行の切り抜きが隣の行を大きく含む）
                    pr = doc[e["ページ"] - 1].rect
                    向き度 = 傾きの向き * math.degrees(math.atan(v["行"][0]["下"][1] * pr.height / pr.width))
                    度 = abs(向き度)
                    if 度 > 傾きの上限:
                        止("傾き", f"{どこ}: 罫線が {度:.1f} 度傾く（道具が扱えるのは {傾きの上限:.0f} 度まで）。行の切り抜きが隣の行を含み読み違えやすいので、"
                                  "本人に聞く（スキャンし直してもらう・手順書 02 の 行の数が合わない）。スキャンし直してもらえないときは、受付.json のこの答案の行に "
                                  f"\"傾きを直すページ\": {{\"{e['ページ']}\": {向き度:.1f}}} を書いて受け付け直し、写しで 画像 からやり直す（D-307）")
                t = 頁の傾き.get(e["ページ"])
                if v and not v.get("カッコ") and not v.get("手の行") and v.get("罫線の数", 0) == 0 and t and abs(t[0]) > 傾きの上限:   # D-311（C1 単元別の 1）
                    止("傾き", f"{どこ}: 罫線が見つからない（0 本）。同じページの欄 {t[1]} の罫線が {abs(t[0]):.1f} 度傾く（道具が扱えるのは {傾きの上限:.0f} 度まで）ので、"
                              "傾きで罫線を探せなかったらしい。本人に聞く（スキャンし直してもらう）。スキャンし直してもらえないときは、受付.json のこの答案の行に "
                              f"\"傾きを直すページ\": {{\"{e['ページ']}\": {t[0]:.1f}}} を書いて受け付け直し、写しで 画像 からやり直す（D-307・D-311）")
                if v and v.get("小さい2行") and 小さい2行も分ける:   # B1 案3（D-305）: 分けた欄には必ず印
                    印("小さい2行", f"{どこ}: {'・'.join(f'{n}〜{n + 1}' for n in v['小さい2行'])} 行目は、1つの罫線の間に小さく2行あるらしいので道具が2行に分けた。"
                                 "行の切り抜きで、境が字の間か（字の上下が切れていないか）を見る。切れていれば読み取りで聞く")
                if v:   # 行の切り抜きに入らない筆跡（行にならなかった短い書き込み・欄の上下の書き込み）を見落とさない（D-038）
                    img = imgs.setdefault(e["ページ"], 灰色(doc[e["ページ"] - 1]))
                    if v.get("薄い字のしきい") and 薄い字も読む:   # B1 案4（D-304）: 行を数えた時と同じしきいで切り抜きの外も数える
                        img = 濃くした灰色(img, v["薄い字のしきい"])
                        印("薄い字", f"{どこ}: 鉛筆の字が薄い欄（128 より明るい）なので、紙の 75%（{v['薄い字のしきい']}）より暗い画素を字として行を数えた。確認画面で字を見る")
                    外, 範囲 = 切り抜きの外の筆跡(img, e["枠"], [行の枠(e["枠"], r) for r in v["行"]] + 欄の除く(d, e), 短い線=bool(e.get("マス目")), 右から=印刷の右(e),
                                       除く=欄の除く(d, e))
                    if 外 > 外の筆跡の下限 and 尾を数えない:   # 止まりそうなときだけ、行の字の下へ垂れた尾を引いて数え直す（D-207）
                        外, 範囲 = 切り抜きの外の筆跡(img, e["枠"], [行の枠(e["枠"], r) for r in v["行"]] + 欄の除く(d, e), 短い線=bool(e.get("マス目")), 右から=印刷の右(e),
                                           除く=欄の除く(d, e), 尾=行の字の尾(img, e["枠"], v["行"]))
                    if 外 > 外の筆跡の下限:
                        止("切り抜きの外", f"{どこ}: 行の切り抜きの外に筆跡が {外}（範囲 {範囲}）。行なら枠を直して作り直す（行・切り抜き からやり直す）。"
                                       "生徒の注記（矢印・語順の指示・短い書き込み）なら 注記 に足して 行 からやり直す")
                    if 下の外も見る and v.get("罫線の数", 0) >= 2 and not e.get("マス目"):
                        外, 範囲 = 枠の下の外の筆跡(img, d, e)
                        if 外 > 外の筆跡の下限:
                            止("枠の下の外", f"{どこ}: 欄の枠の下の外へ、行の形の筆跡が続く {外}（範囲 {範囲}）。最後の罫線の下に書いた行なら、"
                                          "枠の下をその字の下まで広げて 行・切り抜き からやり直す（行は道具が作る・D-169）。生徒の注記なら 注記 に足して 行 からやり直す")
                    if 上の書き足しも見る and v.get("罫線の数", 0) >= 2 and not e.get("マス目") and not e.get("カッコ") and v["行"]:   # D-285（C6 ②）
                        上 = 最初の罫線の上の印(img, d, e, v["行"])
                        if 上:
                            印("最初の罫線の上", f"{どこ}: 最初の罫線の上に行の形の筆跡の塊が {上[0]} つ（ページの高さの {上[1][0]}〜{上[1][1]}・行の位置の帯はそれより少ない）。"
                                            "最初の罫線の上に書き足した行なら、枠の上をその字の上まで広げて 行・切り抜き からやり直す（行は道具が塊ごとに作る・手順書 02 の A-3）。"
                                            "印刷・上のほかの欄の字なら、そのままでよい（画像で見る）")
                    if 罫線の下の続きも見る and v.get("罫線の数", 0) >= 2 and not e.get("マス目") and not e.get("カッコ"):   # D-226
                        線s = 罫線を探す(img, e["枠"], 右から=印刷の右(e), 除く=欄の除く(d, e))
                        pitch = sorted(b[0] - a_[0] for a_, b in zip(線s, 線s[1:]))[(len(線s) - 1) // 2] if len(線s) >= 2 else None
                        if pitch:
                            xm = (e["枠"][0] + e["枠"][2]) / 2
                            下行 = v["行"] and 線のy(v["行"][-1]["下"], xm) > 線のy(線s[-1], xm) + 0.15 * pitch
                            ほか = [b["枠"][1] for b in d.get("用紙の欄", []) + d["欄"] if b is not e and b.get("ページ") == e["ページ"] and b["枠"][0] < e["枠"][2]
                                  and b["枠"][2] > e["枠"][0] and b["枠"][1] >= e["枠"][3] - 0.003]
                            n, 底 = 罫線の下の離れた筆跡(img, e["枠"], 線s[-1], pitch, 欄の除く(d, e), min([0.97] + ほか + ([足(img)[1]] if 足(img) else [])))
                            if e.get("罫線の下の続き") and not 下行:
                                止("罫線の下の続き", f"{どこ}: 罫線の下の続き と書いたが、最後の罫線のすぐ下に筆跡がない（{n} 画素。書き足しでなければ消す）")
                            elif not 下行 and n > 離れた筆跡の下限:
                                印("罫線の下の筆跡", f"{どこ}: 最後の罫線のすぐ下に、上の字の尾でない筆跡か印刷 {n}（印刷なら 印刷 に書いてよい。生徒の続きの字なら、行に書いて欄に "
                                                f"\"罫線の下の続き\": true を足し 行 からやり直す・手順書 02 の 7。読み落としていないか画像で見る）")
                    if 左の外も見る and v["行"] and not e.get("カッコ"):   # D-346
                        if 左の外のほか is None:
                            左の外のほか = ほかの答案の左の外(フォルダ, d.get("課題ID", ""))
                        ほ = 左の外のほか.get(e["欄ID"], [])
                        if not ほ:   # 同じ課題のほかの答案がない（1人だけの講座）: 同じ答案のほかの文の欄と照らす（設問ごとの「和訳：」）
                            自 = _左の外をその場で(フォルダ)
                            ほ = [x["左の外の行"] for k2, x in 自.items() if k2 != e["欄ID"]] if len(自) >= 4 else []
                        残 = [k for k, x0, x1 in _左の外の測り(img, d, e, v["行"])
                             if not (ほ and sum(_同じ左の外(k, x0, x1, o) for o in ほ) >= max(1, len(ほ) / 2))]   # ほかの答案（なければ同じ答案のほかの欄）の半分以上にもある所は印刷（「和訳：」など）
                        if 残:
                            印("枠の左の外", f"{どこ}: {'・'.join(str(k + 1) for k in 残)} 行目の枠の左の外へ、行の高さで筆跡が続く（同じ課題のほかの答案 {len(ほ)} にはその所の字がない）。"
                                          "その行の頭の字（書き出しの語）が読み取りに入っているか、ページの絵で見る（読み落としなら枠を左へ広げて 行・切り抜き からやり直す）")
                    if 右の外も見る and v["行"]:
                        外, 範囲 = 枠の右の外の筆跡(img, d, e, v["行"])
                        if 外 > 外の筆跡の下限:
                            # 止めでなく印: 了承済みの 11-19 の13件のうち5件で行の終わりの字が枠の外へ続いていたが、読み取りには入っていた
                            # （AI はページの絵でも読む）。読み落としは作業スクリプトの狭い型のとき（名大英語特講）。止めると要らない手戻りが多い
                            印("枠の右の外", f"{どこ}: 欄の枠の右の外（ほかの欄・得点欄の手前まで）へ、行の高さで筆跡が続く {外}（範囲 {範囲}）。"
                                          "その行の終わりの字が読み取りに入っているか、ページの絵で見る（読み落としなら枠を右へ広げて 行・切り抜き からやり直す）")
            if e["種類"] == "空欄":
                if e["行"]:
                    止("空欄", f"{どこ}: 空欄なのに行がある")
                img = imgs.setdefault(e["ページ"], 灰色(doc[e["ページ"] - 1]))
                b = e["枠"]
                黒 = sum(1 for y in range(int(b[1] * img.h) + 6, int(b[3] * img.h) - 6, 2)
                        for x in range(int(b[0] * img.w) + 6, int(b[2] * img.w) - 6, 2) if img(x, y) < 128)
                if 黒 > 400:
                    印("空欄", f"{どこ}: 空欄と読んだが、枠の中に黒い所が {黒}（罫線か書き込みか、切り抜きで見直す）")
            if e["種類"] in ("文", "記号") and not e["行"]:
                止("空欄", f"{どこ}: 行がない（白紙なら種類を 空欄 に）")
        if 欄のないページも見る:   # 想定の表の 答案-白紙のページ（D-177）: 欄も用紙の欄もないページに書いた続きを読み落とさない
            載る = {e["ページ"] for e in d["欄"]} | {u["ページ"] for u in d.get("用紙の欄", [])}
            for i in range(len(doc)):
                if i + 1 in 載る:
                    continue
                img = imgs.setdefault(i + 1, 灰色(doc[i]))
                黒 = sum(1 for y in range(int(0.03 * img.h), int(0.97 * img.h), 2)
                        for x in range(int(0.03 * img.w), int(0.97 * img.w), 2) if img(x, y) < 128)
                if 黒 > 欄のないページの下限:
                    印("欄のないページ", f"{i + 1} ページに欄も用紙の欄もないが、黒い所が {黒}。答えの続き・書き足しなら欄に足して読む"
                                    "（欄ID と設問ID を付ける）。問題の印刷・白紙に写った汚れならそのまま")
        種類 = {u["種類"] for u in d["用紙の欄"]}
        for k in ("一言欄", "講評欄", "記名欄"):
            if k not in 種類:
                印("用紙の欄", f"{k} の枠がない")
        if 欄の枠の線を見る:   # 講評欄などの枠が印刷の線の外まで広い（今週の不具合メモ 14・D-250）: 組版で止まる前に、02 の C で本人に渡す前に気づく
            for 重さ, _, 中身 in 用紙の欄の線(doc, d.get("用紙の欄", []), imgs):
                (止 if 重さ == "止める" else 印)("用紙の欄の線", 中身)
        if 枠のずれを見る:   # 箱の欄の枠が印刷の線からずれた（今週の不具合メモ 15・D-259）: 写した枠・目盛りで読んだ枠のずれを、本人に渡す前に気づく
            for _, 中身 in 用紙の欄のずれ(doc, d.get("用紙の欄", []), imgs):
                印("用紙の欄のずれ", 中身)
        if "記名" not in d:
            印("記名", "記名（氏名・講座）がない（続きのページの見出しに要る・R-83）")
        # 生徒の注記（D-067）: 枠で検査を黙らせる抜け道にしない（文が空・欄にない・ページの外・枠に筆跡がない）
        注 = d.get("注記", [])
        NID = [k["注記ID"] for k in 注]
        for x in sorted({x for x in NID if NID.count(x) > 1}):
            止("注記", f"注記ID {x} が重なっている")
        欄たち = {e["欄ID"] for e in d["欄"]}
        for k in 注:
            どこ = f"注記 {k['注記ID']}"
            if not k["文"].strip():
                止("注記", f"{どこ}: 文が空（矢印や印だけでも ［矢印: …］ のように書く）")
            if k["ページ"] > d["原本"]["ページ数"]:
                止("注記", f"{どこ}: {k['ページ']} ページは原本にない")
                continue
            b = k["枠"]
            if not (b[0] < b[2] and b[1] < b[3]):
                止("注記", f"{どこ}: 枠 {b} の向きが逆")
                continue
            if k.get("欄ID") is not None and k["欄ID"] not in 欄たち:
                止("注記", f"{どこ}: 欄ID {k['欄ID']} は欄にない")
            if k["種類"] == "直し" and k.get("欄ID") is None:
                止("注記", f"{どこ}: 直し には 欄ID を付ける（採点がその設問で生かすため）")
            img = imgs.setdefault(k["ページ"], 灰色(doc[k["ページ"] - 1]))
            黒 = sum(1 for y in range(int(b[1] * img.h), int(b[3] * img.h), 2) for x in range(int(b[0] * img.w), int(b[2] * img.w), 2) if img(x, y) < 128)
            if 黒 < 10:
                止("注記", f"{どこ}: 枠の中に筆跡がほとんどない（{黒}）。枠の位置を見直す")
        if 位置 is not None and 除いた注記(d) != 読む(フォルダ / "行の位置.json").get("除いた注記", []):
            止("行の位置", "注記が 行の位置.json を作った後に変わった（行・切り抜き からやり直す）")
        # 用紙の欄の得点欄・小問番号には設問ID が要る（組版が設問ごとに引く。なければ組版で落ちる・A-12 予行演習・D-096）
        設問たち = {e["設問ID"] for e in d["欄"]}
        for u in d.get("用紙の欄", []):
            if u["種類"] in ("得点欄", "小問番号") and u.get("設問ID") not in 設問たち:
                止("形", f"用紙の欄 {u['種類']}（{u['ページ']}ページ {u['枠']}）: 設問ID {u.get('設問ID')} が欄の設問ID にない（得点欄・小問番号には設問ID を書く）")
        # 小問番号の枠は設問ごと（組版が判定印を横に置く。なければ 06 で止まり、本人の確定の後に直すことになる・黄金の読解法・D-240）。
        # 1つも書いていない下書き（作り話など）は見ない
        番号たち = {u.get("設問ID") for u in d.get("用紙の欄", []) if u["種類"] == "小問番号"}
        if 小問番号も見る and 番号たち:
            for x in sorted(設問たち - 番号たち):
                止("形", f"設問 {x}: 用紙の欄 に小問番号の枠がない（小問番号は設問ごとに書く。大問の四角だけでは足りない）")
        if 欄と小問番号も見る:   # D-282: 欄・設問ID・ページと小問番号の枠の位置を照らす（取り違え・ページ違い・枠の写し違い）
            for x in 欄と小問番号(d):
                止("欄と小問番号", x)
        # 1つの得点欄は1つの設問（A-12 の ⑰・D-114）。得点欄のある用紙で、得点欄のない設問は小計を刷る所がない（1つの得点欄を小問で
        # 分け合う用紙は、分け合う小問を1つの設問にまとめ、欄を <設問ID>-<小問>-<n> に分ける・手順書 02・D-101・D-102）。
        # 1つの設問に得点欄が2つなら、得点欄ごとに設問を分ける（小計を2回刷らない）
        # D-283（C6 D2 の 2・H9）: 同じ種類・ページ・設問ID の用紙の欄が重なって2つある（写し違い・2回書いた）なら止める。
        # 組版は1つ目だけ・または2回刷る（今は得点欄のほかは黙って通っていた）。重ならない2つ（D-114 の得点欄2つ）は今までどおり
        if 用紙の欄の重なりも見る:
            欄たち_ = d.get("用紙の欄", [])
            for i, a in enumerate(欄たち_):
                for b in 欄たち_[i + 1:]:
                    if (a.get("種類"), a.get("ページ"), a.get("設問ID")) != (b.get("種類"), b.get("ページ"), b.get("設問ID")):
                        continue
                    fa, fb = a.get("枠") or [0, 0, 0, 0], b.get("枠") or [0, 0, 0, 0]
                    if min(fa[2], fb[2]) > max(fa[0], fb[0]) and min(fa[3], fb[3]) > max(fa[1], fb[1]):
                        止("用紙の欄", f"用紙の欄 {a.get('種類')}（{a.get('ページ')}ページ{'・設問 ' + str(a.get('設問ID')) if a.get('設問ID') else ''}）が"
                                     f"2つ重なっている（{fa} と {fb}）→ 1つを消す（同じ欄を2回書いた）")
        得点欄の数 = {}
        for u in d.get("用紙の欄", []):
            if u["種類"] == "得点欄":
                得点欄の数[u.get("設問ID")] = 得点欄の数.get(u.get("設問ID"), 0) + 1
        if 得点欄の数:
            # 止めずに印（D-093 の止めずに下げる）: まとめられない用紙でも進め、本人が警告の一覧で見る。組版はその設問の小計を原本に刷らない
            for s in sorted(設問たち - set(得点欄の数)):
                印("得点欄", f"設問 {s} に得点欄がない（ほかの設問にはある）。小計を原本に刷る所がない。1つの得点欄を小問で分け合う用紙なら、"
                       "分け合う小問を1つの設問にまとめ、欄ID を <設問ID>-<小問>-<n> にする（手順書 02・D-101・D-114）。得点欄を書き落としたなら足す")
            for s, n in sorted(得点欄の数.items()):
                if n > 1 and s in 設問たち:
                    印("得点欄", f"設問 {s} に得点欄が {n} つある（小計を {n} 回刷る）。得点欄ごとに設問を分けられるなら分ける（D-114）")
        # 行の頭の印刷（A-12 予行演習・D-096）: 行の番号が行の中・右の端が欄の枠の中・文がある・1行に1つ
        for e in d["欄"]:
            見た = set()
            for q in e.get("行の頭の印刷", []):
                どこ = f"欄 {e['欄ID']} の行の頭の印刷（行 {q.get('行')}）"
                if not str(q.get("文", "")).strip():
                    止("印刷", f"{どこ}: 文が空（印刷の字をそのまま書く）")
                if not (isinstance(q.get("行"), int) and 0 <= q["行"] < len(e["行"])):
                    止("印刷", f"{どこ}: 行が欄の行の中にない（0 から {len(e['行']) - 1}）")
                if not (e["枠"][0] < q.get("右", -1) < e["枠"][2]):
                    止("印刷", f"{どこ}: 右の端 {q.get('右')} が欄の枠 {e['枠']} の左右の間にない")
                if q.get("行") in 見た:
                    止("印刷", f"{どこ}: 同じ行に2つある")
                見た.add(q.get("行"))
        # 行の終わりの印刷（カッコの欄の英文の行の右の【 】の指示・D-249）: カッコの欄だけ・行の番号が行の中・英字がない・欄の枠の中・小さい・黒い所がある・1行に1つ
        for e in d["欄"]:
            見た = set()
            for q in e.get("行の終わりの印刷", []):
                どこ = f"欄 {e['欄ID']} の行の終わりの印刷（行 {q.get('行')}）"
                b, f = q.get("枠", [0, 0, 0, 0]), e["枠"]
                if not e.get("カッコ"):
                    止("印刷", f"{どこ}: カッコの欄だけに書く（ほかの欄の印刷は 印刷 か 行の頭の印刷）")
                if not str(q.get("文", "")).strip():
                    止("印刷", f"{どこ}: 文が空（印刷の字をそのまま書く）")
                if re.search(r"[A-Za-z]", str(q.get("文", ""))):
                    止("印刷", f"{どこ}: 文に英字がある（英文の語は行に書く。囲むのは【 】の指示だけ）")
                if not (isinstance(q.get("行"), int) and 0 <= q["行"] < len(e["行"])):
                    止("印刷", f"{どこ}: 行が欄の行の中にない（0 から {len(e['行']) - 1}）")
                if not (b[0] < b[2] and b[1] < b[3]) or not (f[0] <= b[0] and f[1] <= b[1] and b[2] <= f[2] and b[3] <= f[3]):
                    止("印刷", f"{どこ}: 枠 {b} が欄の枠 {f} の外か向きが逆")
                elif b[2] - b[0] > 0.3 or b[3] - b[1] > 0.03:
                    止("印刷", f"{どこ}: 枠 {b} が大きすぎる（指示の字だけを囲む・横 0.3・縦 0.03 まで）")
                else:
                    img = imgs.setdefault(e["ページ"], 灰色(doc[e["ページ"] - 1]))
                    if sum(1 for y in range(int(b[1] * img.h), int(b[3] * img.h), 2) for x in range(int(b[0] * img.w), int(b[2] * img.w), 2) if img(x, y) < 128) < 10:
                        止("印刷", f"{どこ}: 枠の中に黒い所がほとんどない。枠の位置を見直す")
                if q.get("行") in 見た:
                    止("印刷", f"{どこ}: 同じ行に2つある")
                見た.add(q.get("行"))
        # 欄の中の印刷（マス目の行の間の「60字」など・不具合メモ 2）: 検査を黙らせる抜け道にしない
        #   文がある・欄の枠の中・小さい（横 0.08・縦 0.025 まで）・黒い所がある・行（上下の罫線の間）にかからない
        for e in d["欄"]:
            for i, q in enumerate(e.get("印刷", [])):
                どこ = f"欄 {e['欄ID']} の印刷 {i + 1}"
                b, f = q["枠"], e["枠"]
                if not q["文"].strip():
                    止("印刷", f"{どこ}: 文が空（印刷の字をそのまま書く。例 60字）")
                if not (b[0] < b[2] and b[1] < b[3]):
                    止("印刷", f"{どこ}: 枠 {b} の向きが逆")
                    continue
                if not (f[0] <= b[0] and f[1] <= b[1] and b[2] <= f[2] and b[3] <= f[3]):
                    止("印刷", f"{どこ}: 枠 {b} が欄の枠 {f} の外")
                if b[2] - b[0] > 0.08 or b[3] - b[1] > 0.025:
                    止("印刷", f"{どこ}: 枠 {b} が大きすぎる（印刷の字だけを囲む・横 0.08・縦 0.025 まで）")
                img = imgs.setdefault(e["ページ"], 灰色(doc[e["ページ"] - 1]))
                黒 = sum(1 for y in range(int(b[1] * img.h), int(b[3] * img.h), 2) for x in range(int(b[0] * img.w), int(b[2] * img.w), 2) if img(x, y) < 128)
                if 黒 < 10:
                    止("印刷", f"{どこ}: 枠の中に黒い所がほとんどない（{黒}）。枠の位置を見直す")
                v = (位置 or {}).get(e["欄ID"])
                for r in (v or {}).get("行", []):
                    上 = min(線のy(r["上"], b[0]), 線のy(r["上"], b[2]))
                    下 = max(線のy(r["下"], b[0]), 線のy(r["下"], b[2]))
                    if b[1] < 下 - 0.002 and 上 + 0.002 < b[3]:
                        止("印刷", f"{どこ}: 枠 {b} が行（上下の罫線の間）にかかる。印刷は行の外の字だけ")
                        break
        if 位置 is not None:
            記 = 読む(フォルダ / "行の位置.json")
            if 除いた印刷(d) != 記.get("除いた印刷", {}) or sorted(e["欄ID"] for e in d["欄"] if e.get("マス目")) != 記.get("マス目", []) \
                    or sorted(e["欄ID"] for e in d["欄"] if e.get("カッコ")) != 記.get("カッコ", []) \
                    or (手の行も使う and {e["欄ID"]: e["手の行"] for e in d["欄"] if e.get("手の行")} != 記.get("手の行", {})):
                止("行の位置", "欄の 印刷・マス目・カッコ・手の行 が 行の位置.json を作った後に変わった（行・切り抜き からやり直す）")
        # カッコの欄（今週の不具合メモ 10・A-11）: 印刷の英文に生徒のカッコを入れた文。カッコと読めない字の印のほかは印刷のまま
        for e in d["欄"]:
            if not e.get("カッコ"):
                continue
            どこ = f"欄 {e['欄ID']}"
            if e["種類"] != "文":
                止("カッコ", f"{どこ}: カッコの欄の種類は 文（カッコを書いていなくても、印刷の英文をそのまま書く。空欄にしない）")
            if e["欄ID"] != f"{e['設問ID']}-カッコ":
                止("カッコ", f"{どこ}: 欄ID は {e['設問ID']}-カッコ（設問ID は和訳の欄と同じ）")
            if not any(x["設問ID"] == e["設問ID"] and not x.get("カッコ") for x in d["欄"]):
                印("カッコ", f"{どこ}: 同じ設問ID の和訳の欄がない（設問ID の書き違いでないか）")
            for li, t in enumerate(e["行"]):
                ほか = sorted(set(re.findall(r"[（）［］〈〉＜＞《》【】｛｝{}/／]", _読めない印.sub("", t))))
                if ほか:
                    止("カッコ", f"{どこ} {li + 1}行目: {''.join(ほか)} は書けない（カッコは半角の ( ) [ ] < > だけ。斜線やメモは 注記 の書き込みへ）")
            if 位置 is not None and 位置.get(e["欄ID"]) and not 位置[e["欄ID"]].get("カッコ"):
                止("行の位置", f"{どこ}: 行の位置.json がカッコの欄として作られていない（行 からやり直す）")
            印刷 = 印刷の英文を読む(doc, e, (位置 or {}).get(e["欄ID"]))
            for li, (t, 認) in enumerate(zip(e["行"], 印刷)):
                if 認 is None:
                    continue
                違う = 語の食い違い(カッコを除く(t), 認)
                if 違う:
                    印("カッコ", f"{どこ} {li + 1}行目: 語 {'・'.join(違う)} が、文字認識で読んだ印刷の英文に見当たらない。"
                              f"語の写し違い・抜けがないか画像で見る（読んだ印刷: {認[:70]}）")
        for 文 in 型を通していない印(フォルダ, d) + 型の答案の欄の印(フォルダ):   # D-329・D-324 追い
            印("用紙の型", 文)
        if 点々も見る and 位置 is not None:   # D-328（2026-12-10 の不具合メモ 3）: 薄い鉛筆が白黒2値のスキャンで点々になった答案は、濃い絵で読む
            全 = 点 = 0
            for e in d["欄"]:
                v = 位置.get(e["欄ID"])
                if e["種類"] != "文" or e.get("カッコ") or not v or not v.get("行"):
                    continue
                g = 点々の割合(imgs.setdefault(e["ページ"], 灰色(doc[e["ページ"] - 1])), [行の枠(e["枠"], r, 0, 0) for r in v["行"][:6]])
                全, 点 = 全 + g[0], 点 + g[1]
            if 全 > 2000 and 点 / 全 >= 点々の割合の線:
                印("点々の字", f"答案: 字が点々に途切れている（黒い画素のうち離れた点の割合 {点 / 全:.2f}・線 {点々の割合の線}。薄い鉛筆を白黒2値でスキャンした答案）。"
                            f"`切り抜き {フォルダ.name} --濃く`（作業/行_濃く/）と `拡大 … --濃く` で、点をつないだ絵でも読む（行の位置は今のまま）")
        for t in [x for e in d["欄"] for x in e["行"]] + [d["あなたからの一言"]] + [k["文"] for k in 注]:
            if 化けの形(t):
                止("字", f"制御文字か化けた字がある: {t[:10]}")
    if (フォルダ / "資料読み取り_下書き.json").exists():
        d = 読む(フォルダ / "資料読み取り_下書き.json")
        for e in 形.確かめる("資料読み取り", d):
            止("形", e)
        if 出:
            return 出
        pdf = 原本(フォルダ, d)
        if SHA(pdf) != d["原本"]["SHA256"]:
            止("原本", "原本の SHA256 が違う（受領/ を上書きしていないか本人に聞く・止めのまま・手順書 02 の落ちたとき）")
        if len(d["ページ"]) != d["原本"]["ページ数"] or [p["ページ"] for p in d["ページ"]] != list(range(1, d["原本"]["ページ数"] + 1)):
            止("ページ", "ページが原本のページ数と合わない（抜けか重なり）")
        ID = [s["段落ID"] for p in d["ページ"] for s in p["段落"]]
        for x in sorted({x for x in ID if ID.count(x) > 1}):
            止("段落", f"段落ID {x} が重なっている")
        for p in d["ページ"]:
            if not p["段落"]:
                止("ページ", f"{p['ページ']} ページに段落がない（白紙なら ［白紙］ の段落を1つ）")
            for s in p["段落"]:
                if 化けの形(s["文"]):
                    止("字", f"{s['段落ID']}: 制御文字か化けた字が残っている（画像を見て直す。文字の層の箱「�」（U+0000・段落の印）は消す・"
                              "組み合わせの字 U+0336 はダッシュ「—」の化けのことがある・D-181）")
                for a in s.get("あやしい", []):
                    if not (0 <= a["字"][0] < a["字"][1] <= len(s["文"])):
                        止("あやしい", f"{s['段落ID']}: 字 {a['字']} が文の外")
                if 言い換えの印を見る and (言 := 言い換えの印の誤り(s["文"])):
                    止("言い換え", f"{s['段落ID']}: {言}（［言い換え］…［/言い換え］は1つの段落の中で開けて閉じる・入れ子にしない・D-260）")
                elif 言い換えの印を見る and s["種類"] == "問題" and "［言い換え］" in s["文"]:
                    印("言い換え", f"{s['段落ID']}: 問題の段落に言い換えの印（問題の下線部なら ［下線(n)］…［/下線］・D-260）")
        for p in d["ページ"]:   # D-171: 配点の段落が「解説」などで確定すると、基準の配点の根拠が置けない（精読Ⅱ の不具合メモ 4）
            for s in p["段落"]:
                k = 配点の段落か(s["文"]) if s["種類"] not in 採点に使う種類 else None
                if k == "短い":
                    止("種類", f"{s['段落ID']}: 「配点：N 点」の段落の種類が {s['種類']}（配点にする。番号が先でも配点・確定すると基準の配点の根拠が置けない）")
                elif k == "長い":
                    印("種類", f"{s['段落ID']}: 「配点：N 点」を含む段落の種類が {s['種類']}（配点か採点基準でないか画像で見る）")
        if not any(s["種類"] in ("採点基準", "配点") for p in d["ページ"] for s in p["段落"]):
            印("種類", "採点基準・配点の段落が1つもない（種類を付けたか）")
    if not 出 and not ((フォルダ / "読み取り_下書き.json").exists() or (フォルダ / "資料読み取り_下書き.json").exists()):
        止("下書き", "読み取り_下書き.json も 資料読み取り_下書き.json もない")
    return 出


def 表示(出) -> int:
    for 重, 決, 何 in 出:
        print(f"  {重} [{決}] {何}")
    止まる = any(x[0] == "止める" for x in 出)
    print("止める" if 止まる else f"合格（印 {sum(1 for x in 出 if x[0] == '印')}）")
    return 1 if 止まる else 0


# ---------- 試す（作り話の原本） ----------
def 作り話の原本(p: Path, 行数=(3, 2), 外の字=False, 右の外の字=False, 右の外の字の左=470):
    """罫線つきの欄2つに、活字で作り話の文を書いた答案（筆跡の代わり）。1ページ。外の字: 欄1の最後の罫線の下（行にならない所）に小さく書き足す。"""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    fontfile = _フォント()
    page.insert_font(fontname="zen", fontfile=fontfile)
    y = 150
    for n, k in enumerate(行数):
        page.draw_rect(fitz.Rect(60, y - 10, 535, y + 32 * k + 14), color=(0, 0, 0), width=0.8)
        for j in range(k + 1):
            page.draw_line((70, y + 32 * j), (525, y + 32 * j), color=(0, 0, 0), width=1.2)
        for j in range(k):
            page.insert_text((80, y + 32 * j + 26), f"作り話の答え{n + 1}の{j + 1}行目です。", fontsize=18, fontname="zen")
        if 右の外の字 and n == 0:   # 欄1の1行目の終わり（x 455〜）に字を書き足す。枠を x 470 までにすると、行の終わりの字が切り抜きの外に出る
            page.insert_text((右の外の字の左, y + 26), "足す", fontsize=18, fontname="zen")
        if 外の字 and n == 0:   # 最後の罫線と枠の下の縁の間の上半分（行にならず、行の切り抜きにも入らない所・D-067）
            page.insert_text((300, y + 32 * k + 6.5), "書き足し書き足し", fontsize=5, fontname="zen")
        y += 32 * k + 80
    page.draw_rect(fitz.Rect(60, 700, 300, 780), color=(0, 0, 0), width=0.8)
    page.insert_text((70, 740), "作り話の一言です。", fontsize=14, fontname="zen")
    doc.save(p)


def _フォント():
    sys.path.insert(0, str(ここ / "道具"))
    import 赤入れ部品
    return 赤入れ部品.フォントの場所()


def 試す() -> int:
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
    with tempfile.TemporaryDirectory() as t:
        R = Path(t)
        (R / "受領").mkdir()
        pdf = R / "受領" / "答案01.pdf"
        作り話の原本(pdf)
        答案 = R / "答案" / "答案01"
        答案.mkdir(parents=True)
        H = 842
        欄 = [{"欄ID": "1", "設問ID": "1", "ページ": 1, "枠": [60 / 595, 140 / H, 535 / 595, (150 + 96 + 14) / H], "向き": "横", "種類": "文",
              "行": [f"作り話の答え1の{j}行目です。" for j in (1, 2, 3)]},
             {"欄ID": "2", "設問ID": "2", "ページ": 1, "枠": [60 / 595, 316 / H, 535 / 595, (326 + 64 + 14) / H], "向き": "横", "種類": "文",
              "行": [f"作り話の答え2の{j}行目です。" for j in (1, 2)]}]
        下 = {"答案ID": "答案01", "課題ID": "英語_作り話_01", "道具": "作り話",
             "原本": {"ファイル": "受領/答案01.pdf", "SHA256": SHA(pdf), "ページ数": 1}, "欄": 欄,
             "用紙の欄": [{"種類": "一言欄", "ページ": 1, "枠": [60 / 595, 700 / H, 300 / 595, 780 / H]},
                        {"種類": "講評欄", "ページ": 1, "枠": [310 / 595, 700 / H, 535 / 595, 780 / H]},
                        {"種類": "記名欄", "ページ": 1, "枠": [60 / 595, 40 / H, 535 / 595, 100 / H]}],
             "あなたからの一言": "作り話の一言です。", "記名": {"氏名": "見本 太郎", "講座": "作り話の講座（第1回）"}}
        書く(答案 / "読み取り_下書き.json", 下)
        行の位置を作る(答案)
        位置 = 読む(答案 / "行の位置.json")["欄"]
        当 = [位置[k]["筆跡のある行数"] for k in ("1", "2")] == [3, 2]
        print(f"{'○' if 当 else '×'} 罫線と筆跡だけから行の数が出る: {[位置[k]['筆跡のある行数'] for k in ('1', '2')]}（期待 [3, 2]）")
        ok &= 当
        切り抜く(答案)
        r = 確かめる(答案)
        当 = not any(x[0] == "止める" for x in r)
        print(f"{'○' if 当 else '×'} 作り話の下書きが通る {r}")
        ok &= 当
        凍結(答案)

        def 仕込み(名, 狙い, 変える):
            nonlocal ok
            d = json.loads(json.dumps(下))
            変える(d)
            書く(答案 / "読み取り_下書き.json", d)
            決 = {x[1] for x in 確かめる(答案) if x[0] == "止める"}
            当 = 狙い in 決
            ok &= 当
            print(f"  {'○' if 当 else '×'} {名}: 狙い {狙い}・出た {sorted(決) or '止まらない'}")

        def 行を抜く(d):
            d["欄"][0]["行"].pop()
        def あやしい外(d):
            d["欄"][1]["あやしい"] = [{"行": 0, "字": [3, 99], "候補": ["a", "b"]}]
        def SHA違い(d):
            d["原本"]["SHA256"] = "0" * 64
        def 空欄に行(d):
            d["欄"][1]["種類"] = "空欄"
        def 化け(d):
            d["欄"][0]["行"][0] += "\x07"
        def 余分(d):
            d["欄"][0]["行の位置"] = []
        print("仕込み:")
        仕込み("行を1つ抜いた", "行の数", 行を抜く)
        仕込み("あやしい字が行の外", "あやしい", あやしい外)
        仕込み("原本の SHA が違う", "原本", SHA違い)
        仕込み("空欄なのに行がある", "空欄", 空欄に行)
        仕込み("制御文字", "字", 化け)
        def 見えない(d):   # D-181: ゼロ幅の空白（作り話）
            d["欄"][0]["行"][0] += "\u200b"
        仕込み("ゼロ幅の空白（見えない字・D-181）", "字", 見えない)
        global 見えない字も化け
        見えない字も化け = False
        try:
            d0 = json.loads(json.dumps(下)); 見えない(d0); 書く(答案 / "読み取り_下書き.json", d0)
            当 = "字" not in {x[1] for x in 確かめる(答案) if x[0] == "止める"}
            ok &= 当
            print(f"  {'○' if 当 else '×'} （直しを外すと）ゼロ幅の空白を止めない")
        finally:
            見えない字も化け = True
        仕込み("形にない項目（行の位置を下書きに入れた）", "形", 余分)
        仕込み("得点欄に設問ID がない（組版で落ちる・D-096）", "形", lambda d: d.setdefault("用紙の欄", []).append({"種類": "得点欄", "ページ": 1, "枠": [0.8, 0.2, 0.9, 0.25]}))
        def 分け合う(d):   # 2つ目の設問の欄を足し、得点欄は1つ目の設問の分だけ（1つの得点欄を小問で分け合う形・⑰・D-114）
            e = json.loads(json.dumps(d["欄"][-1], ensure_ascii=False))
            e.update(欄ID=e["欄ID"] + "-分け合う", 設問ID=e["設問ID"] + "-分け合う")
            d["欄"].append(e)
            if not any(u["種類"] == "得点欄" for u in d.get("用紙の欄", [])):
                d.setdefault("用紙の欄", []).append({"種類": "得点欄", "ページ": 1, "枠": [0.85, 0.2, 0.92, 0.25], "設問ID": d["欄"][0]["設問ID"]})
        def 印の仕込み(名, 狙い, 変える):   # 止めずに印を出す物（D-114）
            nonlocal ok
            d = json.loads(json.dumps(下))
            変える(d)
            書く(答案 / "読み取り_下書き.json", d)
            出 = {x[1] for x in 確かめる(答案) if x[0] == "印"}
            当 = 狙い in 出
            ok &= 当
            print(f"  {'○' if 当 else '×'} {名}: 狙い 印 {狙い}・出た印 {sorted(出) or 'なし'}")
        印の仕込み("得点欄を小問で分け合い、2つ目の設問に得点欄がない（⑰・D-114）", "得点欄", 分け合う)
        def 得点欄が2つ(d):
            k = d["欄"][0]["設問ID"]
            d.setdefault("用紙の欄", []).extend([{"種類": "得点欄", "ページ": 1, "枠": [0.85, 0.2, 0.92, 0.25], "設問ID": k},
                                              {"種類": "得点欄", "ページ": 1, "枠": [0.85, 0.3, 0.92, 0.35], "設問ID": k}])
        印の仕込み("1つの設問に得点欄が2つ（D-114）", "得点欄", 得点欄が2つ)
        仕込み("行の頭の印刷の右の端が欄の枠の外（D-096）", "印刷", lambda d: d["欄"][0].update(行の頭の印刷=[{"行": 0, "右": 0.99, "文": "作り話の書き出し"}]))
        仕込み("行の頭の印刷の行が欄の行の外（D-096）", "印刷", lambda d: d["欄"][0].update(行の頭の印刷=[{"行": 9, "右": (d["欄"][0]["枠"][0] + d["欄"][0]["枠"][2]) / 2, "文": "作り話の書き出し"}]))
        書く(R / "案件.json", {"ファイル": [{"受領": "受領/答案01.pdf", "種類": "答案", "答案ID": "答案01", "課題ID": "英語_作り話_02"}]})
        仕込み("受付の記録と課題ID が違う", "受付", lambda d: None)
        (R / "案件.json").unlink()
        # D-280: 受付が向きを直した写し（読む写し）を書いたら、その写しで読んだ下書きは通り、受領/ のまま読んだ下書きは止める
        global 写しを見る
        写 = R / "向きを直した" / "答案01.pdf"
        写.parent.mkdir(exist_ok=True)
        写.write_bytes(_受付().写しの中身(pdf, [1]))
        書く(R / "案件.json", {"ファイル": [{"受領": "受領/答案01.pdf", "種類": "答案", "答案ID": "答案01", "課題ID": 下["課題ID"],
                                          "読む写し": {"ファイル": "向きを直した/答案01.pdf", "SHA256": SHA(写), "回したページ": [1]}}]})
        受付の止め = lambda: [x for x in 確かめる(答案) if x[0] == "止める" and x[1] == "受付"]
        for 直し in (True, False):
            写しを見る = 直し
            書く(答案 / "読み取り_下書き.json", dict(下, 原本=dict(下["原本"], ファイル="向きを直した/答案01.pdf", SHA256=SHA(写))))
            写しで = 受付の止め()
            書く(答案 / "読み取り_下書き.json", 下)
            受領で = 受付の止め()
            当 = (not 写しで and bool(受領で)) if 直し else bool(写しで)
            ok &= 当
            print(f"  {'○' if 当 else '×'} 向きを直した写しで読んだ下書き（D-280）{'は受付で止まらず、受領のまま読んだ下書きは止まる' if 直し else 'は直しを外すと受付で止まる'}: 写しで {len(写しで)}・受領で {len(受領で)}")
        写しを見る = True
        (R / "案件.json").unlink()
        写.unlink()
        書く(答案 / "読み取り_下書き.json", dict(下, 欄=[dict(下["欄"][0], 行=["変えた"] * 3), 下["欄"][1]]))
        try:
            凍結(答案)
            当 = False
        except SystemExit:
            当 = True
        ok &= 当
        print(f"  {'○' if 当 else '×'} 凍結の後に下書きを変えると、凍結し直せない")
        for 左, 名 in ((470, "切り抜きの端をまたぐ"), (481, "切り抜きの端より右だけ")):   # 切り抜きの右の端は 470 + 6pt
            作り話の原本(pdf, 右の外の字=True, 右の外の字の左=左)   # 行の終わりの字が枠の右の外に出る（枠が狭い・D-109）
            書く(答案 / "読み取り_下書き.json", dict(下, 原本=dict(下["原本"], SHA256=SHA(pdf)), 欄=[dict(下["欄"][0], 枠=[60 / 595, 140 / H, 470 / 595, (150 + 96 + 14) / H]), 下["欄"][1]]))
            行の位置を作る(答案)
            結果 = 確かめる(答案)
            決 = {x[1] for x in 結果 if x[0] == "止める"}
            印たち = {x[1] for x in 結果 if x[0] == "印"}
            当 = "枠の右の外" in 印たち and not 決
            ok &= 当
            print(f"  {'○' if 当 else '×'} 行の終わりの字が狭い枠の右の外に出た（{名}）: 狙い 印「枠の右の外」・止めなし・出た {sorted(決 | 印たち) or 'なし'}")
        global 得点欄の中も右の外   # D-349: 行の終わりの字が、枠の右に接する得点欄の中へ続く（稽古 ③ の S2）
        作り話の原本(pdf, 右の外の字=True, 右の外の字の左=468)
        得点 = {"種類": "得点欄", "ページ": 1, "設問ID": "1", "枠": [478 / 595, 140 / H, 535 / 595, 200 / H]}
        書く(答案 / "読み取り_下書き.json", dict(下, 原本=dict(下["原本"], SHA256=SHA(pdf)), 欄=[dict(下["欄"][0], 枠=[60 / 595, 140 / H, 470 / 595, (150 + 96 + 14) / H]), 下["欄"][1]],
                                         用紙の欄=下["用紙の欄"] + [得点]))
        for 旗 in (True, False):
            得点欄の中も右の外 = 旗
            try:
                行の位置を作る(答案)
                印たち = {x[1] for x in 確かめる(答案) if x[0] == "印"}
            finally:
                得点欄の中も右の外 = True
            当 = ("枠の右の外" in 印たち) == 旗
            ok &= 当
            print(f"  {'○' if 当 else '×'} 行の終わりの字が得点欄の中へ続く・旗 {旗}: 印「枠の右の外」が{'出る' if 旗 else '出ない'}（D-349・出た {sorted(印たち) or 'なし'}）")
        global 左の外も見る   # D-346: 書き出しが枠の左の外（枠を x 100 からにすると、行の頭の字 x 80〜 が切り抜きの外に出る）
        作り話の原本(pdf)
        for 左, 旗, 狙う in ((100 / 595, True, True), (60 / 595, True, False), (100 / 595, False, False)):
            書く(答案 / "読み取り_下書き.json", dict(下, 原本=dict(下["原本"], SHA256=SHA(pdf)), 欄=[dict(下["欄"][0], 枠=[左] + 下["欄"][0]["枠"][1:]), 下["欄"][1]]))
            左の外も見る = 旗
            try:
                行の位置を作る(答案)
                結果 = 確かめる(答案)
            finally:
                左の外も見る = True
            印たち = {x[1] for x in 結果 if x[0] == "印"}
            当 = ("枠の左の外" in 印たち) == 狙う
            ok &= 当
            print(f"  {'○' if 当 else '×'} 枠の左 {round(左 * 595)}pt・旗 {旗}: 印「枠の左の外」が{'出る' if 狙う else '出ない'}（D-346・出た {sorted(印たち) or 'なし'}）")
        # D-346: 同じ課題のほかの答案の同じ行にも左の外の字がある（印刷の「和訳：」など）→ 印にしない
        二 = 答案.parent / "答案02"
        二.mkdir(exist_ok=True)
        狭 = dict(下, 原本=dict(下["原本"], SHA256=SHA(pdf)), 欄=[dict(下["欄"][0], 枠=[100 / 595] + 下["欄"][0]["枠"][1:]), 下["欄"][1]])
        書く(二 / "読み取り_下書き.json", dict(狭, 答案ID="答案02"))
        書く(答案 / "読み取り_下書き.json", 狭)
        行の位置を作る(二)
        行の位置を作る(答案)
        印たち = {x[1] for x in 確かめる(答案) if x[0] == "印"}
        当 = "枠の左の外" not in 印たち and bool(読む(二 / "行の位置.json")["欄"]["1"].get("左の外の行"))
        ok &= 当
        print(f"  {'○' if 当 else '×'} 同じ課題のほかの答案の同じ行にも左の外の字（印刷）→ 印「枠の左の外」を出さない（D-346）")
        # D-350: ほかの答案も同じ狭い枠で行の頭が外に出たが、手書きの端の位置が違う → 印刷とみなさず印を出す
        pdf2 = 答案.parent.parent / "受領" / "答案02.pdf"
        元 = fitz.open(pdf)
        新 = fitz.open()
        新.new_page(width=595, height=842).show_pdf_page(fitz.Rect(-14, 0, 595 - 14, 842), 元, 0)   # 中身を左へ 14pt ずらした別の生徒（行の頭の端がずれる）
        新.save(pdf2)
        書く(二 / "読み取り_下書き.json", dict(狭, 答案ID="答案02", 原本={"ファイル": "受領/答案02.pdf", "SHA256": SHA(pdf2), "ページ数": 1}))
        行の位置を作る(二)
        印たち = {x[1] for x in 確かめる(答案) if x[0] == "印"}
        当 = "枠の左の外" in 印たち
        ok &= 当
        print(f"  {'○' if 当 else '×'} ほかの答案も同じ狭い枠で行の頭が外に出たが、端の位置が違う（手書き）→ 印「枠の左の外」を出す（D-350）")
        # D-350: 前の形の 行の位置.json（左の外の行 なし）のほかの答案は、その場で測って照らす（同じ絵 → 印刷とみなす）
        書く(二 / "読み取り_下書き.json", dict(狭, 答案ID="答案02"))
        行の位置を作る(二)
        位二 = 読む(二 / "行の位置.json")
        for v in 位二["欄"].values():
            v.pop("左の外の行", None)
        書く(二 / "行の位置.json", 位二)
        _左の外の控え.clear()
        印たち = {x[1] for x in 確かめる(答案) if x[0] == "印"}
        当 = "枠の左の外" not in 印たち
        ok &= 当
        print(f"  {'○' if 当 else '×'} ほかの答案の 行の位置.json に 左の外の行 がない（前の道具）→ その場で測って照らし、印刷とみなす（D-350）")
        shutil.rmtree(二)
        # D-350: 1 人だけの講座 → 同じ答案のほかの欄（4 欄以上）と照らす。どの欄も同じ所に「和訳：」の印刷 → 印にしない
        四 = dict(下, 原本=dict(下["原本"], SHA256=SHA(pdf)))
        欄4 = [dict(下["欄"][0], 欄ID=f"{n}", 設問ID=f"{n}", 枠=[100 / 595] + 下["欄"][0]["枠"][1:]) for n in (1, 2, 3, 4)]
        書く(答案 / "読み取り_下書き.json", dict(四, 欄=欄4))
        行の位置を作る(答案)
        _左の外の控え.clear()
        印たち = {x[1] for x in 確かめる(答案) if x[0] == "印"}
        当 = "枠の左の外" not in 印たち
        ok &= 当
        print(f"  {'○' if 当 else '×'} 1 人だけの講座で、同じ答案の 4 欄の同じ所に左の外の字 → 印刷とみなす（D-350）")
        作り話の原本(pdf, 外の字=True)   # 切り抜きの外の書き込み（D-038）
        書く(答案 / "読み取り_下書き.json", dict(下, 原本=dict(下["原本"], SHA256=SHA(pdf))))
        行の位置を作る(答案)
        決 = {x[1] for x in 確かめる(答案) if x[0] == "止める"}
        当 = "切り抜きの外" in 決
        ok &= 当
        print(f"  {'○' if 当 else '×'} 行にならない所に書き足した字: 狙い 切り抜きの外・出た {sorted(決) or '止まらない'}")
        # 生徒の注記（D-067）: 書き足しを注記に入れると、切り抜きの外で止まらない。注記の抜け道は止める
        注1 = {"注記ID": "注1", "ページ": 1, "枠": [296 / 595, 248 / H, 345 / 595, 258 / H], "欄ID": "1", "種類": "書き込み", "文": "書き足し書き足し"}
        下注 = dict(下, 原本=dict(下["原本"], SHA256=SHA(pdf)), 注記=[注1])
        書く(答案 / "読み取り_下書き.json", 下注)
        行の位置を作る(答案)
        切り抜く(答案)
        r = 確かめる(答案)
        当 = not any(x[0] == "止める" for x in r) and (答案 / "作業" / "行" / "注記_注1.png").exists()
        ok &= 当
        print(f"  {'○' if 当 else '×'} 書き足しを注記に入れると通り、注記の切り抜きができる {[x for x in r if x[0] == '止める']}")
        for 名, 変, 狙い in (("注記の文が空", lambda k: k.update(文=" "), "注記"),
                             ("直しに欄ID がない", lambda k: (k.update(種類="直し"), k.pop("欄ID")), "注記"),
                             ("注記の枠に筆跡がない", lambda k: k.update(枠=[400 / 595, 30 / H, 450 / 595, 38 / H]), "注記"),
                             ("ない欄の注記", lambda k: k.update(欄ID="9"), "注記")):
            k = dict(注1)
            変(k)
            書く(答案 / "読み取り_下書き.json", dict(下注, 注記=[k]))
            行の位置を作る(答案) if 名 == "注記の枠に筆跡がない" else None
            決 = {x[1] for x in 確かめる(答案) if x[0] == "止める"}
            当 = 狙い in 決
            ok &= 当
            print(f"  {'○' if 当 else '×'} {名}: 狙い {狙い}・出た {sorted(決) or '止まらない'}")
        書く(答案 / "読み取り_下書き.json", 下注)
        行の位置を作る(答案)
        書く(答案 / "読み取り_下書き.json", dict(下注, 注記=[dict(注1, 枠=[296 / 595, 247 / H, 346 / 595, 258 / H])]))
        決 = {x[1] for x in 確かめる(答案) if x[0] == "止める"}
        当 = "行の位置" in 決
        ok &= 当
        print(f"  {'○' if 当 else '×'} 行 の後に注記の枠を変えた: 狙い 行の位置・出た {sorted(決) or '止まらない'}")
        # 罫線が2本以上の欄（D-067）: 最後の行に2字だけでも行。上の行のはみ出しだけの間・何もない間は行にしない。注記は行に数えない
        d2 = fitz.open()
        p2 = d2.new_page(width=595, height=842)
        p2.insert_font(fontname="zen", fontfile=_フォント())
        欄2 = []
        for n, (一行目, 二行目) in enumerate((("作り話の答えの一行目です。", "ok."), ("gyp jpg qyg gyp jpg", ""),
                                             ("作り話の答えの一行目です。", ""), ("作り話の答えの一行目です。", "注"))):
            y = 120 + n * 130
            for j in range(3):
                p2.draw_line((70, y + 32 * j), (525, y + 32 * j + 1.5), color=(0, 0, 0), width=1.2)
            if n == 1:
                p2.insert_text((80, y + 26), 一行目, fontsize=24, fontname="helv")   # g・y・p・q・j の尾が1本目の罫線の下へはみ出す
            else:
                p2.insert_text((80, y + 26), 一行目, fontsize=18, fontname="zen")
            if 二行目 == "ok.":
                p2.insert_text((80, y + 32 + 28), 二行目, fontsize=10, fontname="helv")   # 2字と句点だけ（前の下限 300 では行にならない）
            if 二行目 == "注":   # 2行目の下半分に注記（丸囲みの字と矢印）
                p2.draw_circle((300, y + 32 + 22), 6, color=(0, 0, 0), width=1)
                p2.insert_text((295, y + 32 + 26), "前", fontsize=9, fontname="zen")
                p2.draw_line((310, y + 32 + 22), (360, y + 32 + 22), color=(0, 0, 0), width=1)
            欄2.append([60 / 595, (y - 10) / 842, 535 / 595, (y + 64 + 12) / 842])
        img2 = 灰色(p2)
        注の枠 = [[290 / 595, (120 + 3 * 130 + 32 + 14) / 842, 364 / 595, (120 + 3 * 130 + 32 + 30) / 842]]
        数 = [行を求める(img2, b, 注の枠 if i == 3 else ())["筆跡のある行数"] for i, b in enumerate(欄2)]
        数_注を除かない = 行を求める(img2, 欄2[3])["筆跡のある行数"]
        当 = 数 == [2, 1, 1, 1] and 数_注を除かない == 2
        ok &= 当
        print(f"  {'○' if 当 else '×'} 罫線2本以上の欄: 最後の行に2字だけ・はみ出しだけ・空・注記: {数}（期待 [2, 1, 1, 1]）、注記を除かないと {数_注を除かない}（期待 2）")
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()):
            出 = 拡大(答案, ["1:1", "1:3"])
        当 = 出.exists() and fitz.open(出)[0].rect.width > 0
        ok &= 当
        print(f"  {'○' if 当 else '×'} 拡大: 2つの行を縦に並べた画像ができる")
        断る = []
        for 悪い in ("1:0", "1:99", "1:x"):
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    拡大(答案, [悪い])
                断る.append(False)
            except SystemExit as ex:
                断る.append("1から" in str(ex))
        当 = all(断る)
        ok &= 当
        print(f"  {'○' if 当 else '×'} 拡大: 行 0・行の数より大きい数・数でない物は「行は1から」と断る（黙って最後の行を出さない）: {断る}")
        # 下線が1本だけの欄（英語の空所・英作文・A-2）: 枠の上端から下線までが1行。小さな1語でも行になり、何もなければ行にならない
        d1 = fitz.open()
        p1 = d1.new_page(width=595, height=842)
        for x0, 字 in ((90, "to"), (260, "We walked to the park."), (470, "")):
            p1.draw_line((x0, 400), (x0 + (150 if 字 != "We walked to the park." else 190), 401.5), color=(0, 0, 0), width=1.0)
            if 字:
                p1.insert_text((x0 + 8, 396), 字, fontsize=9 if 字 == "to" else 13, fontname="helv")
        img1 = 灰色(p1)
        数 = [行を求める(img1, [x0 / 595, 372 / 842, (x0 + w) / 595, 406 / 842])["筆跡のある行数"]
             for x0, w in ((86, 158), (256, 198), (466, 158))]
        当 = 数 == [1, 1, 0]
        ok &= 当
        print(f"  {'○' if 当 else '×'} 下線1本の欄: 小さな1語・1文は1行、何も書いていない下線は0行: {数}（期待 [1, 1, 0]）")
        # 下線1本の欄で、罫線の下へ続けて書いた字（D-097）: 枠を罫線の下まで広げれば2行、ふつうの枠なら1行のまま（作り話）
        p1.insert_text((300, 420), "and more.", fontsize=13, fontname="helv")
        img1 = 灰色(p1)
        数 = [行を求める(img1, [256 / 595, 372 / 842, 454 / 595, b / 842])["筆跡のある行数"] for b in (406, 432)]
        当 = 数 == [1, 2]
        ok &= 当
        print(f"  {'○' if 当 else '×'} 下線1本の欄: 罫線の下の書き足しは、枠を広げれば2行目・ふつうの枠なら1行: {数}（期待 [1, 2]）")
        一覧 = "\n".join(設問の一覧(答案))
        下 = json.loads((答案 / ("読み取り.json" if (答案 / "読み取り.json").exists() else "読み取り_下書き.json")).read_text(encoding="utf-8"))
        当 = "設問ID" in 一覧 and not any(len(t) >= 4 and t in 一覧 for e in 下["欄"] for t in e.get("行", []))
        ok &= 当
        print(f"  {'○' if 当 else '×'} 設問: 欄と設問ID だけを出し、答案の字は出さない")
    ok &= 試す_マス目と細い線()
    ok &= 試す_短いマス目と小さな続き()
    ok &= 試す_破線のマス目()
    ok &= 試す_カッコ()
    ok &= 試す_行の頭の印刷の罫線()
    ok &= 試す_罫線の下の続き()
    ok &= 試す_足の印刷()
    ok &= 試す_記号の欄の行()
    ok &= 試す_下の書き足し()
    ok &= 試す_上の書き足し()
    ok &= 試す_字の尾()
    ok &= 試す_行の形()
    ok &= 試す_配点の段落()
    ok &= 試す_言い換えの印()
    ok &= 試す_文字の層の字()
    ok &= 試す_読み取りの想定()
    ok &= 試す_傾きと薄い罫線()
    ok &= 試す_大きなカッコ()
    ok &= 試す_用紙の型()
    ok &= 試す_点々の字()
    ok &= 試す_手の行()
    ok &= 試す_長文の下書き()
    ok &= 試す_小問番号のずれ()
    ok &= 試す_試しの一時フォルダ()
    # 注記の枠を白く塗ってから文字認識する（今週の不具合メモ 14: 切り出した画像の座標がずれて何も塗られていなかった）
    紙 = fitz.open()
    pg = 紙.new_page(width=595, height=842)
    pg.insert_text((100, 200), "The members walked to the station together.", fontsize=13, fontname="helv")
    pg.insert_text((100, 222), "Another line of printed words appears here.", fontsize=13, fontname="helv")
    枠 = [80 / 595, 180 / 842, 450 / 595, 230 / 842]
    そのまま = 文字認識の芯(pg, 枠, [], None)
    if そのまま is None:
        print("  － 注記の枠を白く塗る: 文字認識がないので試さない")
    else:
        塗った = 文字認識の芯(pg, 枠, [[80 / 595, 207 / 842, 450 / 595, 230 / 842]], None)
        当 = len(そのまま) == 2 and len(塗った) == 1
        ok &= 当
        print(f"  {'○' if 当 else '×'} 注記の枠は白く塗ってから文字認識する（2行のうち下の行を塗ると1行: {len(そのまま)} → {len(塗った)}）")
    print("試す:", "合格" if ok else "不合格")
    return 0 if ok else 1


合字の字体の候補 = ["/System/Library/Fonts/Supplemental/Arial.ttf", "/Library/Fonts/Arial Unicode.ttf",
                 "/System/Library/Fonts/Supplemental/Times New Roman.ttf", "/Library/Fonts/SF-Pro.ttf"]   # 文字の層に ﬁ と U+0336 を入れられる字体（作り話の PDF を作るだけ）


def 試す_文字の層の字() -> bool:
    """D-181（想定の表 資料-合字・資料-打ち消し線の字・資料-制御文字）: 作り話の解答解説の文字の層に合字 ﬁ ﬂ・組み合わせの字 U+0336（ダッシュの化け）
    を入れ、資料の下書きが合字を fi に開き、U+0336 を あやしい（候補「—」）にして 確かめる が「字」で止め、候補で直すと通る。直しを外すと落ちる。
    文字の層に U+0000 を入れる道は作れないので、U+0000 は下書きの文に足して確かめる（スイスイⅠ 第1回 の段落の印と同じ止め）。"""
    import contextlib, io
    global 合字を開く, 組み合わせの字も化け
    ok = True
    def 見る(名, 当):
        nonlocal ok
        ok &= bool(当)
        print(f"  {'○' if 当 else '×'} {名}")
    字体 = next((f for f in 合字の字体の候補 if Path(f).exists()), None)
    if 字体 is None or not fitz.Font(fontfile=字体).has_glyph(0xFB01):
        見る("文字の層の字: 合字の入る字体がこの機械にない（作り話の PDF を作れない）", False)
        return ok
    def 作る(R: Path):
        (R / "受領").mkdir(parents=True)
        pdf = R / "受領" / "解答解説_英語_作り話_05.pdf"
        doc = fitz.open()
        pg = doc.new_page(width=595, height=842)
        pg.insert_font(fontname="lig", fontfile=字体)
        pg.insert_text((60, 100), "It is often dif\ufb01cult to \ufb01nd a \ufb02at road.", fontsize=11, fontname="lig")
        pg.insert_text((60, 300), "They work better\u0336by talking more.", fontsize=11, fontname="lig")
        doc.save(pdf)
        課題 = R / "課題" / "英語_作り話_05"
        課題.mkdir(parents=True)
        with contextlib.redirect_stdout(io.StringIO()):
            資料の下書き(課題, pdf)
        return 課題, 読む(課題 / "資料読み取り_下書き.json")
    with tempfile.TemporaryDirectory() as t:
        課題, d = 作る(Path(t) / "後")
        段 = [s for p_ in d["ページ"] for s in p_["段落"]]
        層 = fitz.open(Path(t) / "後" / "受領" / "解答解説_英語_作り話_05.pdf")[0].get_text()
        見る(f"作り話の文字の層に合字と U+0336 が入っている: {'\ufb01' in 層 and '\u0336' in 層}", "\ufb01" in 層 and "\u0336" in 層)
        合 = next((s for s in 段 if "cult" in s["文"]), {"文": ""})
        見る(f"下書き: 合字を開いた（{合['文'].strip()}）", "difficult to find a flat road" in " ".join(合["文"].split()) and not _合字.search(合["文"]))
        線 = next((s for s in 段 if "better" in s["文"]), {"文": "", "あやしい": []})
        あ = 線.get("あやしい", [])
        見る(f"下書き: U+0336 を あやしい・候補「—」: {あ}", len(あ) == 1 and 線["文"][あ[0]["字"][0]] == "\u0336" and あ[0]["候補"] == ["\u2014"])
        出 = 確かめる(課題)
        見る("確かめる: U+0336 が残っていれば「字」で止める", any(x[0] == "止める" and x[1] == "字" for x in 出))
        j = あ[0]["字"][0] if あ else 0
        線["文"] = 線["文"][:j] + "\u2014" + 線["文"][j + 1:]
        線.pop("あやしい", None)
        書く(課題 / "資料読み取り_下書き.json", d)
        出 = 確かめる(課題)
        見る(f"候補「—」で直すと「字」で止めない（{線['文'].strip()}）", not any(x[0] == "止める" and x[1] == "字" for x in 出))
        合["文"] = "\x00\x00" + 合["文"] + "\x00"
        書く(課題 / "資料読み取り_下書き.json", d)
        出 = 確かめる(課題)
        見る("文字の層の箱 U+0000（段落の印）が残っていれば「字」で止め、消せと言う", any(x[0] == "止める" and x[1] == "字" and "U+0000" in x[2] for x in 出))
        合字を開く, 組み合わせの字も化け = False, False
        try:
            課題0, d0 = 作る(Path(t) / "前")
            段0 = [s for p_ in d0["ページ"] for s in p_["段落"]]
            合0 = any(_合字.search(s["文"]) for s in 段0)
            線0 = next((s for s in 段0 if "better" in s["文"]), {})
            止0 = any(x[0] == "止める" and x[1] == "字" for x in 確かめる(課題0))
            見る(f"（直しを外すと）合字が下書きに残る {合0}・U+0336 に あやしい がなく 確かめる も止めない {not 線0.get('あやしい') and not 止0}",
                 合0 and not 線0.get("あやしい") and not 止0)
        finally:
            合字を開く, 組み合わせの字も化け = True, True
    return ok


マス目の行 = ["作り話の答えをマスに一字ずつ書いた文です", "。二行目も同じように書いて最後の行は短く", "して終わる文。"]   # 20・20・7 字


def マス目の原本(p: Path):
    """作り話の答案（2026-11-19 不具合メモ 2・7）。欄1: マス目 20字×2行＋10字×1行、2行目と3行目の間の右に印刷「40字」。
    欄2: 細く（約1画素）少し斜めに写った罫線3本（1本が上下2行の画素に分かれる）、1行目だけ字。"""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_font(fontname="zen", fontfile=_フォント())
    c, 字 = 22.75, "".join(マス目の行)
    k = 0
    for r, n in enumerate((20, 20, 10)):
        y = 150 + r * (c + 14)
        page.draw_line((70, y), (70 + n * c, y), color=(0, 0, 0), width=1.0)
        page.draw_line((70, y + c), (70 + n * c, y + c), color=(0, 0, 0), width=1.0)
        for j in range(n + 1):
            page.draw_line((70 + j * c, y), (70 + j * c, y + c), color=(0, 0, 0), width=0.8)
        for j in range(n if r < 2 else 7):
            page.insert_text((70 + j * c + 3, y + c - 4), 字[k], fontsize=16, fontname="zen")
            k += 1
    page.insert_text((70 + 20 * c - 18, 150 + 2 * c + 14 + 7), "40字", fontsize=7, fontname="zen")
    for j in range(3):   # 細く斜めの罫線（455pt で 8pt 下がる・答案08 と同じくらいの傾き）
        y = 400 + 32 * j
        page.draw_line((70, y), (525, y + 8), color=(0, 0, 0), width=0.45)
    page.insert_text((80, 426), "作り話の答えの一行目です。", fontsize=18, fontname="zen")
    page.draw_rect(fitz.Rect(60, 700, 300, 780), color=(0, 0, 0), width=0.8)
    doc.save(p)
    return c


def 試す_マス目と細い線() -> bool:
    ok = True
    print("マス目の欄（不具合メモ 2）と細く斜めの罫線（不具合メモ 7）:")
    with tempfile.TemporaryDirectory() as t:
        R = Path(t)
        (R / "受領").mkdir()
        pdf = R / "受領" / "答案01.pdf"
        c = マス目の原本(pdf)
        答案 = R / "答案" / "答案01"
        答案.mkdir(parents=True)
        H = 842
        y2 = 150 + 2 * c + 14 + 7
        印刷 = [{"枠": [(70 + 20 * c - 20) / 595, (y2 - 8) / H, (70 + 20 * c + 2) / 595, (y2 + 2) / H], "文": "40字"}]
        欄1 = {"欄ID": "1", "設問ID": "1-問1", "ページ": 1, "枠": [60 / 595, 140 / H, 535 / 595, (150 + 3 * c + 28 + 8) / H],
              "向き": "横", "種類": "文", "行": list(マス目の行),
              "マス目": True, "印刷": 印刷}
        欄2 = {"欄ID": "2", "設問ID": "2", "ページ": 1, "枠": [60 / 595, 380 / H, 535 / 595, 474 / H], "向き": "横", "種類": "文",
              "行": ["作り話の答えの一行目です。"]}
        下 = {"答案ID": "答案01", "課題ID": "英語_作り話_01", "道具": "作り話",
             "原本": {"ファイル": "受領/答案01.pdf", "SHA256": SHA(pdf), "ページ数": 1}, "欄": [欄1, 欄2],
             "用紙の欄": [{"種類": "一言欄", "ページ": 1, "枠": [60 / 595, 700 / H, 300 / 595, 780 / H]},
                        {"種類": "講評欄", "ページ": 1, "枠": [310 / 595, 700 / H, 535 / 595, 780 / H]},
                        {"種類": "記名欄", "ページ": 1, "枠": [60 / 595, 40 / H, 535 / 595, 100 / H]}],
             "あなたからの一言": "", "記名": {"氏名": "見本 太郎", "講座": "作り話の講座（第1回）"}}
        import contextlib, io

        def 回す(d, 行も=True):
            書く(答案 / "読み取り_下書き.json", d)
            with contextlib.redirect_stdout(io.StringIO()):
                if 行も:
                    行の位置を作る(答案)
            return {x[1] for x in 確かめる(答案) if x[0] == "止める"}

        # D-233: 得点欄の上の線が、マス目の1行目と2行目の間（欄の枠の右の中）にかかる用紙（都立大）／最後の罫線の下の印刷の注意書き（東北大）
        global 得点欄の線も除く
        pdf2 = R / "受領" / "答案02.pdf"
        doc2 = fitz.open(pdf)
        箱 = fitz.Rect(400, 150 + c + 10, 560, 150 + 2 * c + 5)
        for a, b in (((箱.x0, 箱.y0), (箱.x1, 箱.y0)), ((箱.x1, 箱.y0), (箱.x1, 箱.y1))):
            doc2[0].draw_line(a, b, color=(0, 0, 0), width=1.4)
        doc2[0].insert_text((90, 400 + 64 + 24), "（以下の余白には，解答を書き込まないこと）", fontsize=15, fontname="zen")
        doc2.save(pdf2)
        下2 = json.loads(json.dumps(下))
        下2["原本"].update(ファイル="受領/答案02.pdf", SHA256=SHA(pdf2))
        下2["欄"][1]["枠"][3] = (400 + 64 + 8) / H
        得枠 = {"種類": "得点欄", "ページ": 1, "枠": [箱.x0 / 595, 箱.y0 / H, 箱.x1 / 595, 箱.y1 / H], "設問ID": "1-問1"}
        注枠 = {"種類": "注意書き", "ページ": 1, "枠": [88 / 595, (400 + 64 + 9) / H, 400 / 595, (400 + 64 + 30) / H]}
        def 見る2(*足す, 旗=True):
            global 得点欄の線も除く
            d = json.loads(json.dumps(下2))
            d["用紙の欄"] += 足す
            得点欄の線も除く = 旗
            決2 = 回す(d)
            得点欄の線も除く = True
            return 読む(答案 / "行の位置.json")["欄"]["1"]["筆跡のある行数"], "枠の下の外" in 決2
        # D-241: マス目の横の線が1本、途切れて写った用紙（ハイパー長文演習 2-2 の形）。並びから補えば線は元の数・行も同じ
        global マス目の並びで補う
        pdf3 = R / "受領" / "答案03.pdf"
        doc3 = fitz.open(pdf)
        yb = 150 + c + 14   # 2行目の上の線
        for q in range(0, 480, 14):
            doc3[0].draw_rect(fitz.Rect(76 + q, yb - 1.5, 82.5 + q, yb + 1.5), color=None, fill=(1, 1, 1))
        doc3.save(pdf3)
        g3 = 灰色(fitz.open(pdf3)[0])
        def 線数():
            return len(罫線を探す(g3, 欄1["枠"], 短い線=True, 除く=欄の除く(下, 欄1)))
        補 = [線数()]
        マス目の並びで補う = False
        補.append(線数())
        マス目の並びで補う = True
        当 = 補 == [6, 5]
        ok &= 当
        print(f"  {'○' if 当 else '×'} マス目の途切れた線を並びから補う（直しを外すと1本足りない）: {補}（D-241）")
        global 小問番号も見る
        番枠 = lambda i: {"種類": "小問番号", "ページ": 1, "枠": [0.07, 0.15, 0.1, 0.17], "設問ID": i}
        def 番号で(*i):
            d = json.loads(json.dumps(下))
            d["用紙の欄"] += [番枠(x) for x in i]
            return "形" in 回す(d)
        番 = [番号で(), 番号で("1-問1", "2"), 番号で("2")]
        小問番号も見る = False
        番.append(番号で("2"))
        小問番号も見る = True
        当 = 番 == [False, False, True, False]
        ok &= 当
        print(f"  {'○' if 当 else '×'} 小問番号の枠は設問ごと（一部だけなら止まる・直しを外すと止まらない）: {番}（D-240）")
        # D-282: 欄と小問番号の照らし（正しい並びは通る・入れかえ／同じ所の2つの枠は止まる・直しを外すと止まらない）
        global 欄と小問番号も見る
        def 照らしで(上たち, 旗=True):
            global 欄と小問番号も見る
            d = json.loads(json.dumps(下))
            d["用紙の欄"] += [{"種類": "小問番号", "ページ": 1, "枠": [0.07, y, 0.1, y + 0.02], "設問ID": i} for i, y in 上たち]
            欄と小問番号も見る = 旗
            r = "欄と小問番号" in 回す(d)
            欄と小問番号も見る = True
            return r
        照 = [照らしで([("1-問1", 0.15), ("2", 0.44)]), 照らしで([("2", 0.15), ("1-問1", 0.44)]), 照らしで([("1-問1", 0.15), ("2", 0.15)]),
             照らしで([("2", 0.15), ("1-問1", 0.44)], 旗=False)]
        当 = 照 == [False, True, True, False]
        ok &= 当
        print(f"  {'○' if 当 else '×'} 欄と小問番号の照らし（正しい並び 通る・入れかえ 止まる・同じ所に2つ 止まる・直しを外すと止まらない）: {照}（D-282）")
        純 = 欄と小問番号({"欄": [{"欄ID": "1", "設問ID": "1", "ページ": 1, "枠": [0.1, 0.2, 0.9, 0.9]}, {"欄ID": "1b", "設問ID": "1", "ページ": 2, "枠": [0.1, 0.1, 0.9, 0.9]},
                                   {"欄ID": "2", "設問ID": "2", "ページ": 4, "枠": [0.1, 0.2, 0.9, 0.9]}],
                            "用紙の欄": [{"種類": "小問番号", "ページ": 1, "枠": [0.05, 0.15, 0.08, 0.17], "設問ID": "1"},
                                       {"種類": "小問番号", "ページ": 3, "枠": [0.05, 0.15, 0.08, 0.17], "設問ID": "2"}]})
        当 = len(純) == 1 and "欄 2（4ページ）" in 純[0] and "1つ前のページに同じ設問の欄もない" in 純[0]
        ok &= 当
        print(f"  {'○' if 当 else '×'} 続きのページの欄は通り、小問番号のないページで前のページに同じ設問の欄もない欄は止まる（A2・D-282）: {len(純)}")
        # D-283: 同じ種類・ページの用紙の欄が重なって2つあれば止める（重ならない2つは止めない・直しを外すと止まらない）
        global 用紙の欄の重なりも見る
        def 重ねて(枠2, 旗=True):
            global 用紙の欄の重なりも見る
            d = json.loads(json.dumps(下))
            d["用紙の欄"] += [{"種類": "添削者欄", "ページ": 1, "枠": [0.02, 0.005, 0.2, 0.03]}, {"種類": "添削者欄", "ページ": 1, "枠": 枠2}]
            用紙の欄の重なりも見る = 旗
            回す(d, 行も=False)
            r = any(x[0] == "止める" and "重なっている" in x[2] for x in 確かめる(答案))
            用紙の欄の重なりも見る = True
            return r
        重 = [重ねて([0.022, 0.006, 0.202, 0.031]), 重ねて([0.25, 0.005, 0.4, 0.03]), 重ねて([0.022, 0.006, 0.202, 0.031], 旗=False)]
        当 = 重 == [True, False, False]
        ok &= 当
        print(f"  {'○' if 当 else '×'} 用紙の欄の重なり（重なる2つ 止まる・重ならない2つ 止めない・直しを外すと止まらない）: {重}（D-283）")
        得た = [見る2(得枠, 注枠), 見る2(得枠, 注枠, 旗=False), 見る2(得枠)]
        当 = 得た[0] == (3, False) and 得た[1][0] == 4 and 得た[2][1]
        ok &= 当
        print(f"  {'○' if 当 else '×'} 得点欄の線は行に数えない（直しを外すと1行多い）・注意書きの枠を書けば「枠の下の外」で止まらない（書かないと止まる）: {得た}（D-233）")
        決 = 回す(下)
        位置 = 読む(答案 / "行の位置.json")["欄"]
        数 = [位置[k]["筆跡のある行数"] for k in ("1", "2")]
        当 = 数 == [3, 1] and not 決
        ok &= 当
        print(f"  {'○' if 当 else '×'} マス目の短い最後の行・印刷の「40字」・細く斜めの罫線が通る: 行 {数}（期待 [3, 1]）・止め {sorted(決) or 'なし'}")
        当 = 位置["2"]["罫線の数"] == 3
        ok &= 当
        print(f"  {'○' if 当 else '×'} 細く斜めの罫線を3本とも見つける（1行ずつでは黒の割合に届かない）: {位置['2']['罫線の数']} 本")
        for 名, 変, 狙い in (("マス目の印がない（短い最後の行を見落とし、行がずれる）", lambda e: e.pop("マス目"), "切り抜きの外"),
                             ("印刷を書いていない", lambda e: e.pop("印刷"), "切り抜きの外"),
                             ("印刷の枠が大きい", lambda e: e["印刷"][0]["枠"].__setitem__(0, 0.5), "印刷"),
                             ("印刷の枠が行にかかる", lambda e: e["印刷"][0]["枠"].__setitem__(1, (150 + c + 14 + 5) / H), "印刷"),
                             ("印刷の枠に黒い所がない", lambda e: e["印刷"][0].update(枠=[0.6, (y2 - 4) / H, 0.62, (y2 + 2) / H]), "印刷"),
                             ("印刷の文が空", lambda e: e["印刷"][0].update(文=" "), "印刷")):
            d = json.loads(json.dumps(下))
            変(d["欄"][0])
            決 = 回す(d)
            当 = 狙い in 決
            ok &= 当
            print(f"  {'○' if 当 else '×'} {名}: 狙い {狙い}・出た {sorted(決) or '止まらない'}")
        回す(下)
        d = json.loads(json.dumps(下))
        d["欄"][0]["印刷"][0]["枠"][0] -= 0.002
        決 = 回す(d, 行も=False)
        当 = "行の位置" in 決
        ok &= 当
        print(f"  {'○' if 当 else '×'} 行 の後に印刷の枠を変えた: 狙い 行の位置・出た {sorted(決) or '止まらない'}")
    return ok


def _破線のマス目の原本(pdf, 字):
    """試す_破線のマス目 の作り話の答案（D-205）: 20×5 マス・縦の線は破線・4行目の途中まで書いて5行目は空・点の汚れ1つ。"""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_font(fontname="zen", fontfile=_フォント())
    c, k = 19, 0
    for r in range(5):
        y = 150 + r * (c + 16)
        page.draw_rect(fitz.Rect(90, y, 90 + 20 * c, y + c), color=(0, 0, 0), width=0.8)
        for j in range(1, 20):
            page.draw_line((90 + j * c, y), (90 + j * c, y + c), color=(0, 0, 0), width=0.8, dashes="[2 1] 0")
        for j in range(20 if r < 3 else 6 if r == 3 else 0):
            page.insert_text((90 + j * c + 3, y + c - 4), 字[k % len(字)], fontsize=13, fontname="zen")
            k += 1
    doc.save(pdf)


def 試す_破線のマス目() -> bool:
    """D-205: 破線のマス目の空の行を行に数えない。直しを外すと 5 行になる。字のある行は落とさない。"""
    global 破線のマス目も見る
    print("破線のマス目の空の行（20×5・D-205）:")
    with tempfile.TemporaryDirectory() as t:
        pdf = Path(t) / "a.pdf"
        _破線のマス目の原本(pdf, "作り話の答えをマス目に書いてみたところです続き")
        img = 灰色(fitz.open(pdf)[0])
        枠 = [80 / 595, 142 / 842, 480 / 595, (150 + 5 * 35 + 2) / 842]
        今 = 行を求める(img, 枠, 短い線=True)
        切 = [[枠[0], r["上"][0] + min(r["上"][1], 0), 枠[2], r["下"][0] + max(r["下"][1], 0)] for r in 今["行"]]
        外 = 切り抜きの外の筆跡(img, 枠, 切, 短い線=True)[0]
        破線のマス目も見る = False
        try:
            前 = 行を求める(img, 枠, 短い線=True)
        finally:
            破線のマス目も見る = True
        当 = 今["筆跡のある行数"] == 4 and 外 <= 外の筆跡の下限 and 前["筆跡のある行数"] == 5
        print(f"  {'○' if 当 else '×'} 行 {今['筆跡のある行数']}（期待 4）・切り抜きの外 {外}・（直しを外すと）{前['筆跡のある行数']} 行")
        return 当


def _原本(pdf, c, 字, 短い行に字=True):
    """試す_短いマス目と小さな続き の作り話の答案（D-199）。"""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_font(fontname="zen", fontfile=_フォント())
    k = 0
    for r, n in enumerate((20, 5)):
        y = 150 + r * (c + 14)
        page.draw_line((80, y), (80 + n * c, y), color=(0, 0, 0), width=1.0)
        page.draw_line((80, y + c), (80 + n * c, y + c), color=(0, 0, 0), width=1.0)
        for j in range(n + 1):
            page.draw_line((80 + j * c, y), (80 + j * c, y + c), color=(0, 0, 0), width=0.8)
        for j in range(n if r == 0 else (4 if 短い行に字 else 0)):
            page.insert_text((80 + j * c + 3, y + c - 4), 字[k], fontsize=15, fontname="zen")
            k += 1
    for j in range(3):   # 罫線3本（間 40pt）・3行目の続きを最後の罫線のすぐ下の右に小さく
        page.draw_line((70, 400 + 40 * j), (500, 400 + 40 * j), color=(0, 0, 0), width=0.8)
    for j, s in enumerate(("作り話の一行目の答えです。", "作り話の二行目の答えです。")):
        page.insert_text((80, 400 + 40 * j - 7), s, fontsize=20, fontname="zen")
    page.insert_text((80, 400 + 40 * 2 - 7), "作り話の三行目の答えで", fontsize=20, fontname="zen")
    page.insert_text((380, 400 + 40 * 2 + 18.5), "つづける", fontsize=22, fontname="zen")
    doc.save(pdf)


def 試す_短いマス目と小さな続き() -> bool:
    """D-199（名大英語A 2023）: ①マス目 20＋5（行の間が空いた形・5マスの行は欄の幅の 1/4 ほど）②最後の罫線のすぐ下の右寄りに小さく書いた続き。
    直しを外すと（マス目の短い行も見る・下の小さな続きも見る を False）止まることも見る。"""
    global マス目の短い行も見る, 下の小さな続きも見る
    ok = True
    print("マス目の短い最後の行（20＋5）と最後の罫線の下の小さな続き（D-199）:")
    import contextlib, io
    with tempfile.TemporaryDirectory() as t:
        R = Path(t)
        (R / "受領").mkdir()
        pdf = R / "受領" / "答案01.pdf"
        c, 字 = 21.5, "作り話の答えをマス目に書いてみたところです続きの四字"

        def 原本(短い行に字=True):
            _原本(pdf, c, 字, 短い行に字)
            return SHA(pdf)
        sha = 原本()
        答案 = R / "答案" / "答案01"
        答案.mkdir(parents=True)
        H = 842
        欄1 = {"欄ID": "1", "設問ID": "1", "ページ": 1, "枠": [70 / 595, 140 / H, 540 / 595, (150 + 2 * c + 14 + 8) / H],
              "向き": "横", "種類": "文", "行": [字[:20], 字[20:24]], "マス目": True}
        欄2 = {"欄ID": "2", "設問ID": "2", "ページ": 1, "枠": [60 / 595, 355 / H, 520 / 595, 522 / H], "向き": "横", "種類": "文",
              "行": ["作り話の答えです。", "作り話の答えです。", "作り話の答えで", "つづける"]}
        下 = {"答案ID": "答案01", "課題ID": "英語_作り話_2023", "道具": "作り話",
             "原本": {"ファイル": "受領/答案01.pdf", "SHA256": sha, "ページ数": 1}, "欄": [欄1, 欄2],
             "用紙の欄": [{"種類": "一言欄", "ページ": 1, "枠": [60 / 595, 700 / H, 300 / 595, 780 / H]},
                        {"種類": "講評欄", "ページ": 1, "枠": [310 / 595, 700 / H, 535 / 595, 780 / H]},
                        {"種類": "記名欄", "ページ": 1, "枠": [60 / 595, 40 / H, 535 / 595, 100 / H]}],
             "あなたからの一言": "", "記名": {"氏名": "見本 太郎", "講座": "作り話の講座 2023"}}

        def 回す(d):
            書く(答案 / "読み取り_下書き.json", d)
            with contextlib.redirect_stdout(io.StringIO()):
                行の位置を作る(答案)
            return {x[1] for x in 確かめる(答案) if x[0] == "止める"}, 読む(答案 / "行の位置.json")["欄"]

        決, 位置 = 回す(下)
        数 = [位置[k]["筆跡のある行数"] for k in ("1", "2")]
        当 = 数 == [2, 4] and not 決 and 位置["1"]["罫線の数"] == 4
        ok &= 当
        print(f"  {'○' if 当 else '×'} 20＋5 マスの短い行と罫線の下の小さな続きが行になる: 行 {数}（期待 [2, 4]）・マス目の線 {位置['1']['罫線の数']}（期待 4）・止め {sorted(決) or 'なし'}")
        d = json.loads(json.dumps(下))
        d["欄"][0]["行"] = [字[:20]]
        d["原本"]["SHA256"] = 原本(短い行に字=False)
        決2, 位置2 = 回す(d)
        下["原本"]["SHA256"] = 原本()
        当 = 位置2["1"]["筆跡のある行数"] == 1 and not 決2
        ok &= 当
        print(f"  {'○' if 当 else '×'} 短い行が空（20 字以内）でも通る: 行 {位置2['1']['筆跡のある行数']}・止め {sorted(決2) or 'なし'}")
        # D-205: 確かめる が止めなら 凍結 のコマンドは断る（理由を書けば記録に残して通る）。直しを外すと断らない
        global 止めがあれば凍結しない
        d = json.loads(json.dumps(下))
        d["欄"][0]["行"] = [字[:20]]   # 2行目を落とした（行の数の止め）
        回す(d)   # 下書きを書く（答案の原本は 下 と同じ）
        try:
            凍結の前に確かめる(答案)
            断る = False
        except SystemExit as e:
            断る = "行の数" in str(e)
        残る = 凍結の前に確かめる(答案, "作り話の理由").get("止めのまま", {}).get("理由") == "作り話の理由"
        止めがあれば凍結しない = False
        try:
            外す = 凍結の前に確かめる(答案) == {}
        finally:
            止めがあれば凍結しない = True
        書く(答案 / "読み取り_下書き.json", 下)
        当 = 断る and 残る and 外す and 凍結の前に確かめる(答案) == {}
        ok &= 当
        print(f"  {'○' if 当 else '×'} 確かめる が止めなら凍結を断る（{断る}）・理由つきなら記録に残す（{残る}）・（直しを外すと）断らない（{外す}・D-205）")
        for 名, 旗 in (("マス目の短い行も見る", "マス目"), ("下の小さな続きも見る", "続き")):
            前 = (マス目の短い行も見る, 下の小さな続きも見る)
            if 旗 == "マス目":
                マス目の短い行も見る = False
            else:
                下の小さな続きも見る = False
            try:
                決3, _ = 回す(下)
            finally:
                マス目の短い行も見る, 下の小さな続きも見る = 前
            当 = bool(決3)
            ok &= 当
            print(f"  {'○' if 当 else '×'} 直しを外す（{名} = False）と止まる: {sorted(決3) or '止まらない'}")
    return ok


カッコの英文 = ["Under the tall trees near the old bridge the children found a small wooden box",
              "that nobody had opened",
              "for many years."]   # 自作の英文（A-11）。2行目・3行目は数語だけの短い行
カッコの読み = ["(Under the tall trees) (near the old bridge) the children found [a small wooden box]",
              "<that nobody had opened",
              "(for many years)>."]


def カッコの原本(p: Path):
    """作り話の答案（A-11）: 印刷の英文3行に生徒の手書きらしいカッコ、その下に和訳の欄（罫線2本）。英文の行の高さ 30pt。"""
    doc = fitz.open()
    pg = doc.new_page(width=595, height=842)
    for j, t in enumerate(カッコの英文):
        pg.insert_text((80, 160 + 30 * j), t, fontsize=11, fontname="helv")
    for j, 読 in enumerate(カッコの読み):   # 読みのカッコの位置を、カッコを除いた英文の字の位置に写して描く
        印刷, k = カッコの英文[j], 0
        for c in 読:
            if c in カッコの字:
                bx = 80 + fitz.get_text_length(印刷[:k], fontname="helv", fontsize=11) + (-3.5 if c in "([<" else 1.5)
                yb = 160 + 30 * j
                d = 1 if c in "([<" else -1
                if c in "()":
                    pg.draw_bezier((bx + 2 * d, yb - 12), (bx - 2 * d, yb - 7), (bx - 2 * d, yb + 1), (bx + 2 * d, yb + 5), color=(0, 0, 0), width=1.1)
                elif c in "[]":
                    pg.draw_polyline([(bx + 3 * d, yb - 12), (bx, yb - 12), (bx, yb + 5), (bx + 3 * d, yb + 5)], color=(0, 0, 0), width=1.1)
                else:
                    pg.draw_polyline([(bx + 4 * d, yb - 12), (bx, yb - 4), (bx + 4 * d, yb + 5)], color=(0, 0, 0), width=1.1)
            elif k < len(印刷) and c == 印刷[k]:
                k += 1
    for j in range(3):
        pg.draw_line((80, 260 + 34 * j), (480, 260 + 34 * j), color=(0, 0, 0), width=1.0)
    pg.insert_font(fontname="zen", fontfile=str(_フォント()))
    for j, t in enumerate(["作り話の和訳の一行目です。", "二行目も書きます。"]):
        pg.insert_text((90, 260 + 34 * j + 26), t, fontsize=18, fontname="zen")
    doc.save(p)


def 試す_足の印刷() -> bool:
    """用紙の下の印刷（講座名とページ番号・D-228・作り話の3ページの用紙）: 最後の罫線の下の印刷を行・枠の下の外に数えない。印刷のすぐ上に書いた行は行になり、
    帯は印刷の手前で終わる。生徒の字が印刷の上に書かれた1ページだけの答案・印刷の位置がページごとに違う用紙は今までどおり。"""
    global 足の印刷を外す
    def 紙(下の字=False, 高さ=(803, 803, 803), n=3):
        d = fitz.open()
        for k in range(n):
            pg = d.new_page(width=595, height=842)
            pg.draw_rect(fitz.Rect(40, 100, 555, 812), color=(0, 0, 0), width=1.0)
            pg.insert_text((200, 高さ[k]), f"Eigo 2099 ({k + 1}/3) page", fontsize=17)
            if k == n - 1:
                for j in range(4):
                    pg.draw_line((80, 660 + 34 * j), (500, 660 + 34 * j), color=(0, 0, 0), width=1.0)
                for j in range(3):
                    pg.insert_text((90, 688 + 34 * j), "my answer goes here", fontsize=20)
                if 下の字:
                    pg.insert_text((90, 785), "the end now", fontsize=18)
        return 灰色(d[n - 1]), d
    def 見る(下の字, 下, **k):
        img, d = 紙(下の字, **k)
        枠 = [70 / 595, 650 / 842, 510 / 595, 下 / 842]
        e = {"欄ID": "1", "ページ": n_(d), "枠": 枠, "種類": "文"}
        v = 行を求める(img, 枠)
        return v["筆跡のある行数"], 枠の下の外の筆跡(img, {"欄": [e], "用紙の欄": []}, e)[0] > 外の筆跡の下限, max(線のy(g["下"], 0.5) for g in v["行"]) < 790 / 842
    n_ = lambda d: len(d)
    有 = 足(紙()[0])
    結 = [見る(False, 766), 見る(True, 789), 見る(True, 810)]
    足の印刷を外す = False
    try:
        外 = [見る(False, 766), 見る(True, 810)]
    finally:
        足の印刷を外す = True
    なし = [足(紙(n=1)[0]), 足(紙(高さ=(800, 770, 740))[0])]
    当 = bool(有) and 0.93 < 有[1] < 0.945 and 結 == [(3, False, True), (4, False, True), (4, False, True)] and 外[0][1] and 外[1] != (4, False, True) and なし == [None, None]
    print(f"  {'○' if 当 else '×'} 用紙の下の印刷: 行に数えない・すぐ上の行は行になり印刷の手前で終わる {結}・直しを外すと {外}・1ページ／そろわない用紙は探さない {なし}（D-228）")
    return 当


def 試す_罫線の下の続き() -> bool:
    """最後の罫線のすぐ下の小さな書き足し（D-226・作り話）: 書いた欄だけ1行足す・書かなければ行にせず離れた筆跡と数える・字の尾（g）は数えない・筆跡がなければ足さない。"""
    global 罫線の下の続きも見る
    枠 = [70 / 595, 130 / 842, 500 / 595, 290 / 842]
    def 紙(下の字=None, 尾=False):
        d = fitz.open()
        pg = d.new_page(width=595, height=842)
        for j in range(3):
            pg.draw_line((80, 140 + 40 * j), (480, 140 + 40 * j), color=(0, 0, 0), width=1.0)
        for j in range(2):
            pg.insert_text((90, 172 + 40 * j), "abc nor move", fontsize=20)
        if 尾:   # 罫線の上の字から下へ垂れた尾
            pg.draw_line((300, 205), (296, 229), color=(0, 0, 0), width=1.6)
        if 下の字:
            pg.insert_text((200, 233), 下の字, fontsize=11)
        return 灰色(pg)
    def 見る(img, 続き):
        v = 行を求める(img, 枠, 下の続き=続き)
        線 = 罫線を探す(img, 枠)
        return v["筆跡のある行数"], 罫線の下の離れた筆跡(img, 枠, 線[-1], 40 / 842)[0] > 離れた筆跡の下限
    結 = [見る(紙("te"), True), 見る(紙("te"), False), 見る(紙(尾=True), False), 見る(紙(尾=True), True), 見る(紙(), True)]
    罫線の下の続きも見る = False
    外 = 見る(紙("te"), True)[0]
    罫線の下の続きも見る = True
    当 = 結 == [(3, True), (2, True), (2, False), (2, False), (2, False)] and 外 == 2
    print(f"  {'○' if 当 else '×'} 最後の罫線のすぐ下の小さな書き足し: 書けば3行・書かなければ2行で印・字の尾と空は足さない {結}・直しを外すと {外} 行（D-226）")
    return 当


def 試す_行の頭の印刷の罫線() -> bool:
    """行の頭の印刷のある1行目の罫線は、印刷の右から欄の右までの短い線（自由英作文の書き出し・A-12 予行演習の2講座目）。
    欄の幅で探すと見つからず、行が1つ足りなくなる。印刷の右から探せば4行になる。"""
    import contextlib, io
    print("行の頭の印刷の短い罫線（A-12 予行演習の2講座目）:")
    with tempfile.TemporaryDirectory() as t:
        R = Path(t)
        (R / "受領").mkdir()
        pdf = R / "受領" / "答案01.pdf"
        doc = fitz.open()
        page = doc.new_page(width=595, height=842)
        page.insert_font(fontname="zen", fontfile=_フォント())
        page.insert_text((75, 194), "作り話の書き出しです。", fontsize=16, fontname="zen")   # 印刷（行の頭）
        page.draw_line((340, 200), (525, 200), color=(0, 0, 0), width=1.0)                 # 印刷の右だけの短い罫線
        page.insert_text((350, 194), "続きの答え", fontsize=18, fontname="zen")
        for j in range(1, 4):
            page.draw_line((70, 200 + 34 * j), (525, 200 + 34 * j), color=(0, 0, 0), width=1.0)
            page.insert_text((80, 200 + 34 * j - 7), f"作り話の答えの{j + 1}行目です。", fontsize=18, fontname="zen")
        page.draw_rect(fitz.Rect(60, 700, 300, 780), color=(0, 0, 0), width=0.8)
        doc.save(pdf)
        H = 842
        欄 = {"欄ID": "1", "設問ID": "1", "ページ": 1, "枠": [65 / 595, 168 / H, 530 / 595, 308 / H], "向き": "横", "種類": "文",
             "行": ["続きの答え"] + [f"作り話の答えの{j + 1}行目です。" for j in range(1, 4)],
             "行の頭の印刷": [{"行": 0, "右": 335 / 595, "文": "作り話の書き出しです。"}]}
        答案 = R / "答案" / "答案01"
        答案.mkdir(parents=True)
        下 = {"答案ID": "答案01", "課題ID": "英語_作り話_01", "道具": "作り話",
             "原本": {"ファイル": "受領/答案01.pdf", "SHA256": SHA(pdf), "ページ数": 1}, "欄": [欄],
             "用紙の欄": [{"種類": "一言欄", "ページ": 1, "枠": [60 / 595, 700 / H, 300 / 595, 780 / H]},
                        {"種類": "記名欄", "ページ": 1, "枠": [60 / 595, 40 / H, 535 / 595, 100 / H]}],
             "あなたからの一言": "", "記名": {"氏名": "見本 太郎", "講座": "作り話の講座（第1回）"}}
        書く(答案 / "読み取り_下書き.json", 下)
        with contextlib.redirect_stdout(io.StringIO()):
            行の位置を作る(答案)
        v = 読む(答案 / "行の位置.json")["欄"]["1"]
        止 = {x[1] for x in 確かめる(答案) if x[0] == "止める"}
        img = 灰色(fitz.open(pdf)[0])
        欄の幅だけ = 行を求める(img, 欄["枠"])["筆跡のある行数"]
        a = v["罫線の数"] == 4 and v["筆跡のある行数"] == 4 and not 止
        b = 欄の幅だけ == 3
        print(f"  {'○' if a else '×'} 印刷の右から探すと罫線 4・行 4・止めなし（罫線 {v['罫線の数']}・行 {v['筆跡のある行数']}・止め {sorted(止) or 'なし'}）")
        print(f"  {'○' if b else '×'} 欄の幅だけで探すと行が1つ足りない（行 {欄の幅だけ}）")
        return a and b


def 試す_記号の欄の行() -> bool:
    """下線1本の上に書いた記号の欄（選択の答え）にも行の位置ができる（誤りの記号に下線を引くため・A-12 予行演習の5講座目・D-105）。
    罫線のない記号の欄（丸で囲む形など）には作らない。"""
    import contextlib, io
    print("記号の欄の行の位置（A-12 予行演習の5講座目）:")
    with tempfile.TemporaryDirectory() as t:
        R = Path(t)
        (R / "受領").mkdir()
        pdf = R / "受領" / "答案01.pdf"
        doc = fitz.open()
        page = doc.new_page(width=595, height=842)
        page.insert_font(fontname="zen", fontfile=_フォント())
        page.draw_line((80, 230), (240, 230), color=(0, 0, 0), width=1.0)   # 記号を書く下線
        page.insert_text((120, 222), "C", fontsize=20, fontname="zen")
        page.insert_text((120, 400), "B", fontsize=20, fontname="zen")      # 罫線のない記号の欄
        doc.save(pdf)
        H = 842
        欄1 = {"欄ID": "1", "設問ID": "1", "ページ": 1, "枠": [77 / 595, 192 / H, 243 / 595, 235 / H], "向き": "横", "種類": "記号", "行": ["C"]}
        欄2 = {"欄ID": "2", "設問ID": "2", "ページ": 1, "枠": [100 / 595, 370 / H, 200 / 595, 410 / H], "向き": "横", "種類": "記号", "行": ["B"]}
        答案 = R / "答案" / "答案01"
        答案.mkdir(parents=True)
        下 = {"答案ID": "答案01", "課題ID": "英語_作り話_01", "道具": "作り話",
             "原本": {"ファイル": "受領/答案01.pdf", "SHA256": SHA(pdf), "ページ数": 1}, "欄": [欄1, 欄2],
             "用紙の欄": [{"種類": "記名欄", "ページ": 1, "枠": [60 / 595, 40 / H, 535 / 595, 100 / H]}],
             "あなたからの一言": "", "記名": {"氏名": "見本 太郎", "講座": "作り話の講座（第1回）"}}
        書く(答案 / "読み取り_下書き.json", 下)
        with contextlib.redirect_stdout(io.StringIO()):
            行の位置を作る(答案)
        v = 読む(答案 / "行の位置.json")["欄"]
        止 = {x[1] for x in 確かめる(答案) if x[0] == "止める"}
        a = "1" in v and v["1"]["筆跡のある行数"] == 1 and not 止
        b = "2" not in v
        print(f"  {'○' if a else '×'} 罫線の上の記号の欄に行が1つ（{v.get('1', {}).get('筆跡のある行数')}・止め {sorted(止) or 'なし'}）")
        print(f"  {'○' if b else '×'} 罫線のない記号の欄には行の位置を作らない")
        return a and b


def 試す_字の尾() -> bool:
    """書いた最後の行の g・p の尾が、空の次の行の帯へ垂れる（名大英語B・D-207）: 尾は数えない。次の行の字・つながらない字・深く垂れた字は数える。"""
    print("行の字の尾（空の次の行・D-207）:")
    ok = True
    with tempfile.TemporaryDirectory() as t:
        枠 = [60 / 595, 140 / 842, 530 / 595, 260 / 842]
        def 数(描く):
            doc = fitz.open()
            page = doc.new_page(width=595, height=842)
            for y in (160, 190, 220, 250):
                page.draw_line((70, y), (525, y), color=(0, 0, 0), width=1.0)
            for x in range(90, 400, 30):
                page.draw_line((x, 170), (x, 188), color=(0, 0, 0), width=2)   # 1行目の字
            描く(page)
            pdf = Path(t) / "a.pdf"
            doc.save(pdf)
            img = 灰色(fitz.open(pdf)[0])
            v = 行を求める(img, 枠)
            切 = [行の枠(枠, r) for r in v["行"][:1]]
            return 切り抜きの外の筆跡(img, 枠, 切)[0], 切り抜きの外の筆跡(img, 枠, 切, 尾=行の字の尾(img, 枠, v["行"][:1]))[0]
        def 尾(page, 下=200):
            for x in range(90, 400, 30):
                page.draw_line((x, 175), (x, 下), color=(0, 0, 0), width=2)
        前, 後 = 数(尾)
        当 = 前 > 外の筆跡の下限 and 後 <= 外の筆跡の下限
        ok &= 当
        print(f"  {'○' if 当 else '×'} 尾だけ: 直しなし {前}（止まる）・直しあり {後}（止まらない）")
        for 名, f in (("つながらない字", lambda p: [p.draw_line((x, 197), (x, 203), color=(0, 0, 0), width=2) for x in range(90, 400, 30)]),
                      ("深く垂れた字", lambda p: 尾(p, 212)),
                      ("尾とつながった横に長い書き込み", lambda p: (尾(p, 200), p.draw_line((90, 199), (390, 199), color=(0, 0, 0), width=2)))):
            前, 後 = 数(f)
            当 = 前 > 外の筆跡の下限 and 後 > 外の筆跡の下限
            ok &= 当
            print(f"  {'○' if 当 else '×'} {名}は数える: 前 {前}・後 {後}（どちらも止まる）")
    # 確かめる を通す: 1行だけ書いた欄で、行の数は合い、尾だけでは止まらない。直しを外すと 切り抜きの外 で止まる
    import contextlib, io
    global 尾を数えない
    with tempfile.TemporaryDirectory() as t:
        R = Path(t)
        (R / "受領").mkdir()
        pdf = R / "受領" / "答案01.pdf"
        doc = fitz.open()
        page = doc.new_page(width=595, height=842)
        for y in (160, 190, 220, 250):
            page.draw_line((70, y), (525, y), color=(0, 0, 0), width=1.0)
        for x in range(90, 400, 30):
            page.draw_line((x, 170), (x, 200), color=(0, 0, 0), width=2)
        doc.save(pdf)
        答案 = R / "答案" / "答案01"
        答案.mkdir(parents=True)
        書く(答案 / "読み取り_下書き.json", {"答案ID": "答案01", "課題ID": "英語_作り話_01", "道具": "作り話", "原本": {"ファイル": "受領/答案01.pdf", "SHA256": SHA(pdf), "ページ数": 1},
             "欄": [{"欄ID": "1", "設問ID": "1", "ページ": 1, "枠": 枠, "向き": "横", "種類": "文", "行": ["pppppppppp"]}],
             "用紙の欄": [{"種類": "記名欄", "ページ": 1, "枠": [60 / 595, 40 / 842, 535 / 595, 100 / 842]}], "あなたからの一言": "", "記名": {"氏名": "見本 太郎", "講座": "作り話の講座（第1回）"}})
        with contextlib.redirect_stdout(io.StringIO()):
            行の位置を作る(答案)
        止たち = lambda: {x[1] for x in 確かめる(答案) if x[0] == "止める"} & {"切り抜きの外", "行の数"}
        今 = 止たち()
        尾を数えない = False
        try:
            前 = 止たち()
        finally:
            尾を数えない = True
        当 = not 今 and 前 == {"切り抜きの外"}
        ok &= 当
        print(f"  {'○' if 当 else '×'} 確かめる: 尾だけでは止まらない {sorted(今) or 'なし'}・（直しを外すと）止まる {sorted(前)}")
    return ok


def 試す_下の書き足し() -> bool:
    """最後の罫線の下に罫線なしで、間を詰めて書き足した行（帯の境をまたぐ）を、筆跡の投影で1行ずつにする（2026-11-26_英語3講座 の不具合メモ 2）。
    下に1行だけ書いた欄は今までどおり（帯で1行）。直しを外すと、行の数か切り抜きの外で止まる。"""
    import contextlib, io
    global 下の書き足しも見る, 下の外も見る
    print("最後の罫線の下の書き足し（2026-11-26_英語3講座 の不具合メモ 2）:")
    ok = True
    with tempfile.TemporaryDirectory() as t:
        R = Path(t)
        (R / "受領").mkdir()
        pdf = R / "受領" / "答案01.pdf"
        doc = fitz.open()
        page = doc.new_page(width=595, height=842)
        page.insert_font(fontname="zen", fontfile=_フォント())
        H = 842
        欄たち = []
        for n, (y, 下の行) in enumerate(((150, 3), (450, 1))):   # 欄1: 下に3行（間隔の 0.8 倍）・欄2: 下に1行（今までどおり）
            # 欄の枠の線は描かない（本物の精読Ⅱ の用紙も、最後の罫線の下に線がない）
            for j in range(3):
                page.draw_line((70, y + 32 * j), (525, y + 32 * j), color=(0, 0, 0), width=1.2)
            行 = [f"作り話の{n + 1}の{j + 1}行目です。" for j in range(2)]
            for j in range(2):
                page.insert_text((80, y + 32 * j + 26), 行[j], fontsize=18, fontname="zen")
            for j in range(下の行):
                s = f"書き足しの{n + 1}の{j + 1}行目です。"
                page.insert_text((80, y + 64 + 20 + 25.6 * j), s, fontsize=16, fontname="zen")
                行.append(s)
            欄たち.append({"欄ID": str(n + 1), "設問ID": str(n + 1), "ページ": 1, "向き": "横", "種類": "文", "行": 行,
                        "枠": [60 / 595, (y - 40) / H, 535 / 595, (y + 64 + 26 * 下の行 + 16) / H]})
        doc.save(pdf)
        答案 = R / "答案" / "答案01"
        答案.mkdir(parents=True)
        下 = {"答案ID": "答案01", "課題ID": "英語_作り話_01", "道具": "作り話",
             "原本": {"ファイル": "受領/答案01.pdf", "SHA256": SHA(pdf), "ページ数": 1}, "欄": 欄たち,
             "用紙の欄": [{"種類": "記名欄", "ページ": 1, "枠": [60 / 595, 40 / H, 535 / 595, 100 / H]}],
             "あなたからの一言": "", "記名": {"氏名": "見本 太郎", "講座": "作り話の講座（第1回）"}}
        書く(答案 / "読み取り_下書き.json", 下)
        for 直し in (True, False):
            下の書き足しも見る = 直し
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    行の位置を作る(答案)
                v = 読む(答案 / "行の位置.json")["欄"]
                止 = {x[1] for x in 確かめる(答案) if x[0] == "止める"}
            finally:
                下の書き足しも見る = True
            数 = [v[k]["筆跡のある行数"] for k in ("1", "2")]
            if 直し:
                当 = 数 == [5, 3] and not 止
                print(f"  {'○' if 当 else '×'} 下に3行の欄は5行・下に1行の欄は3行で、止めなし（{数}・止め {sorted(止) or 'なし'}）")
            else:
                当 = bool(止 & {"行の数", "切り抜きの外"}) and 数[1] == 3
                print(f"  {'○' if 当 else '×'} 直しを外すと止まる（{数}・止め {sorted(止) or 'なし'}）・下に1行の欄は前と同じ3行")
            ok &= 当
        # 枠の下の外（D-170）: 読み取りの AI が枠を最後の罫線のすぐ下までで取ると、下の書き足しは行にならない → 止める
        狭い = dict(下, 欄=[dict(欄たち[0], 枠=欄たち[0]["枠"][:3] + [(150 + 64 + 4) / H], 行=欄たち[0]["行"][:2]), 欄たち[1]])   # 下の3行も読み落とした（いちばん危ない形）
        書く(答案 / "読み取り_下書き.json", 狭い)
        for 直し in (True, False):
            下の外も見る = 直し
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    行の位置を作る(答案)
                止 = {x[1] for x in 確かめる(答案) if x[0] == "止める"}
            finally:
                下の外も見る = True
            当 = 止 == ({"枠の下の外"} if 直し else set())
            print(f"  {'○' if 当 else '×'} 枠を最後の罫線のすぐ下までで取り、下の3行を読み落とした: {'止める' if 直し else '直しを外すと止まらない'}（止め {sorted(止) or 'なし'}）")
            ok &= 当
        # 枠の下の外に小さい印刷（行より低い）だけがある欄は止めない
        pdf2 = R / "受領" / "答案02.pdf"
        doc = fitz.open()
        page = doc.new_page(width=595, height=842)
        page.insert_font(fontname="zen", fontfile=_フォント())
        for j in range(3):
            page.draw_line((70, 150 + 32 * j), (525, 150 + 32 * j), color=(0, 0, 0), width=1.2)
        for j in range(2):
            page.insert_text((80, 150 + 32 * j + 26), f"作り話の印刷の{j + 1}行目です。", fontsize=18, fontname="zen")
        page.insert_text((80, 150 + 64 + 30), "（注）作り話の小さい印刷の字です。", fontsize=6, fontname="zen")
        doc.save(pdf2)
        答案2 = R / "答案" / "答案02"
        答案2.mkdir(parents=True)
        書く(答案2 / "読み取り_下書き.json", dict(下, 答案ID="答案02", 原本={"ファイル": "受領/答案02.pdf", "SHA256": SHA(pdf2), "ページ数": 1},
                                           欄=[dict(欄たち[0], 枠=[60 / 595, 110 / H, 535 / 595, (150 + 64 + 4) / H], 行=[f"作り話の印刷の{j + 1}行目です。" for j in range(2)])]))
        with contextlib.redirect_stdout(io.StringIO()):
            行の位置を作る(答案2)
        止 = {x[1] for x in 確かめる(答案2) if x[0] == "止める"}
        当 = "枠の下の外" not in 止
        print(f"  {'○' if 当 else '×'} 枠の下の外に行より低い小さい印刷だけ: 枠の下の外で止めない（止め {sorted(止) or 'なし'}）")
        ok &= 当
    return ok


def 試す_上の書き足し() -> bool:
    """最初の罫線の上に罫線なしで2行書き足した字（通し稽古 名大英語 答案02 の 2-4・C6 ②・D-285）。枠を字の上まで広げた欄は、上の2行が
    塊ごとの2行になる（今までは 上の外 の帯1つで、読み取り 4 行・筆跡 3 行の止め）。ふつうの枠のまま読み落とすと、確かめる が印「最初の罫線の上」を出す。
    書き足しのない欄には出さない。直しを外すと、広げた欄は行の数で止まり、ふつうの枠は黙って通る。"""
    import contextlib, io
    global 上の書き足しも見る
    print("最初の罫線の上の書き足し（C6 ②・D-285）:")
    ok = True
    with tempfile.TemporaryDirectory() as t:
        R = Path(t)
        (R / "受領").mkdir()
        pdf = R / "受領" / "答案01.pdf"
        doc = fitz.open()
        page = doc.new_page(width=595, height=842)
        page.insert_font(fontname="zen", fontfile=_フォント())
        H = 842
        欄たち = []
        for n, (y, 上の行) in enumerate(((250, 2), (550, 0))):   # 欄1: 最初の罫線の上に2行（間隔の 0.6 倍で詰めて）・欄2: 書き足しなし
            for j in range(3):
                page.draw_line((70, y + 32 * j), (525, y + 32 * j), color=(0, 0, 0), width=1.2)
            行 = []
            for j in range(上の行):
                s = f"上の書き足しの{n + 1}の{上の行 - j}行目です。"
                page.insert_text((80, y - 5 - 19 * j), s, fontsize=14, fontname="zen")
                行.insert(0, s)
            for j in range(2):
                s = f"作り話の{n + 1}の{j + 1}行目です。"
                page.insert_text((80, y + 32 * j + 26), s, fontsize=18, fontname="zen")
                行.append(s)
            欄たち.append({"欄ID": str(n + 1), "設問ID": str(n + 1), "ページ": 1, "向き": "横", "種類": "文", "行": 行,
                        "枠": [60 / 595, (y - 4) / H, 535 / 595, (y + 64 + 8) / H]})
        doc.save(pdf)
        答案 = R / "答案" / "答案01"
        答案.mkdir(parents=True)
        下 = {"答案ID": "答案01", "課題ID": "英語_作り話_01", "道具": "作り話",
             "原本": {"ファイル": "受領/答案01.pdf", "SHA256": SHA(pdf), "ページ数": 1}, "欄": 欄たち,
             "用紙の欄": [{"種類": "記名欄", "ページ": 1, "枠": [60 / 595, 40 / H, 535 / 595, 100 / H]}],
             "あなたからの一言": "", "記名": {"氏名": "見本 太郎", "講座": "作り話の講座（第1回）"}}
        広い = dict(下, 欄=[dict(欄たち[0], 枠=[欄たち[0]["枠"][0], (250 - 50) / H] + 欄たち[0]["枠"][2:]), 欄たち[1]])   # 手順書 02 の A-3: 枠を字の上まで広げた
        狭い = dict(下, 欄=[dict(欄たち[0], 行=欄たち[0]["行"][2:]), 欄たち[1]])   # ふつうの枠のまま、上の2行を読み落とした
        for 名, d in (("広げた枠", 広い), ("ふつうの枠", 狭い)):
            書く(答案 / "読み取り_下書き.json", d)
            for 直し in (True, False):
                上の書き足しも見る = 直し
                try:
                    with contextlib.redirect_stdout(io.StringIO()):
                        行の位置を作る(答案)
                    v = 読む(答案 / "行の位置.json")["欄"]
                    出 = 確かめる(答案)
                finally:
                    上の書き足しも見る = True
                止 = {x[1] for x in 出 if x[0] == "止める"}
                印 = {(x[1], x[2].split(":")[0]) for x in 出 if x[0] == "印"}
                数 = [v[k]["筆跡のある行数"] for k in ("1", "2")]
                上印 = {k for 決, k in 印 if 決 == "最初の罫線の上"}
                if 名 == "広げた枠" and 直し:
                    当 = 数 == [4, 2] and "行の数" not in 止 and not 上印
                    print(f"  {'○' if 当 else '×'} 枠を上の字の上まで広げた欄は上の2行が2行になる・書き足しのない欄は2行・印なし（{数}・止め {sorted(止) or 'なし'}）")
                elif 名 == "広げた枠":
                    当 = 数[0] == 3 and "行の数" in 止
                    print(f"  {'○' if 当 else '×'} 直しを外すと上の2行が1行になり、行の数で止まる（{数}・止め {sorted(止) or 'なし'}）")
                elif 直し:
                    当 = len(上印) == 1 and next(iter(上印)).endswith("1") and 数 == [2, 2]
                    print(f"  {'○' if 当 else '×'} ふつうの枠のまま上の2行を読み落とすと印「最初の罫線の上」が欄1 にだけ出る（{sorted(上印) or 'なし'}）")
                else:
                    当 = not 上印
                    print(f"  {'○' if 当 else '×'} 直しを外すと印が出ない（{sorted(上印) or 'なし'}）")
                ok &= 当
    return ok


def _絵の形(png: Path, 上=0.0) -> tuple[list, list]:
    """画像の黒い画素の割合を、縦と横にそれぞれ 40 に分けて数えた形（拡大と切り抜きが同じ所を写すかを比べる）。上: 上の何割を除くか。"""
    pix = fitz.Pixmap(str(png))
    if pix.n != 1:
        pix = fitz.Pixmap(fitz.csGRAY, pix)
    w, h, s = pix.width, pix.height, pix.samples
    y0 = int(上 * h)
    行, 列 = [0] * 40, [0] * 40
    for y in range(y0, h, 2):
        for x in range(0, w, 2):
            if s[y * w + x] < 128:
                行[(y - y0) * 40 // (h - y0)] += 1
                列[x * 40 // w] += 1
    return 行, 列


def _似る(a: list, b: list) -> float:
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    sa = sum((x - ma) ** 2 for x in a) ** 0.5
    sb = sum((x - mb) ** 2 for x in b) ** 0.5
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (sa * sb) if sa and sb else 0.0


def 試す_傾きと薄い罫線() -> bool:
    """D-249（2026-12-03_英語5講座 の不具合メモ 1・2）: 傾いたスキャン・薄い灰色の罫線・一部だけ薄い罫線・罫線に重なる字・解答欄の枠線を、
    作り話の用紙で 行 → 確かめる まで通す。枠の上下を 0.01 ずらしても行と罫線の数が変わらないことと、直しを外すと落ちることも見る。"""
    import contextlib, io, math
    global 傾いた薄い線も探す, 枠の線を除く, 薄い字も読む, 小さい2行も分ける
    print("傾きと薄い罫線（D-249）:")
    ok = True
    H, W, P = 842, 595, 32
    三行 = [f"作り話の答えの{j + 1}行目です。長く書いて右まで" for j in range(3)]

    def 用紙(色=((0, 0, 0),) * 4, 右だけ薄い=None, 重ねる=False, 枠線=True, 字の色=(0, 0, 0), 小さく2行=False):
        src = fitz.open()
        pg = src.new_page(width=W, height=H)
        pg.insert_font(fontname="zen", fontfile=_フォント())
        if 枠線:   # 解答欄の枠（上の線は最初の罫線の 1.5 間隔上・答案10 と同じ形）
            pg.draw_rect(fitz.Rect(25, 150 - 1.5 * P, 570, 150 + 3 * P + 0.6 * P), width=0.8)   # 左右の縦の線は欄の枠から離す（傾くと角が欄に入る）
        for j in range(4):
            y = 150 + P * j
            if 右だけ薄い is not None:
                pg.draw_line((70, y), (300, y), color=(0, 0, 0), width=0.7)
                pg.draw_line((300, y), (525, y), color=右だけ薄い, width=0.7)
            else:
                pg.draw_line((70, y), (525, y), color=色[j], width=0.7)   # 細い罫線（本物は 2〜3 画素）
        for j, t in enumerate(三行):
            if 小さく2行 and j == 2:   # B1 案3: 3つ目の間に半分の高さの字を2行（作り話の答えの3行目を2つに分けて）
                pg.insert_text((80, 150 + P * j + 13), t + t[:8], fontsize=11, fontname="zen", color=字の色)
                pg.insert_text((80, 150 + P * j + 27), t + t[:8], fontsize=11, fontname="zen", color=字の色)
                continue
            pg.insert_text((80, 150 + P * j + 26 + (5 if 重ねる and j == 1 else 0)), t, fontsize=18 if not (重ねる and j == 1) else 22, fontname="zen", color=字の色)
        return src

    def 傾ける(src, 度):
        if not 度:
            return src
        doc = fitz.open()
        doc.new_page(width=W, height=H).show_pdf_page(fitz.Rect(0, 0, W, H), src, 0, rotate=度)
        return doc

    with tempfile.TemporaryDirectory() as t:
        R = Path(t)
        (R / "受領").mkdir()
        pdf = R / "受領" / "答案01.pdf"
        答案 = R / "答案" / "答案01"
        答案.mkdir(parents=True)

        def 回す(doc, 度=0, ずらす=0.0):
            doc.save(pdf)
            dy = abs(math.sin(math.radians(度))) * 240 / H
            枠 = [66 / W, (150 - P) / H - dy + ずらす, 529 / W, (150 + 3 * P + 14) / H + dy + ずらす]
            下 = {"答案ID": "答案01", "課題ID": "英語_作り話_01", "道具": "作り話",
                 "原本": {"ファイル": "受領/答案01.pdf", "SHA256": SHA(pdf), "ページ数": 1},
                 "欄": [{"欄ID": "1", "設問ID": "1", "ページ": 1, "枠": 枠, "向き": "横", "種類": "文", "行": 三行}],
                 "用紙の欄": [{"種類": "一言欄", "ページ": 1, "枠": [60 / W, 700 / H, 300 / W, 780 / H]},
                            {"種類": "講評欄", "ページ": 1, "枠": [310 / W, 700 / H, 535 / W, 780 / H]},
                            {"種類": "記名欄", "ページ": 1, "枠": [60 / W, 20 / H, 535 / W, 60 / H]}],
                 "あなたからの一言": "", "記名": {"氏名": "見本 太郎", "講座": "作り話の講座（第1回）"}}
            書く(答案 / "読み取り_下書き.json", 下)
            with contextlib.redirect_stdout(io.StringIO()):
                行の位置を作る(答案)
            v = 読む(答案 / "行の位置.json")["欄"]["1"]
            return v["筆跡のある行数"], v["罫線の数"], {x[1] for x in 確かめる(答案) if x[0] == "止める"}

        def 見る(名, 当):
            nonlocal ok
            ok &= bool(当)
            print(f"  {'○' if 当 else '×'} {名}")

        # 1. 解答欄の枠線（余白の中・並びの外）: 枠の上を 0.01 ずらしても、罫線 4 本・行 3・止めなし
        結 = [回す(傾ける(用紙(), 0), 0, z) for z in (-0.01, -0.005, 0, 0.005)]
        見る(f"枠線の上の解答欄: 枠を上下にずらしても 罫線 4・行 3・止めなし（{[(r[1], r[0]) for r in 結]}）",
             all(r[0] == 3 and r[1] == 4 and not r[2] for r in 結))
        枠の線を除く = False
        try:
            結 = [回す(傾ける(用紙(), 0), 0, z) for z in (-0.01, -0.005, 0, 0.005)]
        finally:
            枠の線を除く = True
        見る(f"（直しを外すと）枠線を罫線に数える（罫線 {[r[1] for r in 結]}）", any(r[1] > 4 for r in 結))

        # 2. 傾き: 1.7 度（答案08）・2.5 度・2.8 度・−2 度は通る。4.5 度は止める（傾き・傾きの上限 3 度）
        for 度 in (1.7, 2.5, 2.8, -2.0):
            数, 線, 止 = 回す(傾ける(用紙(), 度), 度)
            見る(f"傾き {度} 度（枠線あり）: 罫線 {線}・行 {数}（期待 4・3）・止め {sorted(止) or 'なし'}", 数 == 3 and 線 == 4 and not 止)
        数, 線, 止 = 回す(傾ける(用紙(), 4.5), 4.5)
        見る(f"傾き 4.5 度: 止める 傾き（罫線 {線}・行 {数}・止め {sorted(止) or 'なし'}）", "傾き" in 止)
        # D-307: 止めの文の度で受付の写し（傾きを直すページ）を作ると、写しの上では止まらない。古い帯のままなら「行の位置」で止まる
        for 度 in (4.5, -6.0):
            回す(傾ける(用紙(), 度), 度)
            文 = next(x[2] for x in 確かめる(答案) if x[1] == "傾き")
            θ = float(re.search(r'"傾きを直すページ": \{"1": (-?[0-9.]+)\}', 文).group(1))
            旧 = 読む(答案 / "行の位置.json")
            写し = fitz.open(stream=_受付().写しの中身(pdf, [], {"1": θ}), filetype="pdf")
            写し.save(pdf)
            下 = 読む(答案 / "読み取り_下書き.json")
            下["原本"]["SHA256"] = SHA(pdf)
            書く(答案 / "読み取り_下書き.json", 下)
            古い = {x[1] for x in 確かめる(答案) if x[0] == "止める"}
            数, 線, 止 = 回す(写し, 度)
            見る(f"傾き {度} 度 → 止めの文の {θ} 度で写しを作る: 古い帯のままは止める 行の位置（{sorted(古い)}）・行 からやり直すと 罫線 {線}・行 {数}・止め {sorted(止) or 'なし'}（D-307）",
                 "行の位置" in 古い and 数 == 3 and 線 >= 4 and not 止 and abs(θ - 度) < 1)   # 罫線は、枠を傾きの分広げたので用紙の枠線も入る
        # D-311: 同じページのほかの欄が 4.5 度傾くとき、罫線 0 本の欄も「傾き」で止める（直しを外すと言わない）
        global 罫線のない欄も傾きを言う
        def 罫線なし():
            回す(傾ける(用紙(), 4.5), 4.5)
            下 = 読む(答案 / "読み取り_下書き.json")
            下["欄"].append({"欄ID": "2", "設問ID": "2", "ページ": 1, "枠": [66 / W, 560 / H, 529 / W, 640 / H], "向き": "横", "種類": "文", "行": ["作り話の答え"]})
            書く(答案 / "読み取り_下書き.json", 下)
            with contextlib.redirect_stdout(io.StringIO()):
                行の位置を作る(答案)
            return [x for x in 確かめる(答案) if x[0] == "止める" and x[2].startswith("欄 2:")]
        止2 = 罫線なし()
        罫線のない欄も傾きを言う = False
        try:
            外2 = 罫線なし()
        finally:
            罫線のない欄も傾きを言う = True
        見る(f"同じページの欄が 4.5 度傾くと、罫線 0 本の欄も 傾き で止め道を言う（{sorted({x[1] for x in 止2})}）・直しを外すと言わない（{sorted({x[1] for x in 外2})}）（D-311）",
             any(x[1] == "傾き" and "傾きを直すページ" in x[2] for x in 止2) and not any(x[1] == "傾き" for x in 外2) and 外2)
        global 行の位置の原本も照らす
        回す(傾ける(用紙(), 1.7), 1.7)
        旧 = 読む(答案 / "行の位置.json")
        旧["原本のSHA256"] = "0" * 64
        書く(答案 / "行の位置.json", 旧)
        行の位置の原本も照らす = False
        try:
            外す = {x[1] for x in 確かめる(答案) if x[0] == "止める"}
        finally:
            行の位置の原本も照らす = True
        見る(f"（直しを外すと）別の原本で作った行の位置.json でも止めない（{sorted(外す) or 'なし'}）", "行の位置" not in 外す)
        傾いた薄い線も探す = False
        try:
            数, 線, 止 = 回す(傾ける(用紙(), 1.7), 1.7)
        finally:
            傾いた薄い線も探す = True
        見る(f"（直しを外すと）1.7 度で罫線が足りず止まる（罫線 {線}・行 {数}・止め {sorted(止) or 'なし'}）", 線 < 4 and 止)

        # 3. 薄い罫線: 全部灰色（153）・真ん中の 1 本だけ灰色・右半分だけ灰色・灰色の罫線に字が重なる・傾き 2 度で灰色
        灰 = (0.6, 0.6, 0.6)
        for 名, src, 度 in (("全部の罫線が灰色 153", 用紙(色=(灰,) * 4), 0),
                           ("2本目の罫線だけ灰色（ページの一部だけ薄い）", 用紙(色=((0, 0, 0), 灰, (0, 0, 0), (0, 0, 0))), 0),
                           ("罫線の右半分だけ灰色", 用紙(右だけ薄い=灰), 0),
                           ("灰色の罫線に字が重なる", 用紙(色=(灰,) * 4, 重ねる=True), 0),
                           ("傾き 2 度で罫線が灰色", 用紙(色=(灰,) * 4), 2.0)):
            数, 線, 止 = 回す(傾ける(src, 度), 度)
            見る(f"{名}: 罫線 {線}・行 {数}（期待 4・3）・止め {sorted(止) or 'なし'}", 数 == 3 and 線 == 4 and not 止)
        傾いた薄い線も探す = False
        try:
            数, 線, 止 = 回す(用紙(色=((0, 0, 0), 灰, (0, 0, 0), (0, 0, 0))))
        finally:
            傾いた薄い線も探す = True
        見る(f"（直しを外すと）薄い 1 本を落とす（罫線 {線}・行 {数}・止め {sorted(止) or 'なし'}）", 線 < 4)
        # 5. 薄い鉛筆の字（灰色 166・128 より明るい）: しきいを紙の 75% にして行を数える（B1 案4・D-304）
        数, 線, 止 = 回す(用紙(字の色=(0.65, 0.65, 0.65)))
        見る(f"薄い鉛筆の字（灰色 166）: 罫線 {線}・行 {数}（期待 4・3）・止め {sorted(止) or 'なし'}（D-304）", 数 == 3 and 線 == 4 and not 止)
        薄い字も読む = False
        try:
            数, 線, 止 = 回す(用紙(字の色=(0.65, 0.65, 0.65)))
        finally:
            薄い字も読む = True
        見る(f"（直しを外すと）薄い鉛筆の字を数えず行の数で止まる（行 {数}・止め {sorted(止) or 'なし'}）", 数 < 3 and 止)
        数, 線, 止 = 回す(用紙())
        見る(f"ふつうの黒い字は今までどおり（行 {数}・止め {sorted(止) or 'なし'}）", 数 == 3 and not 止)
        # 6. 1つの罫線の間に小さく2行（B1 案3・D-305）: 2行に分けて印。読み取りが3行（つないだ読み）なら「行の数」で止まる
        def 小さく(行たち):
            doc = 用紙(小さく2行=True)
            doc.save(pdf)
            数, 線, 止 = 回す(doc)
            v = 読む(答案 / "行の位置.json")["欄"]["1"]
            return 数, v.get("小さい2行")
        数, 分 = 小さく(None)
        見る(f"1つの罫線の間に小さく2行: 行 {数}（期待 4）・分けた行 {分}（期待 [3]）（D-305）", 数 == 4 and 分 == [3])
        小さい2行も分ける = False
        try:
            数, 分 = 小さく(None)
        finally:
            小さい2行も分ける = True
        見る(f"（直しを外すと）小さい2行を1行に数える（行 {数}）", 数 == 3 and not 分)
        数, 線, 止 = 回す(用紙())
        見る(f"ふつうの3行の答えは分けない（行 {数}・止め {sorted(止) or 'なし'}）", 数 == 3 and not 止 and not 読む(答案 / "行の位置.json")["欄"]["1"].get("小さい2行"))
        # 7. 罫線の数の照らし（B1 案6・D-306）: 同じ課題のほかの答案の同じ欄より罫線が少なければ印
        global 罫線の数を照らす
        ほか = R / "答案" / "答案02"
        ほか.mkdir(parents=True, exist_ok=True)
        書く(ほか / "読み取り_下書き.json", {"課題ID": "英語_作り話_01"})
        書く(ほか / "行の位置.json", {"欄": {"1": {"罫線の数": 5, "筆跡のある行数": 3, "行": []}}})
        印の = lambda: [x for x in 確かめる(答案) if x[0] == "印" and x[1] == "罫線の数"]
        回す(用紙())
        見る(f"罫線 4 本・ほかの答案の同じ欄は 5 本: 印「罫線の数」（{印の()[:1]}・D-306）", len(印の()) == 1)
        罫線の数を照らす = False
        try:
            見る("（直しを外すと）印が出ない", not 印の())
        finally:
            罫線の数を照らす = True
        書く(ほか / "行の位置.json", {"欄": {"1": {"罫線の数": 4, "筆跡のある行数": 3, "行": []}}})
        見る("ほかの答案と同じ 4 本なら印は出ない", not 印の())
        書く(ほか / "読み取り_下書き.json", {"課題ID": "英語_ほかの課題_01"})
        書く(ほか / "行の位置.json", {"欄": {"1": {"罫線の数": 5, "筆跡のある行数": 3, "行": []}}})
        見る("違う課題の答案とは照らさない", not 印の())
        import shutil
        shutil.rmtree(ほか)
        # 4. 紙とほとんど同じ薄さ（灰色 217）の罫線は探せない: 黙って通さず止まる
        数, 線, 止 = 回す(用紙(色=((0.85, 0.85, 0.85),) * 4))
        見る(f"罫線が灰色 217（紙とほぼ同じ）: 黙って通さず止まる（罫線 {線}・行 {数}・止め {sorted(止) or 'なし'}）", bool(止))
    return ok


def 試す_大きなカッコ() -> bool:
    """D-249（2026-12-03_英語5講座 の不具合メモ 3・4）: 2行にまたがる大きなカッコ・英文の最後の行の右に【 】の指示・英文の下に【 】の指示の行。
    印刷の行の数が、枠の上下を ±0.01 ずらしても変わらない（前は文字認識が大きなカッコで2行を1行にし、枠の 0.01 の差で変わった）。
    枠の下の端が英文の行にかかれば止める（カッコの枠）。文字認識がなくても（字の並びだけで）同じ。直しを外すと落ちることも見る。"""
    import contextlib, io
    global カッコの行を字の並びで, カッコで文字認識を使う
    print("大きなカッコと【 】の行（D-249）:")
    ok = True
    H, W = 842, 595
    英文 = ["Many people in the small town believed that the river would never rise again",
            "after the long summer, but the old farmer knew that the rain was coming",
            "soon."]   # 1語だけの短い3行目（右に【 】の指示）
    読み = ["Many people (in the small town) believed [that the river would never rise again",
            "after the long summer], but the old farmer knew <that the rain was coming",
            "soon>."]

    def 原本(p: Path):
        doc = fitz.open()
        pg = doc.new_page(width=W, height=H)
        pg.insert_font(fontname="zen", fontfile=str(_フォント()))
        for j, t in enumerate(英文):
            pg.insert_text((80, 160 + 30 * j), t, fontsize=11, fontname="helv")
        pg.insert_text((80 + fitz.get_text_length(英文[2], fontname="helv", fontsize=11) + 12, 160 + 60), "【（ ）2つ】", fontsize=10, fontname="zen")
        pg.insert_text((80, 160 + 90), "【下線部を和訳しなさい】", fontsize=10, fontname="zen")   # 英文の下の指示の行（枠に入れない）
        # 大きなカッコ: 1行目から2行目へまたがる [ ] と、2行目から3行目へまたがる < >（字の上下に大きくはみ出す）
        def 縦(x, ya, yb, d):
            pg.draw_bezier((x + 4 * d, ya), (x - 3 * d, ya + 8), (x - 3 * d, yb - 8), (x + 4 * d, yb), color=(0, 0, 0), width=1.4)
        x = lambda j, k: 80 + fitz.get_text_length(英文[j][:k], fontname="helv", fontsize=11)
        縦(x(0, 39) - 3, 160 - 16, 160 + 30 + 8, 1)       # [ の始め（1行目）を2行の高さで
        縦(x(1, 20) + 2, 160 - 22, 160 + 30 + 8, -1)      # ] の終わり（2行目）を2行の高さで
        縦(x(1, 54) - 3, 160 + 30 - 16, 160 + 60 + 9, 1)  # < を2行の高さで
        縦(x(2, 4) + 2, 160 + 30 - 18, 160 + 60 + 9, -1)
        pg.draw_bezier((x(0, 13) - 3, 160 - 13), (x(0, 13) - 6, 160 - 6), (x(0, 13) - 6, 160), (x(0, 13) - 3, 160 + 5), width=1.1)
        pg.draw_bezier((x(0, 32) + 3, 160 - 13), (x(0, 32) + 6, 160 - 6), (x(0, 32) + 6, 160), (x(0, 32) + 3, 160 + 5), width=1.1)
        doc.save(p)

    with tempfile.TemporaryDirectory() as t:
        R = Path(t)
        (R / "受領").mkdir()
        pdf = R / "受領" / "答案01.pdf"
        原本(pdf)
        答案 = R / "答案" / "答案01"
        答案.mkdir(parents=True)

        終わり = [{"行": 2, "枠": [(80 + fitz.get_text_length(英文[2], fontname="helv", fontsize=11) + 8) / W, 208 / H,
                                (80 + fitz.get_text_length(英文[2], fontname="helv", fontsize=11) + 80) / W, 224 / H], "文": "【（ ）2つ】"}]

        def 回す(上, 下, 読=読み, 足す=None):
            d = {"答案ID": "答案01", "課題ID": "英語_作り話_01", "道具": "作り話",
                 "原本": {"ファイル": "受領/答案01.pdf", "SHA256": SHA(pdf), "ページ数": 1},
                 "欄": [{"欄ID": "1-(1)-カッコ", "設問ID": "1-(1)", "ページ": 1, "枠": [74 / W, 上 / H, 520 / W, 下 / H],
                        "向き": "横", "種類": "文", "行": list(読), "カッコ": True},
                       {"欄ID": "1-(1)", "設問ID": "1-(1)", "ページ": 1, "枠": [78 / W, 300 / H, 482 / W, 360 / H], "向き": "横", "種類": "空欄", "行": []}],
                 "用紙の欄": [{"種類": "一言欄", "ページ": 1, "枠": [60 / W, 700 / H, 300 / W, 780 / H]},
                            {"種類": "講評欄", "ページ": 1, "枠": [310 / W, 700 / H, 535 / W, 780 / H]},
                            {"種類": "記名欄", "ページ": 1, "枠": [60 / W, 40 / H, 535 / W, 100 / H]}],
                 "あなたからの一言": "", "記名": {"氏名": "見本 太郎", "講座": "作り話の講座（第1回）"}}
            if 足す:
                足す(d)
            書く(答案 / "読み取り_下書き.json", d)
            with contextlib.redirect_stdout(io.StringIO()):
                行の位置を作る(答案)
            v = 読む(答案 / "行の位置.json")["欄"]["1-(1)-カッコ"]
            return v["筆跡のある行数"], {x[1] for x in 確かめる(答案) if x[0] == "止める"}

        def 見る(名, 当):
            nonlocal ok
            ok &= bool(当)
            print(f"  {'○' if 当 else '×'} {名}")

        ずれ = (-8, -4, 0, 4, 8)   # pt（ページの高さの ±0.01）
        def 揺らす():
            return [回す(136 + a, 236 + b) for a in ずれ for b in ずれ]
        結 = 揺らす()
        見る(f"枠の上下を ±0.01 ずらした 25 通り: 行 3・止めなし（行 {''.join(str(r[0]) for r in 結)}）", all(r[0] == 3 and not r[1] for r in 結))
        # 英文の最後の行の右の【 】の指示（黄金の読解法 第3回・手順書 02）: 行の終わりの印刷 に書く。行 3・止めなし。書き違いは止める
        数, 止 = 回す(136, 236, 足す=lambda d: d["欄"][0].update(行の終わりの印刷=終わり))
        見る(f"行の終わりの印刷（3行目の右の【 】）を書いた: 行 3・止めなし（行 {数}・止め {sorted(止) or 'なし'}）", 数 == 3 and not 止)
        for 名, 変 in (("文に英字（英文の語まで囲んだ）", lambda d: d["欄"][0].update(行の終わりの印刷=[dict(終わり[0], 文="soon. 【（ ）2つ】")])),
                       ("行の番号が行の外", lambda d: d["欄"][0].update(行の終わりの印刷=[dict(終わり[0], 行=5)])),
                       ("カッコの欄でない欄に書いた", lambda d: d["欄"][1].update(種類="文", 行=["作り話の和訳です。"], 行の終わりの印刷=終わり))):
            数, 止 = 回す(136, 236, 足す=変)
            見る(f"行の終わりの印刷の書き違い（{名}）: 止める 印刷（止め {sorted(止) or 'なし'}）", "印刷" in 止)
        数, 止 = 回す(136, 255)
        見る(f"枠に英文の下の【 】の指示の行が入る: 行 3 のまま（指示の行は英文の行に数えない）・止めは 切り抜きの外 だけ（枠を直す・行 {数}・止め {sorted(止) or 'なし'}）",
             数 == 3 and 止 <= {"切り抜きの外"})
        数, 止 = 回す(136, 216)
        見る(f"枠の下の端が英文の3行目にかかる: 止める カッコの枠（行 {数}・止め {sorted(止) or 'なし'}）", "カッコの枠" in 止)
        カッコで文字認識を使う = False   # 文字認識（道具/部品/vision_ocr）がない所: 字の並びだけで探す
        try:
            結 = 揺らす()
        finally:
            カッコで文字認識を使う = True
        見る(f"文字認識なし（Mac 以外）でも 25 通りとも行 3（行 {''.join(str(r[0]) for r in 結)}）", all(r[0] == 3 for r in 結))
        # 作り話のカッコでは Mac の文字認識は2行を1行にしない（本物の手書きの大きなカッコで起きた・答案12 の 2-(4) は前の道具で 25 通り中
        # 1 行 9・2 行 13・3 行 3 → 今の道具で 25 通りとも 2 行・案件/開発_確かめ/D-249_罫線/）。作り話で直しを外して落ちるのは、日本語の指示の行を英文の行に数える所
        カッコの行を字の並びで = False
        try:
            数, 止 = 回す(136, 255)
        finally:
            カッコの行を字の並びで = True
        見る(f"（直しを外すと）枠に入った【 】の指示の行を英文の行に数える（行 {数}・止め {sorted(止) or 'なし'}）", 数 != 3)
    return ok


def 試す_読み取りの想定() -> bool:
    """想定の表の 読み取り の列（D-177）。まだ本物で見ていない形を作り話で通す: 回転の印のあるページの目盛り・枠・拡大（不具合メモ 3）・
    行を丸ごと消した消し線と、欄の幅の6割を越える消し線（注記で囲めば通る）・1つの罫線の間に小さく2行・薄い字の行・傾き・
    欄も用紙の欄もないページ。直しのある物は直しを外すと落ちることも見る。"""
    import contextlib, io, math
    global 回転をならす_読み取り, 注記の線を除く, 欄のないページも見る
    print("読み取りの想定（D-177・想定の表）:")
    ok = True
    H, W = 842, 595
    標準 = [60 / W, 140 / H, 535 / W, (150 + 96 + 14) / H]
    三行 = [f"作り話の答えの{j + 1}行目です。長く書いて右まで" for j in range(3)]

    def 欄の原本(page, 行たち, 色=(0, 0, 0)):
        page.insert_font(fontname="zen", fontfile=_フォント())
        for j in range(4):
            page.draw_line((70, 150 + 32 * j), (525, 150 + 32 * j), color=(0, 0, 0), width=1.2)
        for j, t in enumerate(行たち):
            if t:
                page.insert_text((80, 150 + 32 * j + 26), t, fontsize=18, fontname="zen", color=色)

    def 一枚(行たち=三行, 足す=None, ページ数=1):
        doc = fitz.open()
        for _ in range(ページ数):
            doc.new_page(width=W, height=H)
        欄の原本(doc[0], 行たち)
        if 足す:
            足す(doc)
        return doc

    with tempfile.TemporaryDirectory() as t:
        R = Path(t)
        (R / "受領").mkdir()
        pdf = R / "受領" / "答案01.pdf"
        答案 = R / "答案" / "答案01"
        答案.mkdir(parents=True)

        def 回す(doc, 行, 枠=標準, 注記=None):
            doc.save(pdf)
            下 = {"答案ID": "答案01", "課題ID": "英語_作り話_01", "道具": "作り話",
                 "原本": {"ファイル": "受領/答案01.pdf", "SHA256": SHA(pdf), "ページ数": len(doc)},
                 "欄": [{"欄ID": "1", "設問ID": "1", "ページ": 1, "枠": 枠, "向き": "横", "種類": "文", "行": 行}],
                 "用紙の欄": [{"種類": "一言欄", "ページ": 1, "枠": [60 / W, 700 / H, 300 / W, 780 / H]},
                            {"種類": "講評欄", "ページ": 1, "枠": [310 / W, 700 / H, 535 / W, 780 / H]},
                            {"種類": "記名欄", "ページ": 1, "枠": [60 / W, 40 / H, 535 / W, 100 / H]}],
                 "あなたからの一言": "", "記名": {"氏名": "見本 太郎", "講座": "作り話の講座（第1回）"}}
            if 注記:
                下["注記"] = 注記
            書く(答案 / "読み取り_下書き.json", 下)
            with contextlib.redirect_stdout(io.StringIO()):
                行の位置を作る(答案)
            結果 = 確かめる(答案)
            return (読む(答案 / "行の位置.json")["欄"]["1"]["筆跡のある行数"],
                    {x[1] for x in 結果 if x[0] == "止める"}, {x[1] for x in 結果 if x[0] == "印"})

        def 見る(名, 当):
            nonlocal ok
            ok &= bool(当)
            print(f"  {'○' if 当 else '×'} {名}")

        # 1. 回転の印（不具合メモ 3）: 行と切り抜きはもとから正しい。目盛り・枠・拡大が見たとおりの向きになる
        def 回した(rot):
            src = 一枚()
            doc = fitz.open()
            p = doc.new_page(width=H if rot in (90, 270) else W, height=W if rot in (90, 270) else H)
            p.show_pdf_page(p.rect, src, 0, rotate=rot)
            p.set_rotation(rot)
            return doc

        def 絵を見る() -> tuple[bool, bool, bool]:
            with contextlib.redirect_stdout(io.StringIO()):
                行の位置を作る(答案)   # 枠を重ねた画像
                切り抜く(答案)
                拡大の絵 = 拡大(答案, ["1:1"])
                目盛り画像(pdf, 答案)
            枠の絵 = fitz.Pixmap(str(答案 / "作業" / "枠_p1.png"))
            fx, fy = int(標準[0] * 枠の絵.width), int((標準[1] + 標準[3]) / 2 * 枠の絵.height)
            赤 = any((lambda c: c[0] > 180 and c[1] < 90 and c[2] < 90)(枠の絵.pixel(fx + dx, fy)) for dx in range(-3, 4))
            目 = fitz.Pixmap(str(答案 / "作業" / "目盛り_p1.png"))
            青 = lambda x, y: any((lambda c: c[2] > 200 and c[0] < 200)(目.pixel(min(目.width - 1, max(0, x + d)), y)) for d in range(-3, 4))
            青2 = lambda x, y: any((lambda c: c[2] > 200 and c[0] < 200)(目.pixel(x, min(目.height - 1, max(0, y + d)))) for d in range(-3, 4))
            四隅 = 青(目.width // 2, int(0.03 * 目.height)) and 青(目.width // 2, int(0.97 * 目.height)) \
                and 青2(int(0.03 * 目.width), 目.height // 2) and 青2(int(0.97 * 目.width), 目.height // 2)
            r = 行の枠(標準, 読む(答案 / "行の位置.json")["欄"]["1"]["行"][0])
            a, b = _絵の形(拡大の絵, 上=13 / ((r[3] - r[1]) * H + 14)), _絵の形(答案 / "作業" / "行" / "1_1.png")
            同じ = min(_似る(a[0], b[0]), _似る(a[1], b[1])) > 0.6   # 同じ所なら 0.79・0.997、ずれると 0.31 以下（D-177）
            return 赤, 四隅, 同じ

        崩れ = []
        for rot in (90, 180, 270):
            数, 止, _ = 回す(回した(rot), 三行)
            赤, 四隅, 同じ = 絵を見る()
            見る(f"回転の印 {rot}: 行 {数}（期待 3）・止めなし・枠の赤が枠の左の線に {赤}・目盛りが四方の端まで {四隅}・拡大が切り抜きと同じ所 {同じ}",
                 数 == 3 and not 止 and 赤 and 四隅 and 同じ)
            回転をならす_読み取り = False
            try:
                崩れ.append(not all(絵を見る()))
            finally:
                回転をならす_読み取り = True
        見る(f"（直しを外すと）回転の印 90・180・270 のどれかで目盛り・枠・拡大が崩れる（崩れた: {崩れ}）", any(崩れ))
        数, 止, _ = 回す(一枚(), 三行)
        赤, 四隅, 同じ = 絵を見る()
        見る(f"回転の印のないページは今までどおり（行 {数}・枠 {赤}・目盛り {四隅}・拡大 {同じ}）", 数 == 3 and not 止 and 赤 and 四隅 and 同じ)

        # 2. 消し線（手順書 02 の 4・落ちたとき）: 行を丸ごと消した → 注記（書き込み・［消し線で消した行］）で行を囲めば通る
        丸ごと = lambda d: d[0].draw_line((78, 150 + 32 + 18), (525, 150 + 32 + 16), width=2)
        数, 止, _ = 回す(一枚(足す=丸ごと), [三行[0], 三行[2]])
        見る(f"行を丸ごと消した（欄の幅いっぱいの消し線）・注記なし: 止め 行の数（止め {sorted(止) or 'なし'}）", "行の数" in 止)
        注 = [{"注記ID": "注1", "ページ": 1, "枠": [76 / W, (150 + 32 + 4) / H, 529 / W, (150 + 64 - 3) / H], "欄ID": "1",
              "種類": "書き込み", "文": "［消し線で消した行］"}]
        数, 止, _ = 回す(一枚(足す=丸ごと), [三行[0], 三行[2]], 注記=注)
        見る(f"行を丸ごと消した・消した行を注記で囲む: 行 {数}（期待 2）・止めなし（止め {sorted(止) or 'なし'}）", 数 == 2 and not 止)
        行の上下 = lambda: [(round(r["上"][0] * H), round(r["下"][0] * H)) for r in 読む(答案 / "行の位置.json")["欄"]["1"]["行"]]
        注下 = [dict(注[0], 枠=[76 / W, (150 + 32 + 3) / H, 529 / W, (150 + 64 + 3) / H])]   # 本物の字は下の罫線に乗るので、囲むと下の罫線にかかる
        数, 止, _ = 回す(一枚(足す=丸ごと), [三行[0], 三行[2]], 注記=注下)
        見る(f"同じ・注記の枠が下の罫線にかかる: 行 {数}・行の上下 {行の上下()}（期待 [(150, 182), (214, 246)]＝下の罫線を落として2行を合わせない）・止めなし",
             数 == 2 and not 止 and 行の上下() == [(150, 182), (214, 246)])
        一本 = fitz.open()
        p = 一本.new_page(width=W, height=H)
        p.draw_line((90, 400), (240, 400), width=1)
        p.insert_text((98, 396), "walked", fontsize=13, fontname="helv")
        p.draw_line((96, 392), (150, 392), width=1.5)
        p.insert_text((160, 396), "ran", fontsize=13, fontname="helv")
        注1 = [{"注記ID": "注1", "ページ": 1, "枠": [92 / W, 384 / H, 154 / W, 403 / H], "欄ID": "1", "種類": "書き込み", "文": "［消し線で消した語］"}]
        数, 止, _ = 回す(一本, ["ran"], 枠=[86 / W, 372 / H, 244 / W, 406 / H], 注記=注1)
        見る(f"下線1本の欄で、消した語を囲む注記が下線にかかる: 下線を落とさず行 {数}（期待 1）・止めなし（止め {sorted(止) or 'なし'}）", 数 == 1 and not 止)

        # D-312（C1 単元別の 2）: 下線1本の欄で、欄の幅の6割を越える消し線（二重線）で語を消し、上に書き直した。消した語を注記で囲めば通る
        global 下線1本の消し線も除く
        def 下線と消し線():
            d = fitz.open()
            q = d.new_page(width=W, height=H)
            q.draw_line((90, 400), (240, 400), width=1)
            q.insert_text((98, 396), "walkedwalked", fontsize=13, fontname="helv")
            q.draw_line((94, 391), (200, 391), width=1.2)
            q.draw_line((94, 393), (200, 393), width=1.2)
            q.insert_text((120, 380), "ran", fontsize=13, fontname="helv")
            return d
        注2 = [{"注記ID": "注1", "ページ": 1, "枠": [92 / W, 385 / H, 204 / W, 398 / H], "欄ID": "1", "種類": "書き込み", "文": "［消し線で消した語］"}]
        数, 止, _ = 回す(下線と消し線(), ["ran"], 枠=[86 / W, 366 / H, 244 / W, 406 / H], 注記=注2)
        下線1本の消し線も除く = False
        try:
            数外, 止外, _ = 回す(下線と消し線(), ["ran"], 枠=[86 / W, 366 / H, 244 / W, 406 / H], 注記=注2)
        finally:
            下線1本の消し線も除く = True
        見る(f"下線1本の欄の幅の6割を越える二重線を注記で囲む: 行 {数}（期待 1）・止めなし（止め {sorted(止) or 'なし'}）・直しを外すと止まる（{sorted(止外) or 'なし'}）（D-312）",
             数 == 1 and not 止 and 止外)
        数, 止, _ = 回す(下線と消し線(), ["ran"], 枠=[86 / W, 366 / H, 244 / W, 406 / H])
        見る(f"同じ・注記なし: 止める（止め {sorted(止) or 'なし'}・消し線を罫線にしたまま黙って通らない）", 止)

        def 半分消す(d):   # 欄の幅の6割を越える消し線（罫線に見える）の右に、残す語を書く
            p = d[0]
            p.insert_text((80, 150 + 32 + 26), "消した語がたくさん並ぶ長い所です。まだ続く", fontsize=18, fontname="zen")
            p.draw_line((78, 150 + 32 + 18), (430, 150 + 32 + 17), width=2)
            p.insert_text((438, 150 + 32 + 26), "残す。", fontsize=18, fontname="zen")
        注 = [{"注記ID": "注1", "ページ": 1, "枠": [76 / W, (150 + 32 + 4) / H, 433 / W, (150 + 64 - 3) / H], "欄ID": "1",
              "種類": "書き込み", "文": "［消し線で消した語］"}]
        行 = [三行[0], "残す。", 三行[2]]
        数, 止, _ = 回す(一枚([三行[0], "", 三行[2]], 足す=半分消す), 行)
        見る(f"欄の幅の6割を越える消し線の右に残す語・注記なし: 止め 行の数（止め {sorted(止) or 'なし'}）", "行の数" in 止)
        数, 止, _ = 回す(一枚([三行[0], "", 三行[2]], 足す=半分消す), 行, 注記=注)
        見る(f"同じ・消した語を注記で囲む: 行 {数}（期待 3）・行の上下 {行の上下()}・止めなし（止め {sorted(止) or 'なし'}）",
             数 == 3 and not 止 and 行の上下() == [(150, 182), (182, 214), (214, 246)])
        注下 = [dict(注[0], 枠=[76 / W, (150 + 32 + 3) / H, 433 / W, (150 + 64 + 3) / H])]
        数, 止, _ = 回す(一枚([三行[0], "", 三行[2]], 足す=半分消す), 行, 注記=注下)
        見る(f"同じ・注記の枠が下の罫線にかかる: 行 {数}・行の上下 {行の上下()}・止めなし（止め {sorted(止) or 'なし'}）",
             数 == 3 and not 止 and 行の上下() == [(150, 182), (182, 214), (214, 246)])
        注記の線を除く = False
        try:
            数, 止, _ = 回す(一枚([三行[0], "", 三行[2]], 足す=半分消す), 行, 注記=注)
        finally:
            注記の線を除く = True
        見る(f"（直しを外すと）注記で囲んでも消し線が罫線になり止まる（行 {数}・止め {sorted(止) or 'なし'}）", "行の数" in 止)

        # 3. 1つの罫線の間に小さく2行（手順書 02 の 5: 1行として上から続けて読む）
        def 小さく2行(d):
            d[0].insert_text((80, 150 + 32 + 14), "小さく2行に書いた上の行です。", fontsize=10, fontname="zen")
            d[0].insert_text((80, 150 + 32 + 28), "小さく2行に書いた下の行です。", fontsize=10, fontname="zen")
        原 = lambda: 一枚([三行[0], "", 三行[2]], 足す=小さく2行)
        数, 止, _ = 回す(原(), [三行[0], "小さく2行に書いた上の行です。", "小さく2行に書いた下の行です。", 三行[2]])
        見る(f"1つの罫線の間の小さい2行を2行に読む: 止め 行の数（止め {sorted(止) or 'なし'}）", "行の数" in 止)
        数, 止, _ = 回す(原(), [三行[0], "小さく2行に書いた上の行です。小さく2行に書いた下の行です。", 三行[2]])
        見る(f"同じ・1行に続けて読む: 行 {数}（期待 3）・止めなし", 数 == 3 and not 止)

        # 4. 薄い字（灰色の原本・濃さ 128 より薄い）: 黙って通さず 行の数 で止まる（本物の灰色の4答案は 128 で行の数が合う・D-177）
        def 薄い(d):
            d[0].insert_text((80, 150 + 32 + 26), "薄い鉛筆で書いた2行目です。", fontsize=18, fontname="zen", color=(0.6, 0.6, 0.6))
        数, 止, _ = 回す(一枚([三行[0], "", 三行[2]], 足す=薄い), [三行[0], "薄い鉛筆で書いた2行目です。", 三行[2]])
        見る(f"濃い行の間に薄い字（灰色 153）の行: 黙って通らず 止め 行の数（行 {数}・止め {sorted(止) or 'なし'}）", "行の数" in 止)
        薄い罫線 = fitz.open()
        p = 薄い罫線.new_page(width=W, height=H)
        p.insert_font(fontname="zen", fontfile=_フォント())
        for j in range(4):
            p.draw_line((70, 150 + 32 * j), (525, 150 + 32 * j), color=(0.6, 0.6, 0.6), width=1.2)
        for j, t2 in enumerate(三行):
            p.insert_text((80, 150 + 32 * j + 26), t2, fontsize=18, fontname="zen")
        数, 止, _ = 回す(薄い罫線, 三行)
        # D-249 から: 薄い灰色の罫線も紙との濃さの差で探す（前は止まった・2026-12-03_英語5講座 の答案10）。細かい形は 試す_傾きと薄い罫線
        見る(f"印刷の罫線が薄い（灰色 153）: 通る（行 {数}・止め {sorted(止) or 'なし'}）", 数 == 3 and not 止)

        # 5. 傾き（本物の最大は 1.76 度・2026-12-03_英語5講座/答案08）: 1.5 度・2.5 度は通る（D-249 から。前は 2.5 度で止まった）。
        #    4.5 度は止める（傾き・傾きの上限 3 度）。細かい形は 試す_傾きと薄い罫線
        for 度, 通る in ((1.5, True), (2.5, True), (4.5, False)):
            src = 一枚()
            src[0].draw_rect(fitz.Rect(60, 140, 535, 260), width=0.8)
            doc = fitz.open()
            p = doc.new_page(width=W, height=H)
            p.show_pdf_page(p.rect, src, 0, rotate=度)
            dy = math.sin(math.radians(度)) * 240 / H
            数, 止, _ = 回す(doc, 三行, 枠=[60 / W, 140 / H - dy, 535 / W, 260 / H + dy])
            if 通る:
                見る(f"傾き {度} 度（枠の線あり）: 行 {数}（期待 3）・止めなし", 数 == 3 and not 止)
            else:
                見る(f"傾き {度} 度: 黙って通らず止まる 傾き（行 {数}・止め {sorted(止) or 'なし'}）", "傾き" in 止)

        # 6. 欄も用紙の欄もないページ（白紙は印なし・字があれば印 欄のないページ）
        _, 止, 印たち = 回す(一枚(ページ数=2), 三行)
        見る(f"2ページ目が白紙: 止めなし・印 欄のないページ なし（印 {sorted(印たち) or 'なし'}）", not 止 and "欄のないページ" not in 印たち)
        続き = lambda d: (d[1].insert_font(fontname="zen", fontfile=_フォント()),
                        d[1].insert_text((80, 300), "答えの続きを2ページ目に書いた字です。", fontsize=18, fontname="zen"))
        _, 止, 印たち = 回す(一枚(足す=続き, ページ数=2), 三行)
        見る(f"2ページ目に欄のない続きの字: 印 欄のないページ（印 {sorted(印たち) or 'なし'}）", "欄のないページ" in 印たち)
        欄のないページも見る = False
        try:
            _, 止, 印たち = 回す(一枚(足す=続き, ページ数=2), 三行)
        finally:
            欄のないページも見る = True
        見る(f"（直しを外すと）欄のない続きの字を黙って通す（印 {sorted(印たち) or 'なし'}）", "欄のないページ" not in 印たち and not 止)
    return ok


def 試す_配点の段落() -> bool:
    """D-171（精読Ⅱ の不具合メモ 4）: 番号が先の「６ \n配点：24 点」も下書きで種類「配点」になり、確かめるが「解説」のままを止める。"""
    import contextlib, io
    ok = True
    def 見る(名, 当):
        nonlocal ok
        ok &= 当
        print(f"  {'○' if 当 else '×'} {名}")
    with tempfile.TemporaryDirectory() as t:
        R = Path(t)
        (R / "受領").mkdir()
        pdf = R / "受領" / "解答解説_英語_作り話_04.pdf"
        doc = fitz.open()
        pg = doc.new_page(width=595, height=842)
        pg.insert_font(fontname="zen", fontfile=_フォント())
        for y, 文 in ((100, "配点：８点"), (114, "１"), (300, "６"), (314, "配点：24 点"),
                      (500, "問６は文の構造を取り違えた訳が多かった。配点：24 点のうち、主語と動詞の取り違えは大きく引く。ほかの所は小さく引く。")):
            pg.insert_text((60, y), 文, fontsize=10, fontname="zen")
        doc.save(pdf)
        課題 = R / "課題" / "英語_作り話_04"
        課題.mkdir(parents=True)
        with contextlib.redirect_stdout(io.StringIO()):
            資料の下書き(課題, pdf)
        d = 読む(課題 / "資料読み取り_下書き.json")
        段 = [s for p_ in d["ページ"] for s in p_["段落"]]
        種 = {s["文"].split()[0][:4]: s["種類"] for s in 段}
        見る(f"下書き: 配点の字が先も番号が先も種類「配点」・長い解説は「その他」のまま: {種}",
             [s["種類"] for s in 段 if 配点の段落か(s["文"]) == "短い"] == ["配点", "配点"]
             and all(s["種類"] == "その他" for s in 段 if 配点の段落か(s["文"]) == "長い") and len(段) == 3)
        見る("配点の段落か: 番号が先・配点の字が先は短い・含まなければ None",
             配点の段落か("６ \n配点：24 点 ") == "短い" and 配点の段落か("配点：８点 \n１ ") == "短い" and 配点の段落か("6／6") is None)
        見る("配点の段落か: ①②の点を並べる「配点：①　３点　　②　４点」も短い（D-180）・「配点：10 点」も短いまま",
             配点の段落か("配点：①　３点　　②　４点") == "短い" and 配点の段落か("配点：10 点") == "短い" and 配点の段落か("①　３点") is None)
        出 = 確かめる(課題)
        見る(f"下書きのままなら止めない: {[x for x in 出 if x[1] == '種類']}", not [x for x in 出 if x[0] == "止める" and x[1] == "種類"])
        for s in 段:
            if 配点の段落か(s["文"]) == "短い" and s["文"].strip().startswith("６"):
                s["種類"] = "解説"
        書く(課題 / "資料読み取り_下書き.json", d)
        出 = 確かめる(課題)
        見る("番号が先の配点の段落を「解説」にすると止める", any(x[0] == "止める" and x[1] == "種類" and "配点：N 点" in x[2] for x in 出))
        for s in 段:
            s["種類"] = "配点" if 配点の段落か(s["文"]) == "短い" else "解説"
        書く(課題 / "資料読み取り_下書き.json", d)
        出 = 確かめる(課題)
        見る("配点を含む長い解説の段落は止めずに印", not any(x[0] == "止める" and x[1] == "種類" for x in 出)
             and any(x[0] == "印" and x[1] == "種類" and "含む段落" in x[2] for x in 出))
    return ok


def 試す_言い換えの印() -> bool:
    """D-260（不具合メモ 8）: 解答例・解説の中の言い換えの下線の印 ［言い換え］…［/言い換え］ の開け閉めを 確かめる が止め、問題の段落の印は印。"""
    global 言い換えの印を見る
    import contextlib, io
    ok = True
    def 見る(名, 当):
        nonlocal ok
        ok &= 当
        print(f"  {'○' if 当 else '×'} {名}")
    見る("開け閉めの誤り: 正しい・閉じない・閉じる前に開く・開く前に閉じる",
         言い換えの印の誤り("a ［言い換え］b［/言い換え］ c ［言い換え］d［/言い換え］") == "" and "閉じていない" in 言い換えの印の誤り("［言い換え］b")
         and "また開いている" in 言い換えの印の誤り("［言い換え］a［言い換え］b［/言い換え］") and "前に" in 言い換えの印の誤り("a［/言い換え］"))
    with tempfile.TemporaryDirectory() as t:
        R = Path(t)
        (R / "受領").mkdir()
        pdf = R / "受領" / "解答解説_英語_作り話_04.pdf"
        doc = fitz.open()
        pg = doc.new_page(width=595, height=842)
        for y, 文 in ((100, "Translate the underlined part."), (300, "Model answer: everyone, of all people."), (500, "Scoring: -2 points.")):
            pg.insert_text((60, y), 文, fontsize=10)
        doc.save(pdf)
        課題 = R / "課題" / "英語_作り話_04"
        課題.mkdir(parents=True)
        with contextlib.redirect_stdout(io.StringIO()):
            資料の下書き(課題, pdf)
        d = 読む(課題 / "資料読み取り_下書き.json")
        段 = [s for p_ in d["ページ"] for s in p_["段落"]]
        段[0]["種類"], 段[1]["種類"], 段[2]["種類"] = "問題", "模範解答", "採点基準"
        段[1]["文"] = "Model answer: ［言い換え］everyone［/言い換え］, of all people."
        書く(課題 / "資料読み取り_下書き.json", d)
        見る("模範解答の閉じた印は止めない", not [x for x in 確かめる(課題) if x[1] == "言い換え"])
        段[1]["文"] = "Model answer: ［言い換え］everyone, of all people."
        書く(課題 / "資料読み取り_下書き.json", d)
        見る("閉じない印は止める", any(x[0] == "止める" and x[1] == "言い換え" for x in 確かめる(課題)))
        言い換えの印を見る = False
        try:
            見る("（直しを外すと）閉じない印が止まらない", not any(x[1] == "言い換え" for x in 確かめる(課題)))
        finally:
            言い換えの印を見る = True
        段[1]["文"] = "Model answer: everyone, of all people."
        段[0]["文"] = "Translate the ［言い換え］underlined［/言い換え］ part."
        書く(課題 / "資料読み取り_下書き.json", d)
        見る("問題の段落の印は印（止めない）", any(x[0] == "印" and x[1] == "言い換え" for x in 確かめる(課題)) and not any(x[0] == "止める" and x[1] == "言い換え" for x in 確かめる(課題)))
    return ok


def 試す_カッコ() -> bool:
    ok = True
    print("カッコの欄（長文読解・今週の不具合メモ 10・A-11）:")
    with tempfile.TemporaryDirectory() as t:
        R = Path(t)
        (R / "受領").mkdir()
        pdf = R / "受領" / "答案01.pdf"
        カッコの原本(pdf)
        答案 = R / "答案" / "答案01"
        答案.mkdir(parents=True)
        H = 842
        欄1 = {"欄ID": "1-(1)-カッコ", "設問ID": "1-(1)", "ページ": 1, "枠": [74 / 595, 140 / H, 500 / 595, 232 / H],
              "向き": "横", "種類": "文", "行": list(カッコの読み), "カッコ": True}
        欄2 = {"欄ID": "1-(1)", "設問ID": "1-(1)", "ページ": 1, "枠": [78 / 595, 250 / H, 482 / 595, 332 / H], "向き": "横", "種類": "文",
              "行": ["作り話の和訳の一行目です。", "二行目も書きます。"]}
        下 = {"答案ID": "答案01", "課題ID": "英語_作り話_01", "道具": "作り話",
             "原本": {"ファイル": "受領/答案01.pdf", "SHA256": SHA(pdf), "ページ数": 1}, "欄": [欄1, 欄2],
             "用紙の欄": [{"種類": "一言欄", "ページ": 1, "枠": [60 / 595, 700 / H, 300 / 595, 780 / H]},
                        {"種類": "講評欄", "ページ": 1, "枠": [310 / 595, 700 / H, 535 / 595, 780 / H]},
                        {"種類": "記名欄", "ページ": 1, "枠": [60 / 595, 40 / H, 535 / 595, 100 / H]}],
             "あなたからの一言": "", "記名": {"氏名": "見本 太郎", "講座": "作り話の講座（第1回）"}}
        import contextlib, io

        def 回す(d, 行も=True):
            書く(答案 / "読み取り_下書き.json", d)
            with contextlib.redirect_stdout(io.StringIO()):
                if 行も:
                    行の位置を作る(答案)
            出 = 確かめる(答案)
            return {x[1] for x in 出 if x[0] == "止める"}, {x[1] for x in 出 if x[0] == "印"}

        決, 印 = 回す(下)
        v = 読む(答案 / "行の位置.json")["欄"]["1-(1)-カッコ"]
        当 = v["筆跡のある行数"] == 3 and not 決 and "カッコ" not in 印
        ok &= 当
        print(f"  {'○' if 当 else '×'} 印刷の英文3行（数語だけの短い行も）とカッコが通る: 行 {v['筆跡のある行数']}（期待 3・{v.get('行の求め方')}）・止め {sorted(決) or 'なし'}・印 {sorted(印) or 'なし'}")
        # 行の帯がカッコの上下を含む（書き込み位置の 行の絵 が上下を削ってもカッコの縦の線が残る）: 各行の帯は字の行の上 12pt・下 5pt を含む
        帯 = [(r["上"][0] * H, r["下"][0] * H) for r in v["行"]]
        当 = all(a <= 160 + 30 * j - 13 and b >= 160 + 30 * j + 6 for j, (a, b) in enumerate(帯))
        ok &= 当
        print(f"  {'○' if 当 else '×'} 行の帯がカッコの上下を含む: {[(round(a), round(b)) for a, b in 帯]}")
        for 名, 変, 狙い, 重さ in (
                ("全角のカッコで書いた", lambda d: d["欄"][0]["行"].__setitem__(0, "（Under the tall trees） (near the old bridge) the children found [a small wooden box]"), "カッコ", 0),
                ("斜線（区切りの印）を行に書いた", lambda d: d["欄"][0]["行"].__setitem__(1, "<that nobody / had opened"), "カッコ", 0),
                ("欄ID が <設問ID>-カッコ でない", lambda d: d["欄"][0].update(欄ID="1-(1)k"), "カッコ", 0),
                ("カッコの欄を空欄にした", lambda d: d["欄"][0].update(種類="空欄", 行=[]), "カッコ", 0),
                ("印刷の語を写し違えた（印）", lambda d: d["欄"][0]["行"].__setitem__(0, "(Under the tall trees) (near the new bridge) the children found [a small wooden box]"), "カッコ", 1),
                ("印刷の語を写し忘れた（印）", lambda d: d["欄"][0]["行"].__setitem__(0, "(Under the tall trees) (near the old bridge) the children found [a wooden box]"), "カッコ", 1)):
            d = json.loads(json.dumps(下))
            変(d)
            決, 印 = 回す(d)
            当 = 狙い in (印 if 重さ else 決)
            ok &= 当
            print(f"  {'○' if 当 else '×'} {名}: 狙い {狙い}（{'印' if 重さ else '止める'}）・止め {sorted(決) or 'なし'}・印 {sorted(印) or 'なし'}")
        回す(下)
        d = json.loads(json.dumps(下))
        d["欄"][0].pop("カッコ")
        決, _ = 回す(d, 行も=False)
        当 = "行の位置" in 決
        ok &= 当
        print(f"  {'○' if 当 else '×'} 行 の後にカッコの印を外した: 狙い 行の位置・出た {sorted(決) or '止まらない'}")
    # D-323（2026-12-10 の案件の不具合メモ 4）: 文字認識が印刷の I を 1・|・- に読んでも印にしない。語の写し違い・抜けは今までどおり拾う（英文は作り話）
    global I_を同じに
    読 = "So I think (that I will go) and I said it"
    認 = "So 1 think （that | will go） and - said it"
    静か = 語の食い違い(読, 認) == []
    拾う = 語の食い違い(読.replace("think", "walk"), 認) == ["walk"] and 語の食い違い(読.replace(" will", ""), 認) == ["（抜け: will）"]
    中 = 語の食い違い("the lion ran", "the 1ion ran") == []   # 長い語の中の字は変えない（今までどおり字の半分で同じ語）
    I_を同じに = False
    try:
        外 = bool(語の食い違い(読, 認))
    finally:
        I_を同じに = True
    当 = 静か and 拾う and 中 and 外
    ok &= 当
    print(f"  {'○' if 当 else '×'} 文字認識の I と 1・|・- の読み違いは印にしない・写し違いと抜けは拾う・直しを外すと印が出る（D-323）")
    return ok


def 設問の一覧(答案: Path) -> list[str]:
    """読み取り.json（なければ下書き）の欄の形だけ。答案の訳は出さない（基準は答案を見ずに作る・2026-11-16 項目6）。"""
    f = 答案 / "読み取り.json"
    if not f.exists():
        f = 答案 / "読み取り_下書き.json"
    読 = json.loads(f.read_text(encoding="utf-8"))
    出 = [f"{読['答案ID']}（{f.name}）の欄:"]
    for e in 読["欄"]:
        出.append(f"  欄ID {e['欄ID']}　設問ID {e['設問ID']}　ページ {e['ページ']}　種類 {e.get('種類', '')}　行 {len(e.get('行', []))}")
    return 出


# ---------- 行の形（インデントと改行・スタンダード自由英作文part2・D-190） ----------
# 読み取りの字は行頭の空きも行の終わりの空きも残さない（守ること 1・頭に空白を書くと下線の見積もりがずれる）。採点基準の
# 「インデントが不適切：各－２点」「改行が不適切：各－２点」を見るために、道具が行ごとの筆跡の左右を測る（語数を道具が数えるのと同じ・D-162）。
頭の下がる幅 = 0.03     # 同じ設問のほかの行の左の中央値よりこれ以上右から書き始めた行は「下がる」（字2つほど・ページの幅の割合）
頭のそろう幅 = 0.012    # これ以下なら「そろう」。間は「決めきれない」（採点で引かない・印）
終わりの空く幅 = 0.10   # 罫線の右の端よりこれ以上左で終わった行は「途中」（改行）
終わりの埋まる幅 = 0.05  # これ以下なら「埋まる」。間は「決めきれない」
罫線の右から測る = True   # D-190。--試す では False にして、直しを外すと落ちることを見る
塊の間 = 15             # 筆跡の列の塊を結ぶ間（画素）。離れた点（ごみ）は 塊の下限 で除く
塊の下限 = 40           # 塊の黒い画素の数の下限


def _行の左右(img: 灰色, 枠, r: dict, 除く=(), 閾=128) -> tuple:
    """罫線の間（上下の罫線そのものの数行は除く）の筆跡の左と右（ページ割合）。小さな点だけの塊（罫線の外の点・払いの切れ端）は数えない。"""
    x0, x1 = int(枠[0] * img.w), int(枠[2] * img.w)
    R = [(b[0] * img.w, b[1] * img.h, b[2] * img.w, b[3] * img.h) for b in 除く]
    列 = []
    for x in range(x0, x1):
        xf = x / img.w
        y0, y1 = int(線のy(r["上"], xf) * img.h) + 8, int(線のy(r["下"], xf) * img.h) - 6
        列.append(sum(1 for y in range(max(0, y0), min(img.h, y1)) if img(x, y) < 閾
                     and not any(q[0] <= x <= q[2] and q[1] <= y <= q[3] for q in R)))
    塊, 今 = [], None
    for j, c in enumerate(列):
        if c:
            if 今 and j - 今[1] <= 塊の間:
                今[1], 今[2] = j, 今[2] + c
            else:
                if 今:
                    塊.append(今)
                今 = [j, j, c]
    if 今:
        塊.append(今)
    大 = [q for q in 塊 if q[2] >= 塊の下限]
    if not 大:
        return None, None
    return round((x0 + 大[0][0]) / img.w, 4), round((x0 + 大[-1][1]) / img.w, 4)


def _罫線の右(img: 灰色, 枠, 線) -> float | None:
    """罫線（y = a + b*x）の右の端（ページ割合）。枠の左から紙の右の手前まで、線の高さ（上下 3 画素）の黒が 30 画素以上続く最後の所。"""
    x0, x1 = int(枠[0] * img.w), int(0.97 * img.w)
    最後, 続き, 右 = None, 0, None
    for x in range(x0, x1):
        y = int(線のy(線, x / img.w) * img.h)
        黒 = any(0 <= y + d < img.h and img(x, y + d) < 128 for d in range(-3, 4))
        続き = 続き + 1 if 黒 else 0
        if 続き >= 30:
            右 = x
    return round(右 / img.w, 4) if 右 else None


行の形で小問番号を除く = True   # D-348
薄い字も行の形で見る = True   # D-353: 薄い鉛筆の字（灰色 128〜200）が濃い字の測りの外へ 薄い字の幅 より出る行は、頭／終わりを「決めきれない」にする（⑤ 回し直しで誤った値をはっきり出した）
薄い字の閾 = 200
薄い字の幅 = 0.015


def 行の形を測る(答案: Path) -> dict:
    下 = 読む(答案 / ("読み取り.json" if (答案 / "読み取り.json").exists() else "読み取り_下書き.json"))
    位 = 読む(答案 / "行の位置.json")
    pdf = 原本(答案, 下)
    if 位.get("原本のSHA256") != SHA(pdf):
        raise SystemExit("行の位置.json が原本と合わない（行 からやり直す）")
    doc = fitz.open(pdf)
    imgs, 測 = {}, {}
    import statistics
    for e in 下["欄"]:
        if e["種類"] != "文" or e.get("カッコ") or e.get("マス目") or e["欄ID"] not in 位["欄"]:
            continue
        img = imgs.setdefault(e["ページ"], 灰色(doc[e["ページ"] - 1]))
        行たち = 位["欄"][e["欄ID"]]["行"][:len(e.get("行", []))]
        間たち = [r["下"][0] - r["上"][0] for r in 行たち]
        pitch = statistics.median(間たち) if 間たち else 0
        for i, r in enumerate(行たち):
            除 = 欄の除く(下, e) + ([u["枠"] for u in 下.get("用紙の欄", []) if u.get("種類") == "小問番号" and u.get("ページ") == e["ページ"]] if 行の形で小問番号を除く else [])   # D-348: 枠の中の小問番号の印刷「(A)」を行の頭に数えない
            a, b = _行の左右(img, e["枠"], r, 除)
            薄 = _行の左右(img, e["枠"], r, 除, 閾=薄い字の閾) if 薄い字も行の形で見る else (None, None)
            空き行 = round((r["上"][0] - 行たち[i - 1]["下"][0]) / pitch) if i and pitch else 0   # 間の空いた罫線（段落の間を1行あけた・D-190）
            測.setdefault(e["設問ID"], []).append({"欄ID": e["欄ID"], "行": i, "左": a, "右": b, "罫線の右": _罫線の右(img, e["枠"], r["下"]), "前の空き行": 空き行,
                                                 "薄い頭": 薄[0] is not None and a is not None and a - 薄[0] > 薄い字の幅,
                                                 "薄い終わり": 薄[1] is not None and b is not None and 薄[1] - b > 薄い字の幅,
                                                 "薄い字だけ": a is None and 薄[0] is not None})   # D-357: 行の全部が薄い鉛筆（濃い字の測りでは「字がない」）
    出 = {}
    for q, xs in 測.items():   # 中央値は設問ごと（2ページにまたがる欄も合わせる・1〜2行だけの欄も測れる・D-190）
        左たち = [x["左"] for x in xs if x["左"] is not None]
        罫たち = [x["罫線の右"] for x in xs if x["罫線の右"] is not None]
        罫 = statistics.median(罫たち) if 罫たち else None
        if not 罫線の右から測る:   # 前の測り方（行の右の中央値・最後の行を除く）。--試す で直しを外すと落ちることを見る
            右たち = [x["右"] for x in xs[:-1] if x["右"] is not None]
            罫 = statistics.median(右たち) if 右たち else None
        for n, x in enumerate(xs):
            v = {"行": x["行"], "前の空き行": x["前の空き行"]}
            if x["左"] is None and x.get("薄い字だけ"):   # D-357
                v.update(頭="決めきれない", 終わり="決めきれない", 薄い字="行の全部が薄い鉛筆の字で、濃い字の測りでは字がない（決めきれないにした・D-357）")
            elif x["左"] is None:
                v.update(頭="字がない", 終わり="字がない")
            else:
                ほか = [y["左"] for k, y in enumerate(xs) if k != n and y["左"] is not None]
                下が = round(x["左"] - statistics.median(ほか), 4) if ほか else 0.0   # 自分を除いた中央値（行が少ない設問で自分に引かれない）
                空き = round(罫 - x["右"], 4) if 罫 else None   # 罫線の右の端から（1文ごとに改行した答案は行の右の中央値も短くなるので使わない）
                頭 = "そろう" if not ほか else "下がる" if 下が >= 頭の下がる幅 else "そろう" if 下が <= 頭のそろう幅 else "決めきれない"
                最後 = n == len(xs) - 1 or xs[n + 1]["左"] is None
                終 = "最後の行" if 最後 else "決めきれない" if 空き is None else "途中" if 空き >= 終わりの空く幅 else "埋まる" if 空き <= 終わりの埋まる幅 else "決めきれない"
                if x.get("薄い頭"):   # D-353
                    頭 = "決めきれない"
                if x.get("薄い終わり") and 終 != "最後の行":
                    終 = "決めきれない"
                v.update(左=x["左"], 右=x["右"], 罫線の右=罫, 頭の下がり=下が, 終わりの空き=空き, 頭=頭, 終わり=終)
                if x.get("薄い頭") or x.get("薄い終わり"):
                    v["薄い字"] = "濃い字の測りの外に薄い鉛筆の字がある（決めきれないにした・D-353）"
            出.setdefault(x["欄ID"], []).append(v)
    out = {"説明": "道具が行ごとの筆跡の左右を測った行の形（インデントと改行・D-190）。頭の下がりはその行を除いた同じ設問の行の左の中央値から（2ページにまたがる欄も合わせる）、"
                  "終わりの空きは同じ設問の罫線の右の端の中央値から。前の空き行は、その行の前に字のない罫線の間がいくつあるか（段落の間を1行あけた）。"
                  f"頭: 下がる（{頭の下がる幅} 以上）・そろう（{頭のそろう幅} 以下）・決めきれない（間）。終わり: 途中（{終わりの空く幅} 以上）・埋まる（{終わりの埋まる幅} 以下）・決めきれない・最後の行（設問の最後の行）。"
                  "決めきれない行は採点で引かない（手順書 04 の 3b4）",
           "原本のSHA256": SHA(pdf), "読み取り": SHA(答案 / "読み取り.json") if (答案 / "読み取り.json").exists() else None, "欄": 出}
    書く(答案 / "行の形.json", out)
    return out


def 試す_行の形() -> bool:
    """作り話の答案（活字・筆跡の代わり）で行の形を測る（D-190）。①1行目を字3つ分下げ・3行目を字1つ分少し下げて途中で終える ②段落の間に字のない罫線を1本
    ③全部の行を途中で終える（1文ごとの改行）④同じ設問の2つ目の欄が次のページに1行だけ。"""
    import contextlib, io
    print("行の形（インデントと改行・D-190）:")
    H = 842
    def 回す(ページたち, 番号=False):
        """ページたち: [[(x, 文 or None), …], …]（None は字のない罫線の間）。1ページに1つの欄・設問は全部 1。
        番号: 1ページ目の1行目の左に小問番号の印刷「(A)」と、その 用紙の欄（小問番号）を置く（D-350）"""
        with tempfile.TemporaryDirectory() as t:
            R = Path(t)
            (R / "受領").mkdir()
            pdf = R / "受領" / "答案01.pdf"
            doc = fitz.open()
            欄たち = []
            for n, 行たち in enumerate(ページたち):
                page = doc.new_page(width=595, height=842)
                page.insert_font(fontname="zen", fontfile=_フォント())
                y = 200
                for j in range(len(行たち) + 1):
                    page.draw_line((80, y + 32 * j), (520, y + 32 * j), color=(0, 0, 0), width=1.0)
                for j, (x, w, *薄) in enumerate(行たち):
                    if w:
                        page.insert_text((x, y + 32 * (j + 1) - 6), w, fontsize=20, fontname="zen")
                    for x2, w2 in 薄:   # D-353: 同じ行の右に薄い鉛筆の字（灰色）
                        page.insert_text((x2, y + 32 * (j + 1) - 6), w2, fontsize=20, fontname="zen", color=(0.6, 0.6, 0.6))
                if 番号 and n == 0:
                    page.insert_text((84, y + 26), "(A)", fontsize=14, fontname="zen")
                欄たち.append({"欄ID": f"1-{n + 1}" if len(ページたち) > 1 else "1", "設問ID": "1", "ページ": n + 1,
                             "枠": [78 / 595, (y - 34) / H, 522 / 595, (y + 32 * len(行たち) + 4) / H], "向き": "横", "種類": "文", "行": [t[1] or t[2][1] for t in 行たち if t[1] or len(t) > 2]})
            doc.save(pdf)
            答案 = R / "答案" / "答案01"
            答案.mkdir(parents=True)
            書く(答案 / "読み取り_下書き.json", {"答案ID": "答案01", "課題ID": "英語_作り話_01", "道具": "作り話",
                 "原本": {"ファイル": "受領/答案01.pdf", "SHA256": SHA(pdf), "ページ数": len(ページたち)}, "欄": 欄たち,
                 "用紙の欄": [{"種類": "小問番号", "ページ": 1, "設問ID": "1", "枠": [82 / 595, 208 / H, 108 / 595, 230 / H]}] if 番号 else [],
                 "あなたからの一言": "", "記名": {"氏名": "見本 太郎", "講座": "作り話の講座（第1回）"}})
            with contextlib.redirect_stdout(io.StringIO()):
                行の位置を作る(答案)
            止 = {x[1] for x in 確かめる(答案) if x[0] == "止める"}
            v = 行の形を測る(答案)["欄"]
            return [x for k in sorted(v) for x in v[k]], 止
    長 = "and we keep writing until the end of this line ok"   # 罫線の右の端の近くまで
    v1, 止1 = 回す([[(130, "Ideas of the long story go here and continue"), (100, 長), (110, "end of it."), (100, "Then a new line starts here ok")]])
    a = [x["頭"] for x in v1] == ["下がる", "そろう", "決めきれない", "そろう"] and [x["終わり"] for x in v1] == ["埋まる", "埋まる", "途中", "最後の行"]
    v2, 止2 = 回す([[(100, 長), (100, "end of it."), (100, None), (100, "Then a new line starts here ok")]])
    b = not 止2 and [x["前の空き行"] for x in v2] == [0, 0, 1] and v2[1]["終わり"] == "途中"
    v3, 止3 = 回す([[(100, "I like dogs."), (100, "They are kind."), (100, "I walk mine."), (100, "It is fun.")]])
    c = [x["終わり"] for x in v3] == ["途中", "途中", "途中", "最後の行"]
    global 罫線の右から測る
    罫線の右から測る = False
    c外 = [x["終わり"] for x in 回す([[(100, "I like dogs."), (100, "They are kind."), (100, "I walk mine."), (100, "It is fun.")]])[0]] != ["途中", "途中", "途中", "最後の行"]
    罫線の右から測る = True
    v4, 止4 = 回す([[(100, 長), (100, 長), (100, 長)], [(100, "and the end.")]])
    d = not 止4 and len(v4) == 4 and v4[3]["頭"] == "そろう" and v4[2]["終わり"] == "埋まる" and v4[3]["終わり"] == "最後の行"
    for 名, ok, v in (("1行目を下げ・3行目を少し下げて途中で終える", a, v1), ("段落の間の字のない罫線は 前の空き行 1（行の数で止まらない）", b, v2),
                      ("全部の行を途中で終える（罫線の右の端から測る）", c, v3), ("2ページ目の1行だけの欄も同じ設問で測る", d, v4)):
        print(f"  {'○' if ok else '×'} {名}: 頭 {[x['頭'] for x in v]}・終わり {[x['終わり'] for x in v]}・空き行 {[x['前の空き行'] for x in v]}")
    print(f"  {'○' if c外 else '×'} （直しを外すと）全部の行を途中で終えた答案の改行が見えない")
    global 行の形で小問番号を除く   # D-350: 1行目の左の小問番号の印刷「(A)」を行の頭に数えない
    頭 = []
    for 旗 in (True, False):
        行の形で小問番号を除く = 旗
        try:
            頭.append(回す([[(130, "Ideas of the long story go here"), (100, 長), (100, "end of it.")]], 番号=True)[0][0]["頭"])
        finally:
            行の形で小問番号を除く = True
    e = 頭[0] == "下がる" and 頭[1] != "下がる"
    print(f"  {'○' if e else '×'} 1行目の左に小問番号の印刷: 下げた1行目を「下がる」と測る・直しを外すと「{頭[1]}」（D-350）")
    global 薄い字も行の形で見る   # D-353: 2行目の右に薄い鉛筆の字が続く → 終わりは「決めきれない」（直しを外すと「途中」と誤る）
    終 = []
    for 旗 in (True, False):
        薄い字も行の形で見る = 旗
        try:
            終.append(回す([[(100, 長), (100, "end of it.", (250, "and it goes on here ok")), (100, "Then a new line starts here ok")]])[0][1]["終わり"])
        finally:
            薄い字も行の形で見る = True
    # 欄の全部が薄い鉛筆（回し直し2 ⑤ の 2-B）: 濃い字の測りが 2 行目で何も見ない形を、測りの関数を差し替えて作る
    global _行の左右
    元の左右 = _行の左右
    呼び = {"n": 0}
    def 薄い2行目(img, 枠, r, 除く=(), 閾=128):
        v = 元の左右(img, 枠, r, 除く, 閾=閾)
        if 閾 == 128:
            呼び["n"] += 1
            if 呼び["n"] == 2:
                return None, None
        return v
    _行の左右 = 薄い2行目
    try:
        全部薄 = 回す([[(100, 長), (100, "end of it."), (100, "Then a new line starts here ok")]])[0]
    finally:
        _行の左右 = 元の左右
    f2 = len(全部薄) == 3 and 全部薄[1]["頭"] == "決めきれない" and 全部薄[1]["終わり"] == "決めきれない" and 全部薄[0]["頭"] != "決めきれない"
    print(f"  {'○' if f2 else '×'} 行の全部が薄い鉛筆: 頭・終わり {[(x['頭'], x['終わり']) for x in 全部薄]}（「字がない」にしない・D-357）")
    f = 終 == ["決めきれない", "途中"] and f2
    print(f"  {'○' if f else '×'} 2行目の右に薄い鉛筆の字: 終わり {終[0]}・直しを外すと {終[1]}（D-353）")
    return a and b and c and d and c外 and e and f


def 試す_手の行() -> bool:
    """D-345: 道具が行を作れない欄に AI が書いた 手の行 の帯で行の位置を作り、印「手の行」を出す。形の誤り・作った後の書き換えは止める。
    旗を外すと 手の行 を使わない。"""
    import contextlib, io
    global 手の行も使う
    print("手の行（D-345）:")
    ok = True
    with tempfile.TemporaryDirectory() as t:
        R = Path(t)
        (R / "受領").mkdir()
        pdf = R / "受領" / "答案01.pdf"
        doc = fitz.open()
        page = doc.new_page(width=595, height=842)
        page.insert_font(fontname="zen", fontfile=_フォント())
        H = 842
        行 = [f"罫線のない紙に書いた{j + 1}行目です。" for j in range(3)]
        for j in range(3):   # 右へ少し下がる行（ゆがんだ写真の形）・罫線なし
            page.insert_text((80, 200 + 40 * j), 行[j], fontsize=18, fontname="zen", morph=(fitz.Point(80, 200 + 40 * j), fitz.Matrix(1, 0, 0.0, 1, 0, 0) * fitz.Matrix(-2)))
        doc.save(pdf)
        答案 = R / "答案" / "答案01"
        答案.mkdir(parents=True)
        枠 = [60 / 595, 160 / H, 535 / 595, 300 / H]
        帯 = [[(200 + 40 * j - 24) / H, (200 + 40 * j - 24 + 15) / H, (200 + 40 * j + 10) / H, (200 + 40 * j + 10 + 15) / H] for j in range(3)]
        下 = {"答案ID": "答案01", "課題ID": "英語_作り話_01", "道具": "作り話",
             "原本": {"ファイル": "受領/答案01.pdf", "SHA256": SHA(pdf), "ページ数": 1},
             "欄": [{"欄ID": "1", "設問ID": "1", "ページ": 1, "向き": "横", "種類": "文", "行": 行, "枠": 枠, "手の行": 帯}],
             "用紙の欄": [{"種類": "記名欄", "ページ": 1, "枠": [60 / 595, 40 / H, 535 / 595, 100 / H]}],
             "あなたからの一言": "", "記名": {"氏名": "見本 太郎", "講座": "作り話の講座（第1回）"}}
        書く(答案 / "読み取り_下書き.json", 下)
        with contextlib.redirect_stdout(io.StringIO()):
            行の位置を作る(答案)
        v = 読む(答案 / "行の位置.json")
        結 = 確かめる(答案)
        止 = {x[1] for x in 結 if x[0] == "止める"}
        印 = {x[1] for x in 結 if x[0] != "止める"}
        当 = v["欄"]["1"].get("手の行") and v["欄"]["1"]["筆跡のある行数"] == 3 and "手の行" in 印 and not 止 & {"行の数", "手の行", "行の位置", "切り抜きの外"}
        print(f"  {'○' if 当 else '×'} 手の行 3 本で行の位置を作り、印「手の行」・行の数／切り抜きの外で止めない（止め {sorted(止) or 'なし'}）")
        ok &= 当
        書く(答案 / "読み取り_下書き.json", dict(下, 欄=[dict(下["欄"][0], 手の行=帯[:2] + [[0.9, 0.9, 0.95, 0.95]])]))
        止 = {x[1] for x in 確かめる(答案) if x[0] == "止める"}
        当 = {"手の行", "行の位置"} <= 止
        print(f"  {'○' if 当 else '×'} 帯が枠の外・作った後に書き換えた 手の行 は止める（{sorted(止)}）")
        ok &= 当
        書く(答案 / "読み取り_下書き.json", 下)
        手の行も使う = False
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                行の位置を作る(答案)
            当 = not 読む(答案 / "行の位置.json")["欄"]["1"].get("手の行")
        finally:
            手の行も使う = True
        print(f"  {'○' if 当 else '×'} 直しを外すと 手の行 を使わない")
        ok &= 当
    return ok


def 試す_点々の字() -> bool:
    """D-328（2026-12-10 の不具合メモ 3）: 薄い鉛筆を白黒2値でスキャンして字が点々になった作り話の答案に 印「点々の字」が出て、ふつうの答案には出ない。
    直しを外すと出ない。濃い絵（--濃く）では離れた点が減る。"""
    import random, contextlib, io
    global 点々も見る
    print("点々の字（D-328）:")
    ok = True
    with tempfile.TemporaryDirectory() as t:
        R = Path(t)
        (R / "受領").mkdir()
        元 = R / "元.pdf"
        作り話の原本(元)
        pix = fitz.open(元)[0].get_pixmap(dpi=200, colorspace=fitz.csGRAY)
        w, h = pix.width, pix.height
        罫線 = {round((150 + 32 * j) * 200 / 72) + d for j in range(4) for d in (-2, -1, 0, 1, 2)} | {round((326 + 32 * j) * 200 / 72) + d for j in range(3) for d in (-2, -1, 0, 1, 2)}
        rnd = random.Random(7)
        s = bytes(255 if v >= 128 else (0 if (y in 罫線 or (y % 2 == 0 and rnd.random() < 0.9)) else 255) for i, v in enumerate(pix.samples) for y in [i // w])   # 字だけ1行おきの細い点の並びに（まわりの黒が2つ以下）
        H = 842
        for 名, 中 in (("答案01", s), ("答案02", bytes(0 if v < 128 else 255 for v in pix.samples))):
            doc = fitz.open()
            pg = doc.new_page(width=595, height=H)
            pg.insert_image(pg.rect, pixmap=fitz.Pixmap(fitz.csGRAY, w, h, 中, False))
            doc.save(R / "受領" / f"{名}.pdf")
        def 回す(名):
            答案 = R / "答案" / 名
            答案.mkdir(parents=True, exist_ok=True)
            pdf = R / "受領" / f"{名}.pdf"
            欄 = [{"欄ID": "1", "設問ID": "1", "ページ": 1, "枠": [60 / 595, 140 / H, 535 / 595, (150 + 96 + 14) / H], "向き": "横", "種類": "文",
                  "行": [f"作り話の答え1の{j}行目です。" for j in (1, 2, 3)]},
                 {"欄ID": "2", "設問ID": "2", "ページ": 1, "枠": [60 / 595, 316 / H, 535 / 595, (326 + 64 + 14) / H], "向き": "横", "種類": "文",
                  "行": [f"作り話の答え2の{j}行目です。" for j in (1, 2)]}]
            書く(答案 / "読み取り_下書き.json", {"答案ID": 名, "課題ID": "英語_作り話_01", "道具": "作り話",
                                         "原本": {"ファイル": f"受領/{名}.pdf", "SHA256": SHA(pdf), "ページ数": 1}, "欄": 欄,
                                         "用紙の欄": [{"種類": "一言欄", "ページ": 1, "枠": [60 / 595, 700 / H, 300 / 595, 780 / H]},
                                                    {"種類": "講評欄", "ページ": 1, "枠": [310 / 595, 700 / H, 535 / 595, 780 / H]},
                                                    {"種類": "記名欄", "ページ": 1, "枠": [60 / 595, 40 / H, 535 / 595, 100 / H]}],
                                         "あなたからの一言": "", "記名": {"氏名": "見本 太郎", "講座": "作り話の講座（第1回）"}})
            with contextlib.redirect_stdout(io.StringIO()):
                行の位置を作る(答案)
            return [x for x in 確かめる(答案) if x[1] == "点々の字"]
        点, 普 = 回す("答案01"), 回す("答案02")
        点々も見る = False
        try:
            外 = 回す("答案01")
        finally:
            点々も見る = True
        当 = len(点) == 1 and not 普 and not 外
        ok &= 当
        print(f"  {'○' if 当 else '×'} 点々の答案だけに印「点々の字」（点々 {len(点)}・ふつう {len(普)}・直しを外すと {len(外)}）")
        page = fitz.open(R / "受領" / "答案01.pdf")[0]
        r = fitz.Rect(60, 150, 535, 246)
        q = 濃い絵(page, r, 200)
        class 絵:
            pass
        a, b = 絵(), 絵()
        a.w, a.h, a.s = q.width, q.height, bytes(q.samples)
        p0 = page.get_pixmap(dpi=200, clip=r, colorspace=fitz.csGRAY)
        b.w, b.h, b.s = p0.width, p0.height, bytes(p0.samples)
        全1, 点1 = 点々の割合(b, [[0, 0, 1, 1]])
        全2, 点2 = 点々の割合(a, [[0, 0, 1, 1]])
        当 = 点2 / 全2 < 点1 / 全1 * 0.5
        ok &= 当
        print(f"  {'○' if 当 else '×'} 濃い絵では離れた点が減る（{点1 / 全1:.2f} → {点2 / 全2:.2f}）")
    return ok


def _長文の用紙(p: Path, 傾き: float = 0.0):
    """作り話の長文の用紙（2 ページ・設問 3）: 見出しの線・大問の箱の数字・(n) の番号・印刷の英文・和訳の罫線の組・得点欄の箱・最後のページの下の箱。"""
    W, H = 595, 842
    doc = fitz.open()
    設 = {1: [(1, 0.30, 0.43, 3), (2, 0.60, 0.72, 3)], 2: [(3, 0.30, 0.43, 2)]}
    for n in (1, 2):
        pg = doc.new_page(width=W, height=H)
        y = lambda v, x=0.5: (v + 傾き * (x - 0.5)) * H
        pg.draw_line((0.06 * W, y(0.212, 0.06)), (0.94 * W, y(0.212, 0.94)), width=1.2)
        pg.draw_rect(fitz.Rect(0.077 * W, y(0.228), 0.11 * W, y(0.252)), width=1)
        pg.insert_text((0.085 * W, y(0.246)), str(n), fontsize=12, fontname="helv")
        for q, ny, wy, k in 設[n]:
            pg.insert_text((0.096 * W, y(ny + 0.014, 0.1)), f"({q})", fontsize=11, fontname="helv")
            for j in range(2):
                pg.insert_text((0.13 * W, y(ny + 0.014 + 0.024 * j, 0.5)), "The members walked to the station together this morning.", fontsize=11, fontname="helv")
            for j in range(k):
                pg.draw_line((0.20 * W, y(wy + 0.047 * j, 0.2)), (0.822 * W, y(wy + 0.047 * j, 0.822)), width=1)
            b = wy + 0.047 * (k - 1)
            pg.draw_rect(fitz.Rect(0.837 * W, y(b - 0.05, 0.85), 0.907 * W, y(b, 0.85)), width=1.2)
        if n == 2:
            pg.draw_rect(fitz.Rect(0.055 * W, y(0.794), 0.94 * W, y(0.935)), width=1.2)
            pg.draw_line((0.393 * W, y(0.794)), (0.393 * W, y(0.935)), width=1.2)
            pg.draw_line((0.488 * W, y(0.794)), (0.488 * W, y(0.935)), width=1.2)
            pg.draw_line((0.393 * W, y(0.865)), (0.488 * W, y(0.865)), width=1.2)
    doc.save(p)


def 試す_試しの一時フォルダ() -> bool:
    """D-391: システムの一時フォルダに別の回の作り話の案件（同じ課題ID・罫線の数 9）が残っていても、試しの一時フォルダの中の案件は
    それを「ほかの答案」に数えない。一時フォルダを分けないと数える（直しを外すと落ちる形）。"""
    import shutil as _sh
    print("試しの一時フォルダ（D-391）:")
    元 = tempfile.tempdir
    tempfile.tempdir = None
    系 = Path(tempfile.gettempdir())
    残 = Path(tempfile.mkdtemp(prefix="残った作り話_", dir=系))
    try:
        a = 残 / "答案" / "答案01"
        a.mkdir(parents=True)
        書く(a / "読み取り_下書き.json", {"課題ID": "英語_作り話_91"})
        書く(a / "行の位置.json", {"欄": {"1": {"罫線の数": 9, "行": []}}})
        def 見る():
            with tempfile.TemporaryDirectory() as t:
                b = Path(t) / "答案" / "答案01"
                b.mkdir(parents=True)
                return ほかの答案の罫線の数(b, "英語_作り話_91")
        分けない = 見る()
        分ける = 試しの一時フォルダ(見る)
    finally:
        tempfile.tempdir = 元
        _sh.rmtree(残, ignore_errors=True)
    当 = 分ける == {} and 分けない.get("1") == [9]
    print(f"  {'○' if 当 else '×'} 一時フォルダに残った別の回の案件: 分ければ数えない（{分ける}）・分けないと数える（{分けない}）")
    return 当


def 試す_小問番号のずれ() -> bool:
    """D-383（モデル分けの検証 試し2 の不具合メモ 1・12-10 の基礎演習2 の答案02）: 得点欄の箱は動かず、左の小問番号の印刷だけ 5pt 下の答案に
    型 当てる → 小問番号の枠が字に合わせて下へ動き、答案の欄を見るページ（理由 小問番号）になり、確かめる の印の文が出る。直しを外すと出ない。"""
    import contextlib, io
    global 小問番号のずれを見る
    print("小問番号のずれ（D-383）:")
    W, H = 595, 842

    def 用紙(下げ=0.0):
        d = fitz.open()
        pg = d.new_page(width=W, height=H)
        pg.draw_rect(fitz.Rect(30, 30, 330, 110), width=0.8)
        for x, y in ((440, 40), (510, 40), (440, 110)):
            pg.draw_rect(fitz.Rect(x, y, x + 25, y + 25), width=1.2)
        for r in ((495, 300, 540, 345), (495, 600, 540, 645), (240, 680, 290, 730)):
            pg.draw_rect(fitz.Rect(*r), width=0.8)
        for (x, y), t in (((40, 170), "(1)"), ((40, 470), "(2)")):
            pg.insert_text((x, y + 下げ), t, fontsize=12, fontname="helv")
        for y in range(180, 640, 32):
            pg.draw_line((70, y), (480, y), width=0.6)
        return d

    def 下書き(答案, pdf, 用紙の欄):
        答案.mkdir(parents=True, exist_ok=True)
        書く(答案 / "読み取り_下書き.json", {"答案ID": 答案.name, "課題ID": "英語_作り話_01", "道具": "作り話",
                                     "原本": {"ファイル": f"受領/{pdf.name}", "SHA256": SHA(pdf), "ページ数": 1},
                                     "欄": [{"欄ID": "1", "設問ID": "(1)", "ページ": 1, "枠": [66 / W, 180 / H, 485 / W, 290 / H], "向き": "横", "種類": "文", "行": []}],
                                     "用紙の欄": 用紙の欄, "あなたからの一言": "", "記名": {"氏名": "見本 太郎", "講座": "作り話の講座（第1回）"}})

    ok = True
    with tempfile.TemporaryDirectory() as t:
        R = Path(t)
        (R / "受領").mkdir()
        一, 二 = R / "受領" / "答案01.pdf", R / "受領" / "答案02.pdf"
        用紙().save(一)
        用紙(5.0).save(二)
        A1, A2 = R / "答案" / "答案01", R / "答案" / "答案02"
        下書き(A1, 一, [{"種類": "得点欄", "設問ID": "(1)", "ページ": 1, "枠": [497 / W, 302 / H, 538 / W, 343 / H]},
                      {"種類": "得点欄", "設問ID": "(2)", "ページ": 1, "枠": [497 / W, 602 / H, 538 / W, 643 / H]},
                      {"種類": "総得点欄", "ページ": 1, "枠": [242 / W, 682 / H, 288 / W, 728 / H]},
                      {"種類": "小問番号", "設問ID": "(1)", "ページ": 1, "枠": [37 / W, 158 / H, 60 / W, 174 / H]},
                      {"種類": "小問番号", "設問ID": "(2)", "ページ": 1, "枠": [37 / W, 458 / H, 60 / W, 474 / H]}])
        with contextlib.redirect_stdout(io.StringIO()):
            吸いつける(A1)
            型を作る(A1)

        def 当てる(旗):
            global 小問番号のずれを見る
            前 = 小問番号のずれを見る
            小問番号のずれを見る = 旗
            try:
                下書き(A2, 二, [])
                with contextlib.redirect_stdout(io.StringIO()):
                    型を当てる(A2, 上書き=True)
            finally:
                小問番号のずれを見る = 前
            d = 読む(A2 / "読み取り_下書き.json")
            上 = [u["枠"][1] * H for u in d["用紙の欄"] if u["種類"] == "小問番号"]
            return 読む(A2 / "作業" / 型の疑いのファイル名).get("答案の欄を見るページ", []), 型の答案の欄の印(A2), 上
        見る_, 印, 上 = 当てる(True)
        見る外, 印外, 上外 = 当てる(False)
        当 = (any(x.get("理由") == "小問番号" and 4 <= x["差"] <= 6 for x in 見る_) and any("小問番号の印刷の字" in x for x in 印)
             and all(abs(a - b - 5) <= 1.5 for a, b in zip(上, 上外)) and not 見る外 and not 印外)
        ok &= 当
        print(f"  {'○' if 当 else '×'} 箱は動かず小問番号の印刷だけ 5pt 下 → 番号の枠を下へ動かし、答案の欄を見るページ（理由 小問番号）と 確かめる の印（{見る_}）。"
              f"直しを外すと出ない（{見る外}）")
        # ずれのない答案（型の答案そのものの写し）では出ない
        三 = R / "受領" / "答案03.pdf"
        用紙().save(三)
        A3 = R / "答案" / "答案03"
        下書き(A3, 三, [])
        with contextlib.redirect_stdout(io.StringIO()):
            型を当てる(A3, 上書き=True)
        当 = not 読む(A3 / "作業" / 型の疑いのファイル名).get("答案の欄を見るページ")
        ok &= 当
        print(f"  {'○' if 当 else '×'} ずれのない答案では出ない")
    return ok


def 試す_長文の下書き() -> bool:
    """D-330（2026-12-10 の不具合メモ 6）: 長文の用紙（カッコの欄＋和訳の欄）の1件目に、道具が 用紙の欄 と 欄 の下書きを作る。
    和訳の欄は罫線の組から・得点欄は箱から・小問番号は大問の見出しの箱でなく (n) の字・最後のページの下の箱。組の数が設問と違えば疑い。直しを外すと作らない。"""
    import contextlib, io
    global 長文の下書きを作る
    print("長文の用紙の下書き（D-330）:")
    ok = True
    W, H = 595, 842
    with tempfile.TemporaryDirectory() as t:
        R = Path(t)
        (R / "受領").mkdir()
        pdf = R / "受領" / "答案01.pdf"
        _長文の用紙(pdf)
        答案 = R / "答案" / "答案01"
        答案.mkdir(parents=True)
        書く(答案 / "読み取り_下書き.json", {"答案ID": "答案01", "課題ID": "英語_作り話_01", "道具": "作り話",
                                     "原本": {"ファイル": "受領/答案01.pdf", "SHA256": SHA(pdf), "ページ数": 2}, "欄": [], "用紙の欄": []})
        (R / "課題" / "英語_作り話_01").mkdir(parents=True)
        書く(R / "課題" / "英語_作り話_01" / "基準.json", {"設問": [{"設問ID": "1-(1)"}, {"設問ID": "1-(2)"}, {"設問ID": "2-(1)"}]})
        with contextlib.redirect_stdout(io.StringIO()):
            戻り = 長文の下書き(答案)
        下 = 読む(答案 / "読み取り_下書き.json")
        欄 = {e["欄ID"]: e for e in 下["欄"]}
        用 = {(u["種類"], u.get("設問ID")): u for u in 下["用紙の欄"]}
        def 近い(枠, 期, 許し=4):
            return 枠 is not None and max(abs(a - b) * (W if i % 2 == 0 else H) for i, (a, b) in enumerate(zip(枠, 期))) <= 許し
        和 = 欄.get("1-(2)", {}).get("枠")
        当 = (戻り == 0 and set(欄) == {"1-(1)", "1-(1)-カッコ", "1-(2)", "1-(2)-カッコ", "2-(1)", "2-(1)-カッコ"}
             and 近い(和, [0.195, 0.72 - 0.047, 0.837 - 0.009, 0.72 + 0.094 + 0.003], 5)
             and 近い(用.get(("得点欄", "2-(1)"), {}).get("枠"), [0.837, 0.43 + 0.047 - 0.05, 0.907, 0.43 + 0.047], 3)
             and 欄.get("2-(1)", {}).get("ページ") == 2
             and abs(用.get(("小問番号", "1-(1)"), {}).get("枠", [0, 0])[1] - 0.30) < 0.012   # 大問の見出し（0.228）でなく (1)
             and all((k, None) in 用 for k in ("記名欄", "一言欄", "総得点欄", "添削者欄", "講評欄"))
             and 欄["1-(1)-カッコ"].get("カッコ") is True)
        ok &= 当
        print(f"  {'○' if 当 else '×'} 罫線の組・得点欄の箱・(n) の番号・下の箱から下書き（戻り {戻り}・欄 {len(欄)}・用紙の欄 {len(用)}）")
        書く(R / "課題" / "英語_作り話_01" / "基準.json", {"設問": [{"設問ID": "1-(1)"}, {"設問ID": "1-(2)"}]})
        with contextlib.redirect_stdout(io.StringIO()):
            戻り2 = 長文の下書き(答案, 上書き=True)
        当 = 戻り2 == 1
        ok &= 当
        print(f"  {'○' if 当 else '×'} 罫線の組（3）と設問（2）の数が違えば疑いで 1 を返す（{戻り2}）")
        try:
            長文の下書き(答案)
            当 = False
        except SystemExit:
            当 = True
        ok &= 当
        print(f"  {'○' if 当 else '×'} 下書きに欄があれば --上書き なしでは書かない")
        長文の下書きを作る = False
        try:
            長文の下書き(答案, 上書き=True)
            当 = False
        except SystemExit:
            当 = True
        finally:
            長文の下書きを作る = True
        ok &= 当
        print(f"  {'○' if 当 else '×'} 直しを外すと下書きを作らない")
        # D-384: 下書きのファイルがまだない2件目 → 案件.json から頭を書いて進む。直しを外すと（落ちずに）止めの言葉で止まる
        global 下書きの頭を作る
        pdf2 = R / "受領" / "答案02.pdf"
        _長文の用紙(pdf2)
        書く(R / "案件.json", {"ファイル": [{"種類": "答案", "答案ID": "答案02", "課題ID": "英語_作り話_01", "受領": "受領/答案02.pdf", "SHA256": SHA(pdf2)}]})
        A2 = R / "答案" / "答案02"
        下書きの頭を作る = False
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                長文の下書き(A2)
            外 = "進んだ"
        except SystemExit as e:
            外 = "止め" if "下書きの頭" in str(e) else str(e)
        except Exception as e:
            外 = type(e).__name__
        finally:
            下書きの頭を作る = True
        with contextlib.redirect_stdout(io.StringIO()):
            長文の下書き(A2)
        頭 = 読む(A2 / "読み取り_下書き.json")
        当 = (外 == "止め" and 頭["答案ID"] == "答案02" and 頭["課題ID"] == "英語_作り話_01" and 頭["原本"]["ファイル"] == "受領/答案02.pdf"
             and 頭["原本"]["ページ数"] == 2 and len(頭["欄"]) == 6 and "あなたからの一言" not in 頭)
        ok &= 当
        print(f"  {'○' if 当 else '×'} 下書きのファイルがない答案は 案件.json から頭を書いて進む（一言・記名は書かない）。直しを外すと止めの言葉で止まる（{外}）（D-384）")
    return ok


def 試す_用紙の型() -> bool:
    """D-259（今週の不具合メモ 15・D-256）: 作り話の用紙（見出しの表・QR の角・得点欄2つ・下の開いた一言欄・総得点欄・添削者欄・講評欄）で、
    1件目（まっすぐ）の目盛りの枠を 吸いつける → 型 作る、2件目（4% 縮み・ずれ・0.3 度傾いたスキャン）に 型 当てる。
    枠が線のすぐ内側に入り（枠の中に線がない・辺のすぐ外に線）、ずれの印が出ないこと、傾いた答案から型を作らないこと、
    直しを外す（見出しの位置だけで写す）と下の欄がずれて 確かめる に印が出て、印を外すと出ないことを見る。"""
    import contextlib, io
    global 型で合わせる, 枠のずれを見る
    print("用紙の型と枠のずれ（D-259）:")
    ok = True
    W, H = 595, 842
    箱たち = {"得点欄1": (495, 300, 540, 345), "得点欄2": (495, 600, 540, 645), "総得点欄": (240, 680, 290, 730),
             "添削者欄": (240, 735, 290, 790), "講評欄": (300, 680, 565, 790)}

    def 用紙(QR=True):
        src = fitz.open()
        pg = src.new_page(width=W, height=H)
        pg.insert_font(fontname="zen", fontfile=_フォント())
        pg.draw_rect(fitz.Rect(30, 30, 330, 110), width=0.8)   # 見出しの表
        for y in (56, 83):
            pg.draw_line((30, y), (330, y), width=0.8)
        pg.draw_line((110, 30), (110, 110), width=0.8)
        for x, y in ((440, 40), (510, 40), (440, 110)) if QR else ():   # QR の角
            pg.draw_rect(fitz.Rect(x, y, x + 25, y + 25), width=2.5)
        for r in 箱たち.values():
            pg.draw_rect(fitz.Rect(*r), width=0.8)
        pg.draw_line((30, 680), (230, 680), width=0.8)   # 下の開いた一言欄
        pg.draw_line((30, 680), (30, 790), width=0.8)
        pg.draw_line((230, 680), (230, 790), width=0.8)
        for (x, y), t in (((33, 692), "●あなたからの一言"), ((243, 692), "総得点"), ((243, 747), "添削者"), ((303, 692), "●講評")):
            pg.insert_text((x, y), t, fontsize=9, fontname="zen")
        for y in range(150, 280, 32):
            pg.draw_line((70, y), (480, y), width=0.6)
        return src

    def 写し(src, 倍=1.0, x=0.0, y=0.0, 度=0.0):
        doc = fitz.open()
        doc.new_page(width=W, height=H).show_pdf_page(fitz.Rect(x, y, x + W * 倍, y + H * 倍), src, 0, rotate=度)
        return doc

    def 下書き(答案, pdf, 用紙の欄):
        答案.mkdir(parents=True, exist_ok=True)
        書く(答案 / "読み取り_下書き.json", {"答案ID": 答案.name, "課題ID": "英語_作り話_01", "道具": "作り話",
                                     "原本": {"ファイル": f"受領/{pdf.name}", "SHA256": SHA(pdf), "ページ数": 1},
                                     "欄": [{"欄ID": "1", "設問ID": "1", "ページ": 1, "枠": [66 / W, 118 / H, 485 / W, 290 / H], "向き": "横", "種類": "文", "行": []}],
                                     "用紙の欄": 用紙の欄, "あなたからの一言": "", "記名": {"氏名": "見本 太郎", "講座": "作り話の講座（第1回）"}})

    def 線のすぐ内(答案) -> tuple[bool, list]:
        d = 読む(答案 / "読み取り_下書き.json")
        doc = fitz.open(原本(答案, d))
        img = 灰色(doc[0])
        悪い = []
        for u in d["用紙の欄"]:
            if u["種類"] not in 箱の欄:
                continue
            中 = 枠の中の線(img, u["枠"])
            辺 = 辺の線までの距離(img, u["枠"], 探す=0.012)
            外 = [k for k, v in 辺.items() if not (u["種類"] in 下の開いた欄 and k == "下") and (v is None or v > 0.008)]
            if 中 or 外:
                悪い.append(f"{u['種類']}{u.get('設問ID', '')}: 中の線 {len(中)}・辺の外に線のない辺 {外}")
        return not 悪い, 悪い

    with tempfile.TemporaryDirectory() as t:
        R = Path(t)
        (R / "受領").mkdir()
        src = 用紙()
        一 = R / "受領" / "答案01.pdf"
        写し(src).save(一)
        二 = R / "受領" / "答案02.pdf"
        写し(src, 0.96, 14, 22, 0.3).save(二)
        三 = R / "受領" / "答案03.pdf"
        写し(src, 1.0, 0, 0, 1.0).save(三)
        目盛り = [{"種類": "得点欄", "設問ID": "1", "ページ": 1, "枠": [(495 + 2) / W, (300 - 2) / H, (540 + 2) / W, (345 - 1) / H]},
                {"種類": "得点欄", "設問ID": "2", "ページ": 1, "枠": [(495 - 1) / W, (600 + 2) / H, (540 - 2) / W, (645 + 2) / H]},
                {"種類": "一言欄", "ページ": 1, "枠": [(30 + 2) / W, (680 + 2) / H, (230 + 2) / W, (790 - 2) / H]},
                {"種類": "総得点欄", "ページ": 1, "枠": [(240 - 2) / W, (680 + 2) / H, (290 - 2) / W, (730 + 1) / H]},
                {"種類": "添削者欄", "ページ": 1, "枠": [(240 + 1) / W, (735 + 2) / H, (290 + 1) / W, (790 + 2) / H]},
                {"種類": "講評欄", "ページ": 1, "枠": [(300 - 2) / W, (680 - 1) / H, (565 - 2) / W, (790 - 2) / H]},
                {"種類": "記名欄", "ページ": 1, "枠": [30 / W, 30 / H, 330 / W, 110 / H]}]
        A1, A2, A3 = R / "答案" / "答案01", R / "答案" / "答案02", R / "答案" / "答案03"
        下書き(A1, 一, 目盛り)
        下書き(A2, 二, [])
        下書き(A3, 三, 目盛り)
        with contextlib.redirect_stdout(io.StringIO()):
            吸いつける(A1)
            型を作る(A1)
        当, 悪い = 線のすぐ内(A1)
        ok &= 当
        print(f"  {'○' if 当 else '×'} 1件目: 目盛りの枠を吸いつけると、どの箱の欄も線のすぐ内側（枠の中に線がなく、辺のすぐ外に線） {悪い}")
        with contextlib.redirect_stdout(io.StringIO()):
            戻り = 型を当てる(A2)
        当, 悪い = 線のすぐ内(A2)
        ず = 用紙の欄のずれ(fitz.open(二), 読む(A2 / "読み取り_下書き.json")["用紙の欄"])
        当 = 当 and 戻り == 0 and not ず
        ok &= 当
        print(f"  {'○' if 当 else '×'} 2件目（4% 縮み・ずれ・0.3 度）: 型を当てると疑いなしで線のすぐ内側・ずれの印なし（戻り {戻り}） {悪い}{[x[1][:40] for x in ず]}")
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                吸いつける(A3)
                型を作る(A3)
            当 = False
        except SystemExit as e:
            当 = "傾いたページ" in str(e)
        ok &= 当
        print(f"  {'○' if 当 else '×'} 1 度傾いた答案からは型を作らない")
        with contextlib.redirect_stdout(io.StringIO()):
            戻り3 = 型を当てる(A3, 上書き=True)
        疑2, 疑3 = 読む(A2 / "作業" / 型の疑いのファイル名)["疑い"], 読む(A3 / "作業" / 型の疑いのファイル名)["疑い"]
        当 = 疑2 == [] and 戻り3 == 1 and len(疑3) >= 1 and all("ページ" in q and q.get("理由") for q in 疑3)
        ok &= 当
        print(f"  {'○' if 当 else '×'} 型の疑いを 作業/型の疑い.json に残す（確認画面が疑いの欄だけ出す・D-262）: 2件目は空・1 度傾いた答案は {len(疑3)}（{[q.get('種類', 'ページ') for q in 疑3]}）")
        前 = 型で合わせる
        try:
            型で合わせる = False
            with contextlib.redirect_stdout(io.StringIO()):
                型を当てる(A2, 上書き=True)
        finally:
            型で合わせる = 前
        ず = 用紙の欄のずれ(fitz.open(二), 読む(A2 / "読み取り_下書き.json")["用紙の欄"])
        下の = {u["種類"] for u, _ in ず}
        当 = {"講評欄", "添削者欄"} <= 下の
        ok &= 当
        print(f"  {'○' if 当 else '×'} （直しを外すと）見出しの位置だけで写した枠は下の欄ほどずれ、ずれの印が出る: {sorted(下の)}")
        def 印(見る):
            global 枠のずれを見る
            前 = 枠のずれを見る
            枠のずれを見る = 見る
            try:
                return any(x[1] == "用紙の欄のずれ" for x in 確かめる(A2))
            finally:
                枠のずれを見る = 前
        with contextlib.redirect_stdout(io.StringIO()):
            行の位置を作る(A2)
        有, 無 = 印(True), 印(False)
        当 = 有 and not 無
        ok &= 当
        print(f"  {'○' if 当 else '×'} 確かめる が「用紙の欄のずれ」の印を出す（{有}）・検査を外すと出ない（{無}）")
        with contextlib.redirect_stdout(io.StringIO()):
            型を当てる(A2, 上書き=True)
        d = 読む(A2 / "読み取り_下書き.json")
        for u in d["用紙の欄"]:   # 答案09 のように右へ 8pt・下へ 10pt ずれた枠
            u["枠"] = [round(u["枠"][0] + 8 / W, 4), round(u["枠"][1] + 10 / H, 4), round(u["枠"][2] + 8 / W, 4), round(u["枠"][3] + 10 / H, 4)]
        書く(A2 / "読み取り_下書き.json", d)
        ずれた = len(用紙の欄のずれ(fitz.open(二), d["用紙の欄"]))
        with contextlib.redirect_stdout(io.StringIO()):
            戻り = 吸いつける(A2)
        当 = ずれた >= 5 and 戻り == 0 and not 用紙の欄のずれ(fitz.open(二), 読む(A2 / "読み取り_下書き.json")["用紙の欄"]) and 線のすぐ内(A2)[0]
        ok &= 当
        print(f"  {'○' if 当 else '×'} 右へ 8pt・下へ 10pt ずれた枠（印 {ずれた}）も 吸いつける で線のすぐ内側に戻る")
        # D-324（2026-12-10 の案件の不具合メモ 2）: スキャンの中身は 5% 大きく写り、上の QR の角（動かない目印）だけ元の所。
        # 箱は得点欄2つだけ（上下の広がり 0.36・横に狭い）。前は横の倍率を 1.0 に決め打ち → 角に合わせて伸び縮みなしで写し、答案の欄が 10pt 余りずれた
    global 型の倍率を借りる, 型の倍率の広がり
    def 細い用紙(QR=True):
        src = fitz.open()
        pg = src.new_page(width=W, height=H)
        for x, y in ((440, 40), (510, 40), (440, 110)) if QR else ():
            pg.draw_rect(fitz.Rect(x, y, x + 25, y + 25), width=1.2)
        for r in (箱たち["得点欄1"], 箱たち["得点欄2"]):
            pg.draw_rect(fitz.Rect(*r), width=0.8)
        for y in range(150, 640, 32):
            pg.draw_line((70, y), (480, y), width=0.6)
        return src
    with tempfile.TemporaryDirectory() as t:
        R = Path(t)
        (R / "受領").mkdir()
        一 = R / "受領" / "答案01.pdf"
        写し(細い用紙()).save(一)
        四 = R / "受領" / "答案04.pdf"
        d4 = 写し(細い用紙(QR=False), 1.05, -15, -21)
        for x, y in ((440, 40), (510, 40), (440, 110)):
            d4[0].draw_rect(fitz.Rect(x, y, x + 25, y + 25), width=1.2)
        d4.save(四)
        A1, A4 = R / "答案" / "答案01", R / "答案" / "答案04"
        下書き(A1, 一, [{"種類": "得点欄", "設問ID": "1", "ページ": 1, "枠": [497 / W, 298 / H, 542 / W, 344 / H]},
                      {"種類": "得点欄", "設問ID": "2", "ページ": 1, "枠": [494 / W, 602 / H, 538 / W, 647 / H]}])
        with contextlib.redirect_stdout(io.StringIO()):
            吸いつける(A1)
            型を作る(A1)
        def 欄のずれ(直す):
            global 型の倍率を借りる, 型の倍率の広がり
            前 = 型の倍率を借りる, 型の倍率の広がり
            型の倍率を借りる, 型の倍率の広がり = (True, 前[1]) if 直す else (False, 0.4)
            try:
                下書き(A4, 四, [])
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    型を当てる(A4, 上書き=True)
            finally:
                型の倍率を借りる, 型の倍率の広がり = 前
            f = 読む(A4 / "読み取り_下書き.json")["欄"][0]["枠"]
            期 = [(66 * 1.05 - 15) / W, (118 * 1.05 - 21) / H, (485 * 1.05 - 15) / W, (290 * 1.05 - 21) / H]
            return max(abs(f[k] - 期[k]) * (W if k % 2 == 0 else H) for k in range(4)), buf.getvalue()
        直, 出 = 欄のずれ(True)
        外, 出外 = 欄のずれ(False)
        # D-324 追い: 吸いつきの差の疑いは 作業/型の疑い.json の「答案の欄を見るページ」に残し 確かめる の印にする。作り話では箱が目印そのものなので差は小さい → 上限を 0 にして、書く道だけを試す
        七 = R / "受領" / "答案07.pdf"
        写し(細い用紙(QR=False), 1.02, -6, -8).save(七)
        A7 = R / "答案" / "答案07"
        def 吸いつきの疑い(旗):
            global 型の倍率を借りる, 吸いつきの差も疑いの所に, 型の吸いつきの差の上限
            前 = 型の倍率を借りる, 吸いつきの差も疑いの所に, 型の吸いつきの差の上限
            型の倍率を借りる, 吸いつきの差も疑いの所に, 型の吸いつきの差の上限 = False, 旗, 0.0
            try:
                下書き(A7, 七, [])
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    型を当てる(A7, 上書き=True)
            finally:
                型の倍率を借りる, 吸いつきの差も疑いの所に, 型の吸いつきの差の上限 = 前
            j = 読む(A7 / "作業" / 型の疑いのファイル名)
            return j.get("答案の欄を見るページ", []), 型の答案の欄の印(A7), j["疑い"]
        (疑外, 印外, 画面), (疑外_旗なし, 印旗なし, _) = 吸いつきの疑い(True), 吸いつきの疑い(False)
        当 = 直 <= 3 and 外 > 8 and "疑い" in 出外
        ok &= 当
        当2 = bool(疑外) and len(印外) == len(疑外) and not 疑外_旗なし and not 印旗なし and not any("線から" in q.get("理由", "") for q in 画面)
        ok &= 当2
        print(f"  {'○' if 当2 else '×'} 写した箱が線から離れたページは 作業/型の疑い.json の「答案の欄を見るページ」に書き 確かめる の印に（確認画面の疑いには入れない）・旗を外すと書かない（D-324 追い）")
        print(f"  {'○' if 当 else '×'} 中身が 5% 大きく上の角だけ動かないスキャン（箱は得点欄2つ）: 答案の欄のずれ {直:.1f}pt（直しを外すと {外:.1f}pt・そのときは疑いが出る・D-324）")
        # D-329（答案12 の 4 ページ）: 中身は伸び縮みなしで 11pt 上・3pt 右へずれ、上の角の印3つだけが型とぴったり同じ所（得点欄は2つ）
        global 型の動かない目印を外す
        五 = R / "受領" / "答案05.pdf"
        d5 = 写し(細い用紙(QR=False), 1.0, 3, -11)
        for x, y in ((440, 40), (510, 40), (440, 110)):
            d5[0].draw_rect(fitz.Rect(x, y, x + 25, y + 25), width=1.2)
        d5.save(五)
        A5 = R / "答案" / "答案05"
        def ずれ5(外す):
            global 型の動かない目印を外す
            前 = 型の動かない目印を外す
            型の動かない目印を外す = 外す
            try:
                下書き(A5, 五, [])
                with contextlib.redirect_stdout(io.StringIO()):
                    型を当てる(A5, 上書き=True)
            finally:
                型の動かない目印を外す = 前
            f = 読む(A5 / "読み取り_下書き.json")["欄"][0]["枠"]
            期 = [(66 + 3) / W, (118 - 11) / H, (485 + 3) / W, (290 - 11) / H]
            return max(abs(f[k] - 期[k]) * (W if k % 2 == 0 else H) for k in range(4))
        直5, 外5 = ずれ5(True), ずれ5(False)
        当 = 直5 <= 3 and 外5 > 8
        ok &= 当
        print(f"  {'○' if 当 else '×'} 中身だけ 11pt ずれ上の角の印は型とぴったり同じスキャン: 答案の欄のずれ {直5:.1f}pt（直しを外すと {外5:.1f}pt・D-329）")
        global 型を通したかも見る
        A6 = R / "答案" / "答案06"
        下書き(A6, 五, [])   # 型 当てる を通さずに枠を書いた2件目
        出6, 出5, 出1 = 型を通していない印(A6, 読む(A6 / "読み取り_下書き.json")), 型を通していない印(A5, 読む(A5 / "読み取り_下書き.json")), 型を通していない印(A1, 読む(A1 / "読み取り_下書き.json"))
        型を通したかも見る = False
        try:
            外6 = 型を通していない印(A6, 読む(A6 / "読み取り_下書き.json"))
        finally:
            型を通したかも見る = True
        当 = len(出6) == 1 and not 出5 and not 出1 and not 外6
        ok &= 当
        print(f"  {'○' if 当 else '×'} 同じ課題の2件目が 型 当てる を通していなければ印「用紙の型」・型を作った答案と当てた答案には出ない・直しを外すと出ない（D-329）")
    return ok


def main() -> int:
    a = sys.argv[1:]
    if not a:
        print(__doc__)
        return 2
    c = a[0]
    if c == "画像" and len(a) == 3:
        目盛り画像(Path(a[1]), Path(a[2]))
    elif c == "行" and len(a) == 2:
        行の位置を作る(Path(a[1]))
    elif c == "行の形" and len(a) == 2:
        v = 行の形を測る(Path(a[1]))
        for k, xs in v["欄"].items():
            for x in xs:
                print(f"{k}:{x['行']}  頭 {x['頭']}（{x.get('頭の下がり')}）・終わり {x['終わり']}（{x.get('終わりの空き')}）")
        print("行の形.json を書いた。決めきれない行は採点で引かない（手順書 04 の 3b4）")
    elif c == "切り抜き" and len(a) in (2, 3) and a[2:] in ([], ["--濃く"]):
        切り抜く(Path(a[1]), 濃く=a[2:] == ["--濃く"])
    elif c == "資料" and len(a) == 3:
        資料の下書き(Path(a[1]), Path(a[2]))
    elif c == "凍結" and len(a) >= 2:
        理由 = None
        if "--止めのまま" in a:
            k = a.index("--止めのまま")
            理由 = a[k + 1] if len(a) > k + 1 and not a[k + 1].startswith("--") else ""
            if not 理由.strip():
                raise SystemExit("--止めのまま には理由を書く")
            del a[k:k + 2]
        if [x for x in a[2:] if x != "--作り直した"]:
            raise SystemExit("知らない引数: " + " ".join(a[2:]))
        凍結(Path(a[1]), "--作り直した" in a, 凍結の前に確かめる(Path(a[1]), 理由))
    elif c == "吸いつける" and len(a) == 2:
        return 吸いつける(Path(a[1]))
    elif c == "型" and len(a) >= 3 and a[1] == "作る":
        型を作る(Path(a[2]))
    elif c == "型" and len(a) >= 3 and a[1] == "当てる":
        if [x for x in a[3:] if x != "--上書き"]:
            raise SystemExit("知らない引数: " + " ".join(a[3:]))
        return 型を当てる(Path(a[2]), "--上書き" in a)
    elif c == "長文" and len(a) >= 2:
        設 = None
        if "--設問" in a:
            設 = a[a.index("--設問") + 1].split(",")
        return 長文の下書き(Path(a[1]), 設, "--上書き" in a)
    elif c == "確かめる" and len(a) == 2:
        return 表示(確かめる(Path(a[1])))
    elif c == "設問" and len(a) == 2:
        print("\n".join(設問の一覧(Path(a[1]))))
    elif c == "拡大" and len(a) >= 3:
        濃 = "--濃く" in a
        拡大(Path(a[1]), [x for x in a[2:] if x != "--濃く"], 濃く=濃)
    elif c == "試す":
        return 試しの一時フォルダ(試す)   # D-391
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
