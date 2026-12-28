#!/usr/bin/env python3
"""受付（工程0・手順書 `道具/手順/01_受付.md`・A-2）。

本人が取得した依頼のファイル（答案・解答解説の PDF。名前はサイトのままでよい）を、案件の `受領/` に写し、
答案と課題のフォルダを作る。どのファイルが何かは AI が表紙（用紙の上の印刷）を見て `受付.json` に書き、プログラムが検査する。

  python3 道具/受け付ける.py 一覧 <案件> <取得したフォルダ>
      取得したフォルダの PDF の一覧（ページ数・大きさ・文字の層の有無）と、1ページ目の上の部分の画像（作業/受付/<n>.png）。
      AI はこの画像の印刷（講座名・回）だけを見て分ける。解答解説の中身（問題・模範解答）はここでは読まない（手順書 02 の「答案を先に」）。
  python3 道具/受け付ける.py 確かめる <案件> <取得したフォルダ>
      受付.json を検査するだけ（何も写さない）。
  python3 道具/受け付ける.py 受け付ける <案件> <取得したフォルダ>
      検査に通ったら、受領/ に写して読み取り専用にし、原本のSHA256.txt・案件.json・答案/<答案ID>/・課題/<課題ID>/ を作る。
      もう一度流しても、同じ中身ならそのまま（違う中身で上書きはしない＝止める）。
  python3 道具/受け付ける.py --試す
      作り話のファイル（課題2つ・答案3枚・解答解説2つ・使わない物1つ）で通り、仕込みが止まることを確かめる。

受付.json（AI が書く・案件フォルダの直下）:
  {"ファイル": [{"元": "<取得したフォルダの中の相対パス>", "種類": "答案|解答解説|使わない",
                 "課題ID": "<教科>_<講座略称>_<回2桁か過去問の年度4桁>", "答案ID": "答案01"（答案だけ）,
                 "講座名": "<用紙に印刷された講座名と回をそのまま>", "理由": "<使わない物だけ: 何か>",
                 "ページ": [<最初>, <最後>]（つながった PDF を分けるときだけ・1 から数える）,
                 "逆さのページ": [<k>, …]（答案だけ・その答案の中で 1 から数えた逆さのページ・D-280）,
                 "傾きを直すページ": {"<k>": <度>}（答案だけ・左回りが正・0 < |度| ≤ 10・D-307）}]}

傾きを直すページ（D-307・測る役 B1 案2）:
  読み取りの止め「傾き」（罫線が 3 度より傾く）で、本人にスキャンし直してもらえないときは、止めの文にある度を 受付.json の答案の行に
  "傾きを直すページ" で書いて受け付け直す。受け付ける は 向きを直した/<答案ID>.pdf にそのページを −度 回して置いた写しを作る（縮めない・
  ページの角が外に出る。外に出る墨があれば受付の印）。読み取りは写しで 画像 からやり直す。/Rotate のあるページ・逆さと同じページは止める。

逆さのページ（D-280・本人 2026-12-05「直して返す」）:
  受付の印「N ページ目が逆さ」を見て、AI が 作業/受付/ の絵で逆さを確かめたら 受付.json の答案の行に "逆さのページ" を書いて
  受け付け直す。受け付ける は 受領/ に原本をそのまま写したうえで、向きを直した/<答案ID>.pdf に「そのページの /Rotate に 180 を
  足しただけ」の写しを作り（絵は1バイトも変えない・何回作っても同じ SHA）、案件.json の行に 読む写し を書く。読み取りは写しで
  行い（原本.ファイル = 向きを直した/<答案ID>.pdf）、書き込み位置・組版・確認画面は 原本.ファイル を開くので正立で組み、
  返却PDF も正立で出る。受領/ の原本はそのまま。

つながった PDF（サイトで複数の講座をまとめて取ると1つの PDF になる・D-066）:
  一覧 は、各ページの下に刷られた「k/N」（文字の層、なければ Mac の文字認識）で講座の切れ目を探し、
  切れ目があれば ページの範囲と、各範囲の1ページ目の上の画像（作業/受付/<n>_p<ページ>.png）を出す。
  AI は同じ PDF を範囲ごとに1行ずつ書く（"ページ" を付ける）。範囲は重ならず、全ページがどれかの行に入る。
  要らない範囲は 種類: 使わない（理由と ページ を付ける）。切れ目がはっきりあるのに ページ を書かなければ止める。
  番号が読めない・筋が通らないときは止めずに印（本人に伝える）。文字認識で使うのは k/N だけ。

初めての形（A-12・D-095）:
  確かめる・受け付ける は、講座名・答案のページ数と大きさ・解答解説の文字の層の字を 道具/形の表.json とフォントに照らし、
  形の表にない講座・まだ本物で通していない講座・この講座で初めての答案のページ数・A4 でない答案・
  フォントにも置き換えの表にも形の表にもない字・文字の層のない解答解説 を印にする（止めない）。
  ただし、講座名が形の表の講座に当たるのに課題ID の講座の鍵がその講座の 講座 と違うときは止める（D-382）。
  扱いの決まった字と通した講座は「知らせ」。印は 案件.json の 受付の印 に残し、警告の一覧を作る.py が最後に出す。
  設問と基準の形は受付では見られない（解答解説の中身は読まない。字はコードと数だけ）。
"""
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

import fitz

sys.path.insert(0, str(Path(__file__).resolve().parent))
import 版  # noqa: E402  案件の版（D-408）

ここ = Path(__file__).resolve().parent.parent
文字認識 = ここ / "道具" / "部品" / "vision_ocr"   # D-381: 運用の部品（Mac の文字認識・外へ送らない）。作り直し: swiftc -O -o 道具/部品/vision_ocr 道具/部品/vision_ocr.swift
文字認識なしで進める = False   # D-381: --試す の中で旗を立てたときだけ True にしてよい。ふだんは文字認識がなければ止まる（黙って質を落とさない）


def 文字認識がある() -> bool:
    """D-381: 文字認識があれば True。なければ止める（--試す で 文字認識なしで進める を立てたときだけ False を返して進む）。"""
    if 文字認識.exists():
        return True
    if 文字認識なしで進める:
        return False
    raise SystemExit(f"止める: 文字認識（{文字認識}）がない。`swiftc -O -o 道具/部品/vision_ocr 道具/部品/vision_ocr.swift` で作り直してからもう一度（D-381）")


文字認識の時間切れで止める = True   # D-391。--試す では False にして、直しを外すと黙って空の結果で進むことを見る
文字認識の待ち = (60, 180, 300)   # D-391: 秒。時間切れなら次の長さでやり直し、3 回とも返らなければ止める（前は黙って空の結果で進んだ）


def 文字認識する(画: Path, 待ち=None) -> list:
    """D-391: 文字認識の結果（[{"text", "chars", …}]）。パソコンが重くて時間切れ・異常終了・形の違う出力なら、待つ時間を延ばしてやり直す。
    それでも返らなければ止める（ページ番号・向きの見分けを、空の結果のまま黙って進めない）。"""
    待ち = 待ち or 文字認識の待ち
    最後 = ""
    for 秒 in 待ち:
        try:
            r = subprocess.run([str(文字認識), str(画)], capture_output=True, text=True, timeout=秒)
        except subprocess.TimeoutExpired:
            最後 = f"{秒} 秒で返らなかった"
            continue
        if r.returncode == 0:
            try:
                out = json.loads(r.stdout)
                if isinstance(out, list):
                    return out
                最後 = "出力が並びでない"
            except ValueError:
                最後 = "出力が JSON でない"
        else:
            最後 = f"終わりの番号 {r.returncode}（{r.stderr.strip()[:80]}）"
    if not 文字認識の時間切れで止める:
        return []
    raise SystemExit(f"止める: 文字認識が {len(待ち)} 回とも結果を返さなかった（{最後}）。パソコンが重いときは、ほかの重い仕事が終わってから受付をやり直す（D-391）")


番号の形 = re.compile(r"(\d{1,3})\s*[/／]\s*(\d{1,3})")
教科 = ("英語", "数学", "化学", "物理", "生物", "現代文", "古文", "漢文")
課題IDの形 = re.compile(r"^(%s)_[^_/\\\s]+_(\d{2}|\d{4})$" % "|".join(教科))   # 回2桁か、過去問の年度4桁（D-199）
答案IDの形 = re.compile(r"^答案\d{2,3}$")
答案IDの順を見る = True   # D-393。--試す では False にして、直しを外すと止まらないことを見る


def SHA(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def PDFたち(元: Path) -> list[Path]:
    return sorted(p for p in 元.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf" and not p.name.startswith("."))


def 道具の版() -> str:
    try:
        return subprocess.run(["git", "-C", str(ここ), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip() or "不明"
    except Exception:
        return "不明"


# ---------- ページの下の番号と切れ目 ----------
def _下の番号(pg, tmp: Path):
    """ページの下の帯に刷られた k/N を返す（なければ None）。文字の層を先に、なければ文字認識。"""
    W, H = pg.rect.width, pg.rect.height
    帯 = fitz.Rect(0, H * 0.93, W, H)
    m = 番号の形.findall(pg.get_text(clip=帯))
    if not m and 文字認識がある():
        pg.get_pixmap(dpi=150, clip=帯).save(tmp)
        r = 文字認識する(tmp)   # D-391: 時間切れは延ばしてやり直し・返らなければ止める
        m = [x for q in r for x in 番号の形.findall(str(q.get("text") or q.get("文字") or ""))]
    ok = [(int(k), int(n)) for k, n in m if 1 <= int(k) <= int(n)]
    return ok[-1] if len(set(ok)) == 1 else None   # 2つ以上違う物が読めたら決めない（手書きの分数など）


別の答案の分母の上限 = 20   # D-344: これより大きい分母・1 の分母は読み違いとして見ない
別の答案のページを止める = True   # D-344。--試す では False にして、直しを外すと止まらないことを見る
ページの乱れを見る = True   # D-128。--試す では False にして、直しを外すと落ちることを見る


def _逆さの番号(pg, tmp: Path):
    """ページの上の帯を上下さかさまにして、下の帯と同じ k/N が読めるか（逆さにスキャンしたページ）。読めればその (k, N)。"""
    W, H = pg.rect.width, pg.rect.height
    帯 = fitz.Rect(0, 0, W, H * 0.07)
    if not 文字認識がある():
        return None
    pg.get_pixmap(clip=帯, matrix=fitz.Matrix(150 / 72, 150 / 72).prerotate(180)).save(tmp)   # dpi を渡すと matrix が効かない（回らない）
    r = 文字認識する(tmp)   # D-391
    m = [x for q in r for x in 番号の形.findall(str(q.get("text") or q.get("文字") or ""))]
    ok = [(int(k), int(n)) for k, n in m if 1 <= int(k) <= int(n)]
    return ok[-1] if len(set(ok)) == 1 else None


ページの欠けを見る = True   # --試す では False にして、直しを外すと落ちることを見る（D-183）
横を直す = True   # D-345。--試す では False にして、直しを外すと横の写しを作らないことを見る
逆さを直す = True   # D-280。--試す では False にして、直しを外すと写しも 読む写し も作らないことを見る


写しの所 = "向きを直した"


傾きを直す = True   # D-307。--試す では False にして、直しを外すと傾きの写しを作らないことを見る
傾きの上限 = 10.0
切れる墨の下限 = 10   # 50dpi で 128 より暗い画素がこれを越えて角の外に出れば受付の印


def 写しの中身(原本: Path, ページ: list, 傾き: dict | None = None, 横: dict | None = None) -> bytes:
    """逆さのページの /Rotate に 180 を足しただけの写し（中身の絵は変えない・決まった書き方で何回作っても同じバイト・D-280）。
    傾き（{"k": 度}・D-307）があれば、そのページを −度 回して、回した外の四角に合わせて同じ大きさのページの真ん中に置く（縮めない）。
    傾きがなければ今までの作り方のまま（今ある逆さの写しの SHA を変えない）。
    横（{"k": 90 か 270}・D-345）: 中身ごと横向きのページ（PDF の向きの印がない）に /Rotate を足す（絵は変えない・逆さと同じ形）。"""
    d = fitz.open(原本)
    o = fitz.open()
    if not 傾き:
        o.insert_pdf(d)
        for k in ページ:
            o[k - 1].set_rotation((o[k - 1].rotation + 180) % 360)
        for k, deg in sorted((横 or {}).items(), key=lambda x: int(x[0])):
            o[int(k) - 1].set_rotation((o[int(k) - 1].rotation + int(deg)) % 360)
        return o.tobytes(garbage=3, deflate=True, no_new_id=True)
    for i, pg in enumerate(d):
        k = i + 1
        if str(k) in 傾き:
            if pg.rotation or k in ページ or str(k) in (横 or {}):
                raise ValueError(f"傾きを直すページ {k} に /Rotate か 逆さ か 横 がある（作らない）")
            q = o.new_page(width=pg.rect.width, height=pg.rect.height)
            q.show_pdf_page(_回した四角(pg.rect.width, pg.rect.height, float(傾き[str(k)])), d, i, rotate=-float(傾き[str(k)]))
        else:
            o.insert_pdf(d, from_page=i, to_page=i)
            if k in ページ:
                o[-1].set_rotation((o[-1].rotation + 180) % 360)
            if str(k) in (横 or {}):
                o[-1].set_rotation((o[-1].rotation + int(横[str(k)])) % 360)
    return o.tobytes(garbage=3, deflate=True, no_new_id=True)


def _回した四角(W: float, H: float, θ: float) -> fitz.Rect:
    import math
    t = math.radians(abs(θ))
    W2, H2 = W * math.cos(t) + H * math.sin(t), W * math.sin(t) + H * math.cos(t)
    return fitz.Rect((W - W2) / 2, (H - H2) / 2, (W + W2) / 2, (H + H2) / 2)


def 傾きで切れる墨(doc, i: int, θ: float) -> int:
    """D-307: doc の i ページ目（0 から）を −θ 回して置くと、ページの外（角）に出る墨（50dpi で 128 より暗い画素）の数。
    回した物を外の四角の大きさの紙に置いて描き、真ん中の元のページの大きさの外を数える（写しの中身と同じ置き方）。"""
    pg = doc[i]
    W, H = pg.rect.width, pg.rect.height
    r = _回した四角(W, H, θ)
    o = fitz.open()
    q = o.new_page(width=r.width, height=r.height)
    q.show_pdf_page(q.rect, doc, i, rotate=-θ)
    pix = q.get_pixmap(dpi=50, colorspace=fitz.csGRAY)
    z = 50 / 72
    x0, x1 = int(-r.x0 * z) + 1, int((W - r.x0) * z) - 1
    y0, y1 = int(-r.y0 * z) + 1, int((H - r.y0) * z) - 1
    s, w = pix.samples, pix.width
    return sum(1 for y in range(pix.height) for x in range(w)
               if s[y * w + x] < 128 and not (x0 <= x < x1 and y0 <= y < y1))


def 写しを確かめる(案件: Path, 記: dict, 下書きの原本: str) -> list:
    """読み取りの材料の 確かめる が使う（D-280）。案件.json の答案の行 記 と、下書きの 原本.ファイル を照らす。空なら通る。"""
    写 = 記.get("読む写し")
    if not 写:
        return [] if 記["受領"] == 下書きの原本 else [f"受付の記録では 原本 {記['受領']}（下書きは {下書きの原本}）"]
    出 = []
    何 = "・".join(([f"{写['回したページ']} ページを 180 度"] if 写.get("回したページ") else [])
                  + ([f"{k} ページを {d} 度（横）" for k, d in 写["横に回したページ"].items()] if 写.get("横に回したページ") else [])
                  + ([f"{k} ページを {θ} 度" for k, θ in 写["傾きを直すページ"].items()] if 写.get("傾きを直すページ") else []))
    if 下書きの原本 != 写["ファイル"]:
        出.append(f"受付で向きを直した写し（{写['ファイル']}・{何}）があるのに、下書きは {下書きの原本} で読んでいる"
                 " → 原本.ファイル を写しにして 画像 からやり直す")
    p = 案件 / 写["ファイル"]
    if not p.exists():
        出.append(f"{写['ファイル']} がない → 受け付ける.py 受け付ける をもう一度")
    elif SHA(p) != hashlib.sha256(写しの中身(案件 / 記["受領"], 写.get("回したページ", []), 写.get("傾きを直すページ"), 写.get("横に回したページ"))).hexdigest():
        出.append(f"{写['ファイル']} が 受領/ の原本＋{何} の回転と合わない（古い写しか手で作った写し）"
                 " → 消して 受け付ける.py 受け付ける をもう一度")
    return 出


字の向きも見る = True   # D-292（B1 案1）。--試す では False にして、直しを外すと印が出ないことを見る


def 字の向き(pg) -> tuple:
    """D-292（測る役 B1 の `入れる案.py` をそのまま写した）: ページ全体を 100dpi で Mac の文字認識に通し、読めた字の x が左から右へ増える数（増）と減る数（減）を数える。
    Mac の文字認識は逆さの字も読むが、そのときの字は右から左へ並ぶ。('正'|'逆'|'?', 増, 減)。文字認識がなければ ('?', 0, 0)。"""
    if not 文字認識がある():
        return "?", 0, 0
    with tempfile.TemporaryDirectory() as t:
        p = Path(t) / "頁.png"
        pg.get_pixmap(dpi=100).save(p)
        r = 文字認識する(p, (120, 240, 360))   # D-391
    増 = 減 = 0
    for q in r:
        xs = [c["x0"] for c in q.get("chars", [])]
        for u, v in zip(xs, xs[1:]):
            増 += v > u
            減 += v < u
    if 増 >= 20 and 増 >= 3 * 減:
        return "正", 増, 減
    if 減 >= 20 and 減 >= 3 * 増:
        return "逆", 増, 減
    return "?", 増, 減


def 向きの印(どこ: str, i: int, a: int, 番号, 逆の番号, 向き, 直す: set):
    """D-292: ページの乱れ に足す1行（今の「逆さらしい」の後ろ）。i は PDF の 0 から・a は範囲の頭（1 から）。"""
    k = i + 2 - a
    if k in 直す or not 文字認識がある():   # 文字認識のない所（Mac 以外）では全部のページが ? になるので出さない（今のまま）
        return None
    if 向き[0] == "?" and (番号 is not None or 逆の番号 is not None):
        return None   # 番号で向きが分かったページ
    if 番号 is None and 逆の番号 is None and 向き[0] == "逆":
        return (f"{どこ}: {i + 1}ページ目が逆さ（上下が反対）らしい（下の番号は読めないが、字が右から左へ並ぶ・増 {向き[1]}・減 {向き[2]}）。作業/受付/ の絵で確かめ、"
                f"逆さなら 受付.json のこの答案の行に \"逆さのページ\": [{k}] を書いて 受け付ける をやり直す（向きを直した写しで読む・止めない・D-280）")
    if 番号 is not None and 向き[0] == "逆":
        return f"{どこ}: {i + 1}ページ目は下の番号 {番号[0]}/{番号[1]} が読めたのに、字が右から左へ並ぶ（逆さかもしれない）。作業/受付/ の絵か原本のそのページで向きを見る"
    if 向き[0] == "?":
        return f"{どこ}: {i + 1}ページ目の向きを確かめられない（字が少ない・下の番号も読めない）。作業/受付/ の絵か原本のそのページで向きを見る（逆さなら 逆さのページ）"
    return None


def ページの乱れ(どこ: str, doc, 番号: list, a: int, b: int, 直す: set = frozenset()) -> list:
    """答案のページが逆さ（下の番号が読めず、上の帯を逆さにすると読める）・下の番号の順が違う、を印にする（止めない）。
    読み取りは上下の向きを直さないので、逆さのページは読み取りの前に本人に取り直してもらうか、AI が向きを直した写しで受け付け直す。"""
    出 = []
    with tempfile.TemporaryDirectory() as t:
        for i, pg in enumerate(doc):
            if a <= i + 1 <= b and 番号[i] is None:
                k = _逆さの番号(pg, Path(t) / "u.png")
                if k and 逆さを直す and (i + 2 - a) in 直す:
                    出.append(f"{どこ}: {i + 1}ページ目が逆さ（上下が反対）だった（ページの上の端に逆さの「{k[0]}/{k[1]}」）。向きを直した写しで読み・組み、"
                             "返却PDF も正立で返す（受領/ の原本はそのまま・本人 2026-12-05・D-280）")
                elif k and 逆さを直す:
                    出.append(f"{どこ}: {i + 1}ページ目が逆さ（上下が反対）らしい（ページの上の端に逆さの「{k[0]}/{k[1]}」がある）。作業/受付/ の絵で確かめ、"
                             f"逆さなら 受付.json のこの答案の行に \"逆さのページ\": [{i + 2 - a}] を書いて 受け付ける をやり直す（向きを直した写しで読む・止めない・D-280）")
                elif k:
                    出.append(f"{どこ}: {i + 1}ページ目が逆さ（上下が反対）らしい（ページの上の端に逆さの「{k[0]}/{k[1]}」がある）。読み取りは向きを直さない。サイトは生徒が出したままの PDF を返すので取り直しても同じことが多い → その答案だけ止めて、受付の終わりに本人に聞く（受付で聞く・ほかの答案は進める）")
    ks = [番号[i] for i in range(a - 1, b) if 番号[i]]
    # D-183（想定の表 受付-答案のページの欠けや重なり）: 範囲の全部のページに同じ N の下の番号が読めたときだけ、1〜N がちょうど1回ずつかを見る
    # （番号のない白紙・余分なページがあれば言わない＝欠けと決められない）。逆さと同じく、その答案だけ止めて受付の終わりに本人に聞く。
    if ページの欠けを見る and ks and len(ks) == b - a + 1 and len({n for _, n in ks}) == 1:
        N = ks[0][1]
        欠け = [k for k in range(1, N + 1) if k not in [x for x, _ in ks]]
        重なり = sorted({k for k, _ in ks if [x for x, _ in ks].count(k) > 1})
        外 = sorted({k for k, _ in ks if not 1 <= k <= N})
        if 欠け or 重なり or 外:
            出.append(f"{どこ}: 下のページ番号（{'・'.join(f'{k}/{n}' for k, n in ks)}）で"
                      f"{'・'.join(([f'{N} ページのうち ' + '・'.join(map(str, 欠け)) + ' ページがない'] if 欠け else []) + ([' '.join(map(str, 重なり)) + ' ページが2回ある'] if 重なり else []) + ([' '.join(map(str, 外)) + ' ページが N より大きい'] if 外 else []))}。"
                      "サイトの PDF の取り違えか生徒の出し忘れ → その答案だけ止めて、受付の終わりに本人に聞く（取り直すか、このまま進めるか・ほかの答案は進める）")
    if len(ks) >= 2 and [k for k, _ in ks] != sorted(k for k, _ in ks):
        出.append(f"{どこ}: 下のページ番号の順が違う（{'・'.join(f'{k}/{n}' for k, n in ks)}）。サイトの PDF の順のまま受け付けるので、本人に伝える（止めない）")
    if 字の向きも見る:   # D-292（B1 案1）: 番号で分からない逆さを字の並びの向きで（測る役の 案を当てて回す.py と同じく、今の印の後ろに足す）
        with tempfile.TemporaryDirectory() as t:
            for i, pg in enumerate(doc):
                if not (a <= i + 1 <= b):
                    continue
                逆の番号 = _逆さの番号(pg, Path(t) / "u.png") if 番号[i] is None else None
                x = 向きの印(どこ, i, a, 番号[i], 逆の番号, 字の向き(pg), 直す)
                if x:
                    出.append(x)
    return 出


def 別の答案のページ(どこ: str, 番号: list, a: int, b: int) -> str | None:
    """下のページ番号 k/N で、別の生徒（か別の回）の答案のページが混ざっているらしい形を止める（D-344）。
    読めた番号の分母 N が 2 つ以上ある（読めないページは見ない）。同じ N で同じ k が 2 回ある形は D-183 の印（本人に聞く）のまま。
    読み違いなら AI が 作業/受付/ の絵で見出しの講座名・回・生徒ID を確かめ、受付.json のその答案の行に "別の答案ではない": "<見た物>" を書く。"""
    ks = [番号[i] for i in range(a - 1, b) if 番号[i]]
    Ns = sorted({n for k, n in ks if 2 <= n <= 別の答案の分母の上限 and 1 <= k <= n})   # 「1/1」「16/41」は読み違いが多い（予行演習 175 答案で 3）
    if len(Ns) < 2:
        return None
    並び = "・".join(f"{k}/{n}" for k, n in ks)
    why = f"分母が違う（{'・'.join(f'/{n}' for n in Ns)}）"
    return (f"{どこ}: 下のページ番号（{並び}）で{why}。別の生徒か別の回の答案のページが混ざっているらしい → この答案を止め、"
            "本人に知らせて予備校へ連絡してもらう（取り直した答案が届くまで進めない・ページを除いて添削しない・D-343）。"
            "番号の読み違いなら、作業/受付/ の絵で各ページの見出し（講座名・回・生徒ID）を見て、受付.json のこの答案の行に "
            "\"別の答案ではない\": \"<見た物>\" を書いてやり直す")


def ページ番号(p: Path, 案件: Path) -> list:
    """各ページの (k, N) か None。案件の 作業/受付/ページ番号.json に SHA ごとに控える。"""
    控え = 案件 / "作業" / "受付" / "ページ番号.json"
    h = SHA(p)
    try:
        d = json.loads(控え.read_text(encoding="utf-8"))
    except Exception:
        d = {}
    if h in d:
        return [tuple(x) if x else None for x in d[h]]
    控え.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as t:
        r = [_下の番号(pg, Path(t) / "b.png") for pg in fitz.open(p)]
    d[h] = r
    控え.write_text(json.dumps(d, ensure_ascii=False) + "\n", encoding="utf-8")
    return r


def 切れ目(番号: list):
    """番号から講座の範囲 [(最初, 最後), ...]（1 から）を返す。全部のページが 1/N…N/N の続きで埋まるときだけ。決まらなければ None。"""
    範囲, i = [], 0
    while i < len(番号):
        x = 番号[i]
        if not x or x[0] != 1:
            return None
        N = x[1]
        if i + N > len(番号) or any(番号[i + j] != (j + 1, N) for j in range(N)):
            return None
        範囲.append((i + 1, i + N))
        i += N
    return 範囲


def つながりの証拠(番号: list) -> bool:
    """止めてよいほどはっきり、複数の講座がつながっているか: 1ページ目が 1/N で総ページ数が N より多く、N+1 ページ目が 1/M。"""
    if not 番号 or not 番号[0] or 番号[0][0] != 1:
        return False
    N = 番号[0][1]
    return len(番号) > N and 番号[N] is not None and 番号[N][0] == 1


# ---------- 一覧 ----------
def 一覧(案件: Path, 元: Path):
    出 = 案件 / "作業" / "受付"
    出.mkdir(parents=True, exist_ok=True)
    for n, p in enumerate(PDFたち(元), 1):
        try:
            doc = fitz.open(p)
        except Exception as e:
            print(f"{n:02d}  {p.relative_to(元)}  PDF として開けない（{e}）→ 本人に取得し直しを頼む")
            continue
        if doc.needs_pass or not len(doc):   # D-183: パスワードの要る PDF（開くと道具が落ちていた）・ページのない PDF
            print(f"{n:02d}  {p.relative_to(元)}  {'開くのにパスワードが要る' if doc.needs_pass else 'ページがない'} → 中を見られない。本人に取得し直しを頼む")
            continue
        pg = doc[0]
        W, H = pg.rect.width, pg.rect.height
        層 = sum(len(q.get_text().strip()) for q in doc)
        pg.get_pixmap(dpi=100, clip=fitz.Rect(0, 0, W, H * 0.14)).save(出 / f"{n:02d}.png")
        向き = "A4たて" if (round(W), round(H)) in ((595, 842), (595, 841), (596, 842)) else f"{round(W)}×{round(H)}pt"
        print(f"{n:02d}  {p.relative_to(元)}  {len(doc)}ページ・{向き}・文字の層 {'あり' if 層 else 'なし'}  → 作業/受付/{n:02d}.png")
        番号 = ページ番号(p, 案件)
        範囲 = 切れ目(番号)
        if 範囲 and len(範囲) > 1:
            print(f"    ★ {len(範囲)} 講座がつながっている（下のページ番号）。範囲ごとに1行ずつ書き、\"ページ\" を付ける:")
            for a, b in 範囲:
                doc[a - 1].get_pixmap(dpi=100, clip=fitz.Rect(0, 0, W, H * 0.14)).save(出 / f"{n:02d}_p{a:02d}.png")
                print(f"      ページ [{a}, {b}]  → 作業/受付/{n:02d}_p{a:02d}.png")
        elif 範囲 is None and つながりの証拠(番号):
            print("    ★ つながっているらしいが、下のページ番号の続きが読み切れない。止めて本人に聞く（1講座ずつ取り直してもらう）")
        elif 範囲 is None:
            print(f"    （下のページ番号が読み切れない: {sum(x is None for x in 番号)}/{len(番号)} ページ。つながりは確かめられない）")
    print("1ページ目の上の画像の印刷（講座名・回・用紙の題）を見て、受付.json を書く（手順書 01）。★ の PDF は範囲ごとの画像も見る。")


# ---------- 検査 ----------
過去問の年度も回 = True   # D-199。--試す では False にして、直しを外すと印が出ることを見る
過去問の頭 = "大学別過去問添削講座"   # 解答解説の題の頭（答案の用紙の講座名にはない）


def 講座の鍵(名: str) -> tuple:
    """講座名を比べる鍵（D-067）: (最後の 第N回 より前の部分, N)。全角・半角は揃え（NFKC）、空白と末尾の括弧は落とす。
    第N回 より後ろ（「問題」「）」など）は見ない。第N回 が読めなければ (全体, None)。"""
    s = re.sub(r"\s+", "", unicodedata.normalize("NFKC", 名))
    m = ([None] + list(re.finditer(r"第(\d+)回", s)))[-1]   # 最後の 第N回（講座名そのものに「第2回…」を含んでもよいように）
    if not m and 過去問の年度も回:   # 過去問（大学別 過去問添削講座）は年度が回の代わり（答案「名古屋大学 英語 2023」・題「大学別 過去問添削講座 名古屋大学 英語 2023 問題」・D-199）
        m = ([None] + list(re.finditer(r"(?<!\d)(20\d\d)(?!\d)", s)))[-1]
        if m:
            return (s[:m.start()].removeprefix(過去問の頭).rstrip("(（[［〔【"), int(m.group(1)))
    if not m:
        return (s, None)
    return (s[:m.start()].rstrip("(（[［〔【"), int(m.group(1)))


# ---------- 形の表と照らす（A-12・D-095）: 初めての形を受付の日に本人へ知らせる。止めない ----------
形の表のファイル = ここ / "道具" / "形の表.json"
状態たち = ("本物で通した", "作り話で通る", "まだ")


def 講座の名前の鍵(名: str) -> str:
    """形の表の講座名と比べる鍵: NFKC・空白を落とし、～/〜/~ をそろえ、「／」（先生の名前）と 第N回 より後ろを落とす。"""
    s = re.sub(r"\s+", "", unicodedata.normalize("NFKC", 名)).replace("〜", "~").replace("〜", "~")
    s = re.split(r"[/]", s, maxsplit=1)[0]
    m = ([None] + list(re.finditer(r"第\d+回", s)))[-1]   # 最後の 第N回 より前（D-067 の 講座の鍵 と同じ）
    if not m and 過去問の年度も回:   # 過去問は年度より前（年度ごとに別の講座にしない・D-199）
        m = ([None] + list(re.finditer(r"(?<!\d)20\d\d(?!\d)", s)))[-1]
        if m:
            return s[:m.start()].removeprefix(過去問の頭).rstrip("(（[［〔【")
    s = s[:m.start()] if m else s
    return s.rstrip("(（[［〔【")


def 形の表を読む(p: Path = None) -> dict:
    """形の表.json を読んで形を確かめる。おかしければ ValueError（受付では止めずに印にする）。"""
    d = json.loads(Path(p or 形の表のファイル).read_text(encoding="utf-8"))
    だめ = []
    形ID = set()
    for x in d.get("形", []):
        if x.get("状態") not in 状態たち:
            だめ.append(f"形 {x.get('形ID')}: 状態「{x.get('状態')}」")
        if x.get("状態") == "本物で通した" and not x.get("本物"):
            だめ.append(f"形 {x.get('形ID')}: 本物で通した なのに 本物 の課題ID がない")
        if x.get("状態") == "作り話で通る" and not x.get("作り話"):
            だめ.append(f"形 {x.get('形ID')}: 作り話で通る なのに 作り話 の試しがない")
        if x.get("形ID") in 形ID:
            だめ.append(f"形 {x.get('形ID')}: 2回ある")
        形ID.add(x.get("形ID"))
    課題たち = set()
    for k in d.get("講座", []):
        if k.get("状態") not in 状態たち or not k.get("講座名") or not k.get("講座"):
            だめ.append(f"講座 {k.get('講座')}: 状態・講座名・講座 のどれかがおかしい")
        for r in k.get("通した回", []):
            課題たち.add(r.get("課題ID"))
            if not r.get("課題ID", "").startswith(k.get("講座", "?") + "_") or not r.get("答案のページ数"):
                だめ.append(f"講座 {k.get('講座')}: 通した回 {r.get('課題ID')} の課題ID・答案のページ数")
        if k.get("状態") == "本物で通した" and not k.get("通した回"):
            だめ.append(f"講座 {k.get('講座')}: 本物で通した なのに 通した回 がない")
    for x in d.get("形", []) + d.get("フォントにない字", {}).get("字", []):
        for c in x.get("本物", []):
            if c not in 課題たち:
                だめ.append(f"{x.get('形ID') or x.get('コード')}: 本物の {c} が講座の 通した回 にない")
    for x in d.get("フォントにない字", {}).get("字", []):
        if len(x.get("字", "")) != 1 or x.get("コード") != f"U+{ord(x.get('字', ' ')[:1] or ' '):04X}" or not x.get("すること"):
            だめ.append(f"フォントにない字 {x.get('字')}: 字・コード・すること")
    if だめ:
        raise ValueError("形の表.json の形が違う: " + " / ".join(だめ))
    return d


def 部品の範囲(c: str) -> bool:
    sys.path.insert(0, str(ここ / "道具"))
    import 赤入れ部品 as m
    return m.発音記号の範囲(c)


def _フォント():
    sys.path.insert(0, str(ここ / "道具"))
    import 赤入れ部品 as m   # 1つの部品を使う（--試す で 別の字体で刷る を切り替えられるように・D-132）
    return m.混ぜた字体(m.フォントの場所())   # 発音記号は別の字体（Inter）で刷れるので「ある」（D-132）


def _字体の見せる名(名) -> str:
    sys.path.insert(0, str(ここ / "道具"))
    import 赤入れ部品 as m
    return m.字体の見せる名(名)


_読み取り = None


def _読み取りの道具():
    """読み取りの材料を作る.py（資料の下書きが合字を開き、化けた字を あやしい にして 確かめる で止める・D-181）。写さずに読む（ずれないように）。"""
    global _読み取り
    if _読み取り is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("読み取りの材料を作る", ここ / "道具" / "読み取りの材料を作る.py")
        _読み取り = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_読み取り)
    return _読み取り


def 資料の下書きの扱い(c: str) -> str | None:
    """解答解説の文字の層の字のうち、刷れないが資料の下書き（手順書 02 の B）で扱いの決まった字なら、その扱いの文（受付の知らせ）。
    合字（ﬁ など）は道具が元の字に開く。制御文字・私用領域・組み合わせの字（U+0300–036F）・見えない字は下書きが あやしい にし、確かめる が「字」で
    止め、AI が画像で見て直す（D-181）。どちらも 読み取りの材料を作る.py の決まりをそのまま使う（その旗を外せば知らせでなく印に戻る）。
    離れた濁点（U+3099）は下書きで止まるか試していないので、ここに入れない（印のまま）。"""
    m = _読み取りの道具()
    if m.合字を開く and m._合字.fullmatch(c):
        return f"合字 U+{ord(c):04X}（「{unicodedata.normalize('NFKC', c)}」の1字の形）: 資料の下書きで道具が「{unicodedata.normalize('NFKC', c)}」に開く（D-181）"
    if m.化けの形(c):
        候補 = m.化けの候補.get(c)
        return (f"化けた字 U+{ord(c):04X}（{unicodedata.name(c, '名のない字')}）: 資料の下書きが あやしい にし（{'候補「' + '」「'.join(候補) + '」' if 候補 else '候補なし'}）、"
                f"確かめる が「字」で止める → AI が画像で見て直す（手順書 02 の B の 2・D-181）")
    return None


def _字の見せ方(c: str) -> str:
    """知らせ・印の文に字を出す形。制御文字・組み合わせの字・見えない字は字そのものを出さず、コードだけ（D-183）。"""
    return "" if unicodedata.category(c)[0] in "CMZ" and not c.isspace() else f"「{c}」"


def _刷る字の表() -> dict:
    """置き換えて刷る字（続きのページを組む.py の 刷る字の表）。写さずに読む（ずれないように）。"""
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("続きのページを組む", ここ / "道具" / "続きのページを組む.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return dict(m.刷る字の表)
    except Exception:
        return {}


改訂も見る = True   # D-246（本人 2026-12-02「改訂とかはあるかもしれないからさ」）。--試す では False にして、直しを外すと印が出ないことを見る


def 前の解答解説と比べる(課題ID: str, 元: Path, 案件の根: Path = None) -> tuple[list, list]:
    """同じ課題ID の解答解説を前の案件で受け付けていれば、中身（SHA256）を比べる。違えば印（改訂か別の版。採点基準は今回の物から作る）、
    同じなら知らせ。基準は毎回その案件の解答解説から作る（前の基準は写さない）ので、印は「前と違う所がある」と本人と役に知らせるだけ。"""
    if not 改訂も見る:
        return [], []
    根 = Path(案件の根) if 案件の根 else ここ / "案件"
    前 = sorted(p for p in 根.glob(f"*/受領/解答解説_{課題ID}.pdf")
               if not p.parent.parent.name.startswith(("試し_", "予行演習_下見")) and p.parent.parent.name != _今の案件)
    if not 前:
        return [], []
    今 = _解答解説の中身(Path(元))
    違う = [p.parent.parent.name for p in 前 if _解答解説の中身(p) != 今]
    同じ = [p.parent.parent.name for p in 前 if p.parent.parent.name not in 違う]
    印 = [f"課題 {課題ID}: 前に受け付けた解答解説（{'・'.join(違う)}）と中身が違う（改訂か別の版かもしれない。採点基準は今回の解答解説から作る。02 の B で違う所に気をつける）"] if 違う else []
    知 = []
    if 同じ and not 違う:
        確 = [n for n in 同じ if _本人が確定した読み取り(根 / n / "課題" / 課題ID)]
        知 = [f"課題 {課題ID}: 前に受け付けた解答解説（{'・'.join(同じ)}）と同じ中身（文字と絵がページごとに同じ・D-254）"
              + (f"。本人が確かめて確定した読み取りがある: {'・'.join(確)}" if 確 else "。本人が確かめた読み取りはない（予行演習だけ）")]
    return 印, 知


_今の案件 = None
中身で比べる = True   # D-254: ファイルの SHA は取るたびに変わる（作った日付だけ違う）。文字の層と絵をページごとに比べる。--試す では False にして落ちることを見る


def _解答解説の中身(p: Path):
    """同じ中身かを比べる鍵。ページごとの文字の層と、粗い絵（60dpi）のハッシュ。読めなければファイルの SHA。"""
    if not 中身で比べる:
        return hashlib.sha256(p.read_bytes()).hexdigest()
    try:
        import fitz
        d = fitz.open(p)
        鍵 = tuple((pg.get_text(), hashlib.sha256(pg.get_pixmap(dpi=60).samples).hexdigest()) for pg in d)
        d.close()
        return 鍵
    except Exception:
        return hashlib.sha256(p.read_bytes()).hexdigest()


def _本人が確定した読み取り(課題: Path) -> bool:
    try:
        確 = json.loads((課題 / "確認_資料.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return "予行演習" not in 確 and "AIで確定" not in 確 and (課題 / "資料読み取り.json").exists()


講座の鍵を形の表で止める = True   # D-382。--試す で False にして、止めがないと落ちることを見る


def 講座の鍵と形の表(行: list, 表のファイル: Path = None) -> list:
    """止めを返す（D-382）: 講座名は形の表のある講座に当たるのに、課題ID の講座の鍵（最後の _<回> より前）がその講座の 講座 と違う。
    例: 講座名は形の表で 英語_長文読解2 なのに、英語_スイスイ2_04 と付けた。写し・基準・形の表の照らしが別の講座として扱われるので止める。
    形の表にない講座名は止めない（初めての講座は 形の表と照らす の印）。形の表が読めなければ止めない（その印は 形の表と照らす が出す）。"""
    if not 講座の鍵を形の表で止める:
        return []
    try:
        表 = 形の表を読む(表のファイル)
    except Exception:
        return []
    鍵から = {}
    for k in 表.get("講座", []):
        for 名 in k["講座名"]:
            鍵から.setdefault(講座の名前の鍵(名), set()).add(k["講座"])
    止 = []
    for f in 行:
        if f.get("種類") not in ("答案", "解答解説") or not f.get("課題ID") or not f.get("講座名"):
            continue
        講座たち = 鍵から.get(講座の名前の鍵(f["講座名"]))
        if 講座たち and f["課題ID"].rsplit("_", 1)[0] not in 講座たち:
            止.append(f"{f.get('元')}: 課題ID {f['課題ID']} の講座の鍵が、講座名の講座（形の表の {'・'.join(sorted(講座たち))}）と違う。"
                     f"講座の鍵は形の表の 講座 に合わせる（例 {sorted(講座たち)[0]}_<回>・手順書 01 の 3・D-382）")
    return 止


def 形の表と照らす(行: list, ある: dict, 表のファイル: Path = None) -> tuple[list, list]:
    """(印, 知らせ) を返す。止めは出さない。
    印: 形の表にない講座・まだ本物で通していない講座・この講座で初めての答案のページ数・A4 でない答案・
        フォントにも置き換えの表にも形の表にもない字（解答解説の文字の層と講座名）・文字の層のない解答解説。
    知らせ: 本物で通した講座の回と答案のページ数・扱いの決まっているフォントにない字（1字1行）。
    受付は設問と基準の形を見られない（解答解説の中身は読まない）。字はコードと数だけを出す。"""
    印, 知らせ = [], []
    try:
        表 = 形の表を読む(表のファイル)
    except Exception as e:
        return [f"形の表.json が読めず、初めての形を確かめられなかった（開発へ・{str(e)[:120]}）"], []
    鍵から = {}
    for k in 表.get("講座", []):
        for 名 in k["講座名"]:
            鍵から[講座の名前の鍵(名)] = k
    課題 = {}
    for f in 行:
        if f.get("種類") in ("答案", "解答解説") and f.get("課題ID") and f.get("元") in ある:
            課題.setdefault(f["課題ID"], []).append(f)
    for 課, fs in sorted(課題.items()):
        for f in fs:
            if f.get("種類") == "解答解説":
                try:
                    a, b = 前の解答解説と比べる(課, ある[f["元"]])
                    印 += a
                    知らせ += b
                except OSError:
                    pass
        当たり = [鍵から[講座の名前の鍵(f.get("講座名", ""))] for f in fs if 講座の名前の鍵(f.get("講座名", "")) in 鍵から]
        名 = next((f.get("講座名") for f in fs if f.get("講座名")), "")
        if not 当たり:
            印.append(f"課題 {課}: 講座名「{講座の名前の鍵(名)}」は形の表にない（初めての講座。用紙・設問・基準の形が今までと違うかもしれない。間に合うかを受付の日に決める）")
            continue
        k = 当たり[0]
        if k["状態"] != "本物で通した":
            印.append(f"課題 {課}: 講座 {k['講座']} は形の表にあるが、まだ本物で通していない（{k.get('メモ', '')}）")
            continue
        見た = sorted({n for r in k["通した回"] for n in r["答案のページ数"]})
        回たち = "・".join(r["課題ID"].rsplit("_", 1)[-1] for r in k["通した回"])
        知らせ.append(f"課題 {課}: 講座 {k['講座']} は本物で通した（回 {回たち}・答案 {'・'.join(map(str, 見た))} ページ）")
        for f in fs:
            if f["種類"] != "答案":
                continue
            doc = fitz.open(ある[f["元"]])
            a, b = f["ページ"] if _範囲の形(f.get("ページ"), len(doc)) else (1, len(doc))
            n = b - a + 1
            if n not in 見た:
                印.append(f"{f.get('答案ID')}（課題 {課}）: 答案が {n} ページで、この講座で初めてのページ数（今まで {'・'.join(map(str, 見た))}）。用紙や設問が今までと違うかもしれない")
    try:
        font = _フォント()
    except Exception as e:
        return 印 + [f"フォントが開けず、字を確かめられなかった（開発へ・{e}）"], 知らせ
    for f in 行:   # A4 でない答案（横向きは 確かめる が別に印にする）
        if f.get("種類") == "答案" and f.get("元") in ある:
            doc = fitz.open(ある[f["元"]])
            a, b = f["ページ"] if _範囲の形(f.get("ページ"), len(doc)) else (1, len(doc))
            違う = [i + 1 for i in range(a - 1, b) if sorted((round(doc[i].rect.width), round(doc[i].rect.height))) not in ([595, 842], [595, 841], [596, 842])]
            if 違う:
                印.append(f"{f.get('答案ID')}: {'・'.join(map(str, 違う[:5]))} ページ目が A4 の大きさでない（返却PDF は A4・R-02）")
    置き換え = _刷る字の表()
    決まった = {x["字"]: x for x in 表.get("フォントにない字", {}).get("字", [])}
    数, どこ = {}, {}
    for f in 行:
        if f.get("種類") not in ("答案", "解答解説") or f.get("元") not in ある:
            continue
        字たち = f.get("講座名", "")
        if f["種類"] == "解答解説":
            doc = fitz.open(ある[f["元"]])
            a, b = f["ページ"] if _範囲の形(f.get("ページ"), len(doc)) else (1, len(doc))
            層 = "".join(doc[i].get_text() for i in range(a - 1, b))
            if not any(c.isalpha() for c in 層):   # ページ番号だけの層は、字を確かめられない（画像だけの解答解説）
                印.append(f"課題 {f.get('課題ID')} の解答解説: 文字の層がなく、フォントにない字を確かめられない（組版で初めて止まるかもしれない）")
            字たち += 層
        for c in 字たち:
            if c.isspace() or (c in 置き換え and c not in 決まった) or (font.has_glyph(ord(c)) and not font.別の字体(c)):   # 置き換えの表にあっても扱いの決まった字（～）は知らせに出す（説明・講評の書き方があるため・D-096）
                continue
            数[c] = 数.get(c, 0) + 1
            どこ.setdefault(c, set()).add(str(f.get("課題ID") or f.get("元")))
    for c in sorted(数):
        場所 = "・".join(sorted(どこ[c]))
        if font.別の字体(c):   # D-132・D-133・D-182: Zen Maru Gothic になく Inter か Noto Sans JP にある字は別の字体で刷る（本人 2026-11-23・11-27）。印にせず知らせ
            知らせ.append(f"{'発音記号' if 部品の範囲(c) else 'Zen Maru Gothic にない字'}「{c}」U+{ord(c):04X} ×{数[c]}（{場所}）: Zen Maru Gothic にないので、組版がこの字だけ別の字体（{_字体の見せる名(font.別の字体の名(c))}）で刷る（D-133・D-182）")
        elif c in 決まった:
            知らせ.append(f"フォントにない字「{c}」{決まった[c]['コード']} ×{数[c]}（{場所}）: 扱いは決まっている — {決まった[c]['すること']}")
        elif 資料の下書きの扱い(c) and not any(c in f.get("講座名", "") for f in 行):   # 講座名の字は 基準の講座 で止まるので印のまま（D-183）
            知らせ.append(f"フォントにない字 ×{数[c]}（{場所}）: 扱いは決まっている — {資料の下書きの扱い(c)}")
        else:
            印.append(f"フォントにない字{_字の見せ方(c)}U+{ord(c):04X} ×{数[c]}（{場所}・解答解説の文字の層か講座名）: 扱いが決まっていない。問題・答案の字なら組版で止まる。説明・講評に使うなら別の字で書く")
    return 印, 知らせ


def 確かめる(案件: Path, 元: Path, 知らせ: list = None) -> tuple[list, list, dict]:
    """(止める, 印, 受付) を返す。止めるが1つでもあれば受け付けない。知らせ（list）を渡すと形の表の知らせを足す。"""
    global _今の案件
    _今の案件 = Path(案件).name   # 受け付け直すとき、自分の 受領/ を「前」と数えない（D-254）
    止, 印 = [], []
    p = 案件 / "受付.json"
    if not p.exists():
        return ["受付.json がない（一覧 を見て AI が書く）"], [], {}
    try:
        受 = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return [f"受付.json が JSON として読めない: {e}"], [], {}
    行 = 受.get("ファイル")
    if not isinstance(行, list) or not 行:
        return ["受付.json に ファイル の一覧がない"], [], 受
    ある = {str(q.relative_to(元)): q for q in PDFたち(元)}
    書いた = [f.get("元") for f in 行]
    鍵付き = set()
    for x in sorted(set(ある) - set(書いた)):
        止.append(f"{x}: 取得したフォルダにあるのに受付.json にない（使わない物も 種類: 使わない で書く）")
    止 += _範囲の検査(行, ある, 案件, 印)
    sha = {}
    答案ID, 課題_答案, 課題_解答解説 = [], {}, {}
    for f in 行:
        名 = f.get("元")
        どこ = f"{名}"
        if 名 not in ある:
            止.append(f"{どこ}: 取得したフォルダにない")
            continue
        種 = f.get("種類")
        if 種 not in ("答案", "解答解説", "使わない"):
            止.append(f"{どこ}: 種類は 答案・解答解説・使わない のどれか（{種}）")
            continue
        try:
            doc = fitz.open(ある[名])
            ページ数 = len(doc)
        except Exception as e:
            止.append(f"{どこ}: PDF として開けない（{e}）")
            continue
        if doc.needs_pass:   # D-183（想定の表 受付-PDF の暗号）: 開くのにパスワードが要る PDF は中を読めない（前は後の検査で道具が落ちた）
            if 種 != "使わない":
                止.append(f"{どこ}: 開くのにパスワードが要る PDF（中を読めない）→ 本人に取得し直しを頼む（サイトの PDF にパスワードはないはず）")
            鍵付き.add(名)
            continue
        if doc.is_repaired and 種 != "使わない":   # D-183（受付-PDF の壊れ）: 壊れた PDF を道具が直して開いた（終わりが切れたダウンロードなど）
            印.append(f"{どこ}: PDF が壊れていて、道具が直して開いた（{ページ数} ページ）。ダウンロードが途中で切れたかもしれない → ページが欠けていないか受付の終わりに本人に伝える（取り直すと確か）")
        h = SHA(ある[名])
        if f.get("ページ"):
            h = h + str(list(f["ページ"]))   # 分けた物は（元, 範囲）で比べる
            名 = どこ = f"{名} ページ{list(f['ページ'])}"
        if 種 != "使わない":   # 使わない物は比べない（並び順で結果が変わらないように）
            if h in sha:
                止.append(f"{どこ}: {sha[h]} と中身が同じ（同じファイルが2回取得されている。どちらかを 使わない に）")
            sha.setdefault(h, 名)
        if 種 == "使わない":
            if not f.get("理由"):
                止.append(f"{どこ}: 使わない物には 理由 を書く（何のファイルか）")
            continue
        課 = f.get("課題ID", "")
        if not 課題IDの形.match(課):
            止.append(f"{どこ}: 課題ID「{課}」が <教科>_<講座略称>_<回2桁か年度4桁> の形でない（教科は {'・'.join(教科)}）")
        if not f.get("講座名"):
            止.append(f"{どこ}: 講座名（用紙に印刷された講座名と回）を書く")
        if 種 == "答案":
            a = f.get("答案ID", "")
            if not 答案IDの形.match(a):
                止.append(f"{どこ}: 答案ID「{a}」が 答案01 の形でない")
            答案ID.append(a)
            課題_答案.setdefault(課, []).append(a)
            if ページ数 < 1:
                止.append(f"{どこ}: ページがない")
            a, b = (f["ページ"] if _範囲の形(f.get("ページ"), ページ数) else (1, ページ数))
            for i, pg in enumerate(doc):
                if a <= i + 1 <= b and pg.rect.width > pg.rect.height:
                    印.append(f"{どこ}: {i + 1}ページ目が横向き（R-02 は A4 たて。止めずに進め、受付の終わりに伝える・受付の印は警告の一覧に出る・本人に見せる.json には写さない D-095）。"
                             f"中身ごと横に寝ている（字が縦に並ぶ）なら、受付.json のこの答案の行に \"横のページ\": {{\"{i + 2 - a}\": 90 か 270}} を書いて受け付け直す（D-345）")
            逆 = f.get("逆さのページ")
            if 逆 is not None and not (isinstance(逆, list) and 逆 and all(isinstance(k, int) and 1 <= k <= b - a + 1 for k in 逆)
                                      and len(set(逆)) == len(逆)):
                止.append(f"{どこ}: 逆さのページ {逆!r} は、この答案の中で 1〜{b - a + 1} のページ番号の並び（重ならない）にする")
                逆 = None
            横 = f.get("横のページ")   # D-345: 中身ごと横向きのページ（向きの印がない）。{"k": 90 か 270}（時計回りに回す度）
            if 横 is not None and not (isinstance(横, dict) and 横 and all(str(k).isdigit() and 1 <= int(k) <= b - a + 1 and v in (90, 270)
                                                                     and int(k) not in (逆 or []) for k, v in 横.items())):
                止.append(f"{どこ}: 横のページ {横!r} は、この答案の中の 1〜{b - a + 1} のページ番号を鍵に 90 か 270（逆さのページと重ねない）")
            elif 横:
                for k in 横:
                    if doc[a - 1 + int(k) - 1].rotation:
                        止.append(f"{どこ}: 横のページ {k} は PDF の向きの印（/Rotate {doc[a - 1 + int(k) - 1].rotation}）がある（印のあるページは読み取りが向きを直す・開発へ）")
            傾 = f.get("傾きを直すページ")   # D-307
            if 傾 is not None:
                def _度(v):
                    try:
                        return 0 < abs(float(v)) <= 傾きの上限 and not isinstance(v, bool)
                    except (TypeError, ValueError):
                        return False
                if not (isinstance(傾, dict) and 傾 and all(str(k).isdigit() and 1 <= int(k) <= b - a + 1 and _度(v) for k, v in 傾.items())):
                    止.append(f"{どこ}: 傾きを直すページ {傾!r} は、この答案の中の 1〜{b - a + 1} のページ番号を鍵に、度（左回りが正・0 より大きく {傾きの上限:g} 以下）にする")
                else:
                    for k, θ in sorted(傾.items(), key=lambda x: int(x[0])):
                        i = a - 1 + int(k) - 1
                        if int(k) in (逆 or []):
                            止.append(f"{どこ}: 傾きを直すページ と 逆さのページ が同じページ {k}（両方を直す写しは作らない・開発へ）")
                        elif doc[i].rotation:
                            止.append(f"{どこ}: 傾きを直すページ {k} は PDF の向きの印（/Rotate {doc[i].rotation}）があるページ（傾きの写しは作らない・開発へ）")
                        elif (n := 傾きで切れる墨(doc, i, float(θ))) > 切れる墨の下限:
                            印.append(f"{どこ}: 傾きを直すページ {k}（{θ} 度）を回すと、ページの角の外に出る墨が {n} 画素（50dpi）ある。"
                                     "作業/受付/ の絵でそのページの角に字や書き込みがないか見る（あれば写しから切れるので本人に聞く・D-307）")
            if ページの乱れを見る:   # 逆さのページ・順の違うページ（形の表の 用紙-ページの乱れ・D-128）
                印 += ページの乱れ(どこ, doc, ページ番号(ある[f["元"]], 案件), a, b, set(逆 or []))
            if 別の答案のページを止める:   # D-344（本人 2026-12-12「お知らせを・予備校に連絡」・D-343）
                x = 別の答案のページ(どこ, ページ番号(ある[f["元"]], 案件), a, b)
                if x and not str(f.get("別の答案ではない", "")).strip():
                    止.append(x)
                elif x:
                    印.append(x.split("→")[0] + f"→ 受付.json の 別の答案ではない（{f['別の答案ではない']}）で進めた")
        else:
            if f.get("答案ID"):
                止.append(f"{どこ}: 解答解説に答案ID は付けない")
            if f.get("逆さのページ"):
                止.append(f"{どこ}: 逆さのページ は答案の行だけ（解答解説の逆さは開発へ）")
            if f.get("傾きを直すページ"):
                止.append(f"{どこ}: 傾きを直すページ は答案の行だけ（解答解説の傾きは開発へ）")
            if 課 in 課題_解答解説:
                止.append(f"{どこ}: 課題 {課} の解答解説が2つある（{課題_解答解説[課]}）。同じ物を2回取ったなら片方を 使わない に。違う回が混ざったなら講座名を見直す")
            課題_解答解説[課] = 名
    for x in sorted({x for x in 答案ID if 答案ID.count(x) > 1}):
        止.append(f"答案ID {x} が2つの答案に付いている")
    答案の行 = [f for f in 行 if f.get("種類") == "答案" and 答案IDの形.match(str(f.get("答案ID", "")))]
    if 答案IDの順を見る and 答案の行 and len({f["答案ID"] for f in 答案の行}) == len(答案の行):
        順 = sorted(答案の行, key=lambda f: (str(f.get("課題ID", "")), str(f.get("元", "")), (f.get("ページ") or [0])[0]))
        違う = [(f, f"答案{k:02d}") for k, f in enumerate(順, 1) if f["答案ID"] != f"答案{k:02d}"]
        if 違う:   # D-393（通し 1214）: 手順書 01 の 3 の付け方を道具が見ていなかった（確認の順の番号が飛ぶだけなので印）
            印.append("答案ID の付け方が「課題ID の順 → 取得したフォルダのファイル名の順・答案01 から通し」でない（手順書 01 の 3・止めない。受け付ける前なら付け直す。確認の順の番号が飛ぶだけ）: "
                      + "・".join(f"{f.get('元')}{'（' + str(f['ページ'][0]) + 'ページから）' if f.get('ページ') else ''} → {e}" for f, e in 違う))
    for 課 in sorted(課題_答案):
        if 課 not in 課題_解答解説:
            止.append(f"課題 {課}: 答案はあるのに解答解説がない（採点できない。本人に取得を頼む）")
    for 課 in sorted(set(課題_解答解説) - set(課題_答案)):
        印.append(f"課題 {課}: 解答解説だけで答案がない（止めずに進め、取り違えでないか受付の終わりに伝える・受付の印は警告の一覧に出る・本人に見せる.json には写さない D-095）")
    # 講座名は印刷のとおりに写す。答案の用紙（「…先生（第5回）」）と解答解説の題（「…先生 第5回 問題」）で書き方が違うので、
    # 「第N回 より前（空白・末尾の括弧を落とす）」と「N」だけで比べる（D-067）
    講座名 = {}
    for f in 行:
        if f.get("種類") in ("答案", "解答解説") and f.get("課題ID"):
            講座名.setdefault(f["課題ID"], {}).setdefault(講座の鍵(f.get("講座名", "")), set()).add(f.get("講座名", ""))
            回たち = [int(x) for x in re.findall(r"第(\d+)回", re.sub(r"\s+", "", unicodedata.normalize("NFKC", f.get("講座名", ""))))]
            末尾 = f["課題ID"].rsplit("_", 1)[-1]
            if len(末尾) == 4 and not 回たち and 過去問の年度も回:   # 過去問の年度（D-199）: 用紙・題の年度と課題ID の年度を比べる
                回たち = [int(x) for x in re.findall(r"(?<!\d)(20\d\d)(?!\d)", re.sub(r"\s+", "", unicodedata.normalize("NFKC", f.get("講座名", ""))))]
            if 回たち and 末尾.isdigit() and int(末尾) not in 回たち:   # 止めるのは、名前の中のどの 第N回 も課題ID の回と合わないときだけ（講座名そのものに「第2回…」を含む講座で誤って止めない。読めない形は下の印）
                止.append(f"{f.get('元')}: 講座名の回（{'・'.join((f'{x}年度' if len(末尾) == 4 else f'第{x}回') for x in 回たち)}）が課題ID {f['課題ID']} の回と違う（違う回が混ざっていないか見直す）")
    for 課, 鍵 in sorted(講座名.items()):
        if len(鍵) > 1:
            印.append(f"課題 {課}: 講座名が揃っていない {sorted(x for s in 鍵.values() for x in s)}（同じ講座・同じ回か見直す）")
    名から = {}
    for f in 行:
        if f.get("種類") in ("答案", "解答解説") and f.get("講座名"):
            名から.setdefault(講座の鍵(f["講座名"]), {}).setdefault(f.get("課題ID"), f["講座名"])
    for k, s in sorted(名から.items(), key=lambda x: str(x[0])):
        if len(s) > 1:
            止.append(f"講座名「{'／'.join(sorted(set(s.values())))}」に課題ID が2つ {sorted(s)}（同じ講座・同じ回は同じ課題ID）")
    # 前に受け付けた物と食い違わないか（上書きしない）
    前 = 案件 / "案件.json"
    if 前.exists():
        old = {x["受領"]: (x.get("元のSHA256", x["SHA256"]), list(x.get("ページ") or [])) for x in json.loads(前.read_text(encoding="utf-8"))["ファイル"] if x.get("受領")}
        for f in 行:
            if f.get("元") in ある and f.get("種類") in ("答案", "解答解説"):
                dest = 受領の名前(f)
                if dest in old and old[dest] != (SHA(ある[f["元"]]), list(f.get("ページ") or [])):
                    止.append(f"{f['元']}: {dest} はもう別の中身で受け付けてある（ページの範囲の違いも含む）（上書きしない。本人に聞く）")
    止 += 講座の鍵と形の表([f for f in 行 if f.get("元") in ある])   # D-382
    try:   # 初めての形の知らせ（止めない・A-12・D-095）。照らしが落ちても、上の止め（開けない PDF・課題ID の形など）を隠さない
        形印, 形知 = 形の表と照らす(行, {k: v for k, v in ある.items() if k not in 鍵付き})   # パスワードの要る PDF は照らさない（止めてある・D-183）
    except Exception as e:
        形印, 形知 = [f"初めての形を確かめられなかった（{type(e).__name__}: {str(e)[:100]}。上の止めを直してもう一度。直らなければ開発へ）"], []
    印 += 形印
    if 知らせ is not None:
        知らせ += 形知
    return 止, 印, 受


def _範囲の形(r, n) -> bool:
    return (isinstance(r, list) and len(r) == 2 and all(isinstance(x, int) for x in r) and 1 <= r[0] <= r[1] <= n)


def _範囲の検査(行: list, ある: dict, 案件: Path, 印: list) -> list:
    """同じ PDF を分けて書いたときの検査と、つながった PDF の書き忘れ。止める文の一覧を返す（印は 印 に足す）。"""
    止 = []
    組 = {}
    for f in 行:
        if f.get("元") in ある:
            組.setdefault(f["元"], []).append(f)
    for 名, fs in sorted(組.items()):
        try:
            _d = fitz.open(ある[名])
            if _d.needs_pass:
                continue   # パスワードの要る PDF は後で止める（D-183）
            n = len(_d)
        except Exception:
            continue   # 開けないことは後で止める
        付けた = [f for f in fs if "ページ" in f]
        番号 = ページ番号(ある[名], 案件)
        範囲 = 切れ目(番号)
        if not 付けた:
            if len(fs) > 1:
                止.append(f"{名}: 受付.json に2回ある（つながった PDF を分けるなら、どの行にも ページ を付ける）")
            elif fs[0].get("種類") != "使わない":
                if 範囲 and len(範囲) > 1:
                    止.append(f"{名}: {len(範囲)} 講座がつながっている（下のページ番号 {', '.join(f'[{a}, {b}]' for a, b in 範囲)}）。範囲ごとに1行ずつ書き ページ を付ける")
                elif 範囲 is None and not つながりの証拠(番号) and fs[0].get("種類") == "解答解説" and len(番号) > 1:
                    印.append(f"{名}: 下のページ番号が読み切れず（{sum(x is None for x in 番号)}/{len(番号)} ページ）、複数の講座がつながっていないか確かめられない（本人に伝える）")
                elif 範囲 is None and つながりの証拠(番号):
                    止.append(f"{名}: 1ページ目が 1/{番号[0][1]} なのに {n} ページあり、{番号[0][1] + 1} ページ目が 1/… から始まる（つながった PDF らしいが切れ目を読み切れない）。本人に1講座ずつ取り直してもらう")
            continue
        if len(付けた) != len(fs):
            止.append(f"{名}: ページ を付けた行と付けない行が混ざっている（分けるならどの行にも付ける）")
            continue
        rs = []
        for f in fs:
            r = f.get("ページ")
            if not _範囲の形(r, n):
                止.append(f"{名}: ページ {r} が [最初, 最後]（1〜{n}）の形でない")
                continue
            rs.append((r[0], r[1], f))
        if len(rs) != len(fs):
            continue
        rs.sort(key=lambda x: x[0])
        続き = 1
        for a, b, f in rs:
            if a < 続き:
                止.append(f"{名}: ページ [{a}, {b}] がほかの行の範囲と重なる")
            elif a > 続き:
                止.append(f"{名}: {続き}〜{a - 1} ページがどの行にも入っていない（要らないなら 種類: 使わない で ページ を付ける）")
            続き = max(続き, b + 1)
        if 続き <= n:
            止.append(f"{名}: {続き}〜{n} ページがどの行にも入っていない（要らないなら 種類: 使わない で ページ を付ける）")
        if 範囲 is None:
            印.append(f"{名}: 下のページ番号が読み切れず、分けた範囲が講座の切れ目と合うか確かめられない（本人に伝える）")
            continue
        切 = {a: b for a, b in 範囲}
        for a, b, f in rs:
            if 切.get(a) == b:
                continue
            if a in 切 and b in 切.values():   # 切れ目で始まり切れ目で終わる（講座いくつ分か）
                if f.get("種類") != "使わない":   # 1講座の中で番号が振り直される PDF の逃げ道（誤って止めると案件の会話は詰む）
                    印.append(f"{名}: ページ [{a}, {b}] は下のページ番号では {sum(1 for x in 切 if a <= x <= b)} つに分かれる。範囲ごとの上の画像が同じ講座・同じ回か本人に伝える")
                continue
            止.append(f"{名}: ページ [{a}, {b}] が講座の切れ目（{', '.join(f'[{x}, {y}]' for x, y in 範囲)}）と合わない")
    return 止


def _範囲と同じ(dest: Path, src: Path, r) -> bool:
    """分けて写した物が、元の範囲とページ数・ページごとの文字・粗い画像で同じか（書き出しのバイトは比べない）。"""
    A, B = fitz.open(dest), fitz.open(src)
    if len(A) != r[1] - r[0] + 1:
        return False
    for i in range(len(A)):
        p, q = A[i], B[r[0] - 1 + i]
        if p.get_text() != q.get_text() or p.get_pixmap(dpi=30).samples != q.get_pixmap(dpi=30).samples:
            return False
    return True


def 受領の名前(f: dict) -> str:
    return f"受領/{f['答案ID']}.pdf" if f["種類"] == "答案" else f"受領/解答解説_{f['課題ID']}.pdf"


# ---------- 受け付ける ----------
def 受け付ける(案件: Path, 元: Path) -> int:
    知らせ = []
    止, 印, 受 = 確かめる(案件, 元, 知らせ)
    表示(止, 印, 知らせ)
    if 止:
        print("受け付けない（受付.json を直して もう一度）")
        return 1
    (案件 / "受領").mkdir(parents=True, exist_ok=True)
    記録 = []
    for f in 受["ファイル"]:
        src = 元 / f["元"]
        h = SHA(src)
        r = f.get("ページ")
        x = {"元": f["元"], "種類": f["種類"], "元のSHA256": h, "SHA256": h,
             "ページ数": (r[1] - r[0] + 1) if r else len(fitz.open(src))}
        if r:
            x["ページ"] = list(r)
        if f["種類"] == "使わない":
            x["理由"] = f["理由"]
            del x["SHA256"]
            記録.append(x)
            continue
        dest = 案件 / 受領の名前(f)
        if dest.exists():
            # 分けた物は書き出しのバイトが毎回同じとは限らないので作り直さない（元と範囲は 確かめる が 案件.json と照らした）
            if not r and SHA(dest) != h:
                print(f"止める: {dest} が別の中身（上書きしない）")
                return 1
            if r and not _範囲と同じ(dest, src, r):
                print(f"止める: {dest} が {f['元']} の ページ{list(r)} と違う（前に別の範囲で写した残り。上書きしない。本人に聞く）")
                return 1
        else:
            tmp = dest.with_suffix(".pdf.tmp")
            if r:
                d = fitz.open()
                d.insert_pdf(fitz.open(src), from_page=r[0] - 1, to_page=r[1] - 1)
                d.save(tmp)
            else:
                shutil.copyfile(src, tmp)
            os.replace(tmp, dest)
            dest.chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)   # 読み取り専用（原本を上書きしない）
        x["SHA256"] = SHA(dest)   # 受領/ に置いた物の SHA（原本のSHA256.txt・手順書 02 の A-1 と同じ）
        x.update({"受領": 受領の名前(f), "課題ID": f["課題ID"], "講座名": f["講座名"]})
        if f["種類"] == "答案":
            x["答案ID"] = f["答案ID"]
            (案件 / "答案" / f["答案ID"]).mkdir(parents=True, exist_ok=True)
            逆 = sorted(f.get("逆さのページ") or []) if 逆さを直す else []
            傾 = {str(k): v for k, v in (f.get("傾きを直すページ") or {}).items()} if 傾きを直す else {}
            横 = {str(k): int(v) for k, v in (f.get("横のページ") or {}).items()} if 横を直す else {}
            if 逆 or 傾 or 横:   # D-280: 向きを直した写し（受領/ の原本はそのまま）・D-307: 傾きを直したページも・D-345: 横のページも
                b = 写しの中身(dest, 逆, 傾 or None, 横 or None)
                先 = 案件 / 写しの所 / f"{f['答案ID']}.pdf"
                先.parent.mkdir(exist_ok=True)
                if 先.exists() and SHA(先) != hashlib.sha256(b).hexdigest():
                    print(f"止める: {先} が別の中身（上書きしない。古い写しなら消して もう一度）")
                    return 1
                if not 先.exists():
                    先.write_bytes(b)
                    先.chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
                x["読む写し"] = {"ファイル": f"{写しの所}/{f['答案ID']}.pdf", "SHA256": hashlib.sha256(b).hexdigest(),
                               "回したページ": 逆, **({"傾きを直すページ": 傾} if 傾 else {}), **({"横に回したページ": 横} if 横 else {})}
        (案件 / "課題" / f["課題ID"]).mkdir(parents=True, exist_ok=True)
        記録.append(x)
    課題 = sorted({x["課題ID"] for x in 記録 if x.get("課題ID")})
    案 = {"説明": "受付の記録（プログラムだけが書く）。元のファイル名と答案ID の対応は提出のときに使う。案件の外へ出さない",
         "道具": 道具の版(), "受付.json": SHA(案件 / "受付.json"),
         "受付の印": 印,   # 警告の一覧を作る.py が最後にもう一度出す（AI は本人に見せる.json に写さない・D-095）
         "確認の順": [f"{c}: " + "・".join(sorted(x["答案ID"] for x in 記録 if x.get("課題ID") == c and x["種類"] == "答案")) + " → 解答解説"
                    for c in 課題],
         "ファイル": 記録}
    (案件 / "案件.json").write_text(json.dumps(案, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"この案件の版: {版.案件に付ける(案件)}（案件/<今回>/版.json・D-408）")
    行 = [f"{x['SHA256']}  {x['受領']}" for x in sorted(記録, key=lambda x: x.get("受領", "")) if x.get("受領")]
    (案件 / "原本のSHA256.txt").write_text("\n".join(行) + "\n", encoding="utf-8")
    n答 = sum(x["種類"] == "答案" for x in 記録)
    print(f"受け付けた: 課題 {len(課題)}・答案 {n答}・解答解説 {sum(x['種類'] == '解答解説' for x in 記録)}・使わない {sum(x['種類'] == '使わない' for x in 記録)}")
    for s in 案["確認の順"]:
        print(f"  確認の順 {s}")
    return 0


def 表示(止, 印, 知らせ=()):
    for x in 止:
        print(f"  止める: {x}")
    for x in 印:
        print(f"  印: {x}")
    print(f"検査: 止める {len(止)}・印 {len(印)}")
    if 知らせ or 印:
        print("受付の終わりに本人へ伝える（印は止めない。初めての形は受付の日に間に合うかを決める・形の表 D-095）:")
        for x in 印:
            print(f"  ・印: {x}")
        for x in 知らせ:
            print(f"  ・知らせ: {x}")


# ---------- 試す ----------
def _つなぐ(出: Path, *元たち: Path):
    d = fitz.open()
    for q in 元たち:
        d.insert_pdf(fitz.open(q))
    出.parent.mkdir(parents=True, exist_ok=True)
    d.save(出)


def _作り話のPDF(p: Path, 題: str, ページ=2, 横=False, 番号=True):
    doc = fitz.open()
    for i in range(ページ):
        pg = doc.new_page(width=842 if 横 else 595, height=595 if 横 else 842)
        pg.insert_text((60, 60), 題, fontsize=12, fontname="helv")
        if 番号 is not False:   # 下の帯に k/N（サイトの PDF と同じ所）。番号=False で刷らない、リストで好きな番号
            k = 番号[i] if isinstance(番号, list) else f"{i + 1}/{ページ}"
            if k:
                pg.insert_text((280, pg.rect.height - 20), k, fontsize=10, fontname="helv")
    p.parent.mkdir(parents=True, exist_ok=True)
    doc.save(p)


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
        元 = R / "取得"
        _作り話のPDF(元 / "答案_10000001.pdf", "Sakubun Eigo A dai3kai answer 1")
        _作り話のPDF(元 / "答案_10000002.pdf", "Sakubun Eigo A dai3kai answer 2")
        _作り話のPDF(元 / "sub" / "答案_10000003.pdf", "Sakubun Eigo B dai1kai answer 3")
        _作り話のPDF(元 / "模範解答_A3.pdf", "Sakubun Eigo A dai3kai kaito", 4)
        _作り話のPDF(元 / "模範解答_B1.pdf", "Sakubun Eigo B dai1kai kaito", 3)
        _作り話のPDF(元 / "前の返却.pdf", "old return pdf")
        案件 = R / "案件"
        案件.mkdir()
        受 = {"ファイル": [
            {"元": "答案_10000001.pdf", "種類": "答案", "課題ID": "英語_作り話A_03", "答案ID": "答案01", "講座名": "作り話英語A（第3回）"},
            {"元": "答案_10000002.pdf", "種類": "答案", "課題ID": "英語_作り話A_03", "答案ID": "答案02", "講座名": "作り話英語A（第3回）"},
            {"元": "sub/答案_10000003.pdf", "種類": "答案", "課題ID": "英語_作り話B_01", "答案ID": "答案03", "講座名": "作り話英語B（第1回）"},
            {"元": "模範解答_A3.pdf", "種類": "解答解説", "課題ID": "英語_作り話A_03", "講座名": "作り話英語A（第3回）"},
            {"元": "模範解答_B1.pdf", "種類": "解答解説", "課題ID": "英語_作り話B_01", "講座名": "作り話英語B（第1回）"},
            {"元": "前の返却.pdf", "種類": "使わない", "理由": "前の運用の返却PDF"}]}
        (案件 / "受付.json").write_text(json.dumps(受, ensure_ascii=False), encoding="utf-8")
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()):
            一覧(案件, 元)
            r = 受け付ける(案件, 元)
        案 = json.loads((案件 / "案件.json").read_text(encoding="utf-8")) if r == 0 else {}
        当 = (r == 0 and (案件 / "受領" / "答案03.pdf").exists() and (案件 / "受領" / "解答解説_英語_作り話B_01.pdf").exists()
             and not (案件 / "受領" / "前の返却.pdf").exists() and (案件 / "答案" / "答案02").is_dir()
             and (案件 / "課題" / "英語_作り話A_03").is_dir() and len(list((案件 / "作業" / "受付").glob("*.png"))) == 6
             and 案.get("確認の順") == ["英語_作り話A_03: 答案01・答案02 → 解答解説", "英語_作り話B_01: 答案03 → 解答解説"])
        ok &= 当
        print(f"{'○' if 当 else '×'} 作り話（課題2つ・答案3枚・解答解説2つ・使わない1つ）が受け付けられ、使わない物は 受領/ に入らない")
        m = (案件 / "受領" / "答案01.pdf").stat().st_mode
        当 = not (m & stat.S_IWUSR)
        ok &= 当
        print(f"{'○' if 当 else '×'} 受領/ の原本は読み取り専用")
        原 = (案件 / "原本のSHA256.txt").read_text(encoding="utf-8").split("\n")
        当 = len([x for x in 原 if x]) == 5 and all(SHA(案件 / x.split("  ")[1]) == x.split("  ")[0] for x in 原 if x)
        ok &= 当
        print(f"{'○' if 当 else '×'} 原本のSHA256.txt が受領/ の5つと合う（手順書 02 の A-1 が使う）")
        with contextlib.redirect_stdout(io.StringIO()):
            r = 受け付ける(案件, 元)
        当 = r == 0
        ok &= 当
        print(f"{'○' if 当 else '×'} 同じ中身でもう一度流しても通る（何も変えない）")

        def 仕込み(名, 狙い, 変える, 止めない=False):
            nonlocal ok
            d = json.loads(json.dumps(受))
            変える(d)
            (案件 / "受付.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            止, 印, _ = 確かめる(案件, 元)
            文 = " / ".join(止 + 印)
            当 = (狙い in " / ".join(印) and not 止) if 止めない else (狙い in " / ".join(止))
            ok &= 当
            print(f"  {'○' if 当 else '×'} {名}: 狙い「{狙い}」・出た {文[:150] or '止まらない'}")

        print("仕込み:")
        仕込み("1つ書き忘れた", "受付.json にない", lambda d: d["ファイル"].pop(5))
        仕込み("答案ID が重なる", "答案ID 答案01 が2つ", lambda d: d["ファイル"][1].update(答案ID="答案01"))
        global 答案IDの順を見る
        for 旗 in (True, False):   # D-393: 課題ID の順でない答案ID は印（付け直し方を言う）。直しを外すと出ない
            答案IDの順を見る = 旗
            try:
                d = json.loads(json.dumps(受))
                d["ファイル"][0].update(答案ID="答案03"); d["ファイル"][2].update(答案ID="答案01")
                (案件 / "受付.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
                止, 印, _ = 確かめる(案件, 元)
                出た = any("答案ID の付け方" in x and "sub/答案_10000003.pdf → 答案03" in x for x in 印) and not any("答案ID の付け方" in x for x in 止)
                当 = 出た == 旗
                ok &= 当
                print(f"  {'○' if 当 else '×'} {'答案ID を課題ID の順でなく付けた → 付け直し方の印' if 旗 else '（直しを外すと）答案ID の付け方の印が出ない'}（D-393）")
            finally:
                答案IDの順を見る = True
        仕込み("課題ID の形が違う", "の形でない", lambda d: d["ファイル"][0].update(課題ID="英語_作り話A_3"))
        仕込み("解答解説のない課題", "解答解説がない", lambda d: d["ファイル"][4].update(種類="使わない", 理由="x"))
        仕込み("同じ講座名に課題ID が2つ", "課題ID が2つ", lambda d: d["ファイル"][1].update(課題ID="英語_作り話A_04"))
        仕込み("使わない物に理由がない", "理由 を書く", lambda d: d["ファイル"][5].pop("理由"))
        # 講座名（D-067）: 解答解説の題の形（「… 第3回 問題」）は答案の用紙の形（「…（第3回）」）と同じとみなす
        仕込み("解答解説の講座名を題の形のまま写した（止めない・印も出ない）", "", lambda d: d["ファイル"][3].update(講座名="作り話英語A 第3回 問題"), 止めない=True)
        仕込み("講座名の回が課題ID と違う", "の回と違う", lambda d: d["ファイル"][3].update(講座名="作り話英語A 第4回 問題"))
        仕込み("講座名そのものに「第2回」を含む（回の止めをしない）", "", lambda d: [d["ファイル"][k].update(講座名=n) for k, n in
               ((0, "第2回作り話英語A（第3回）"), (1, "第2回作り話英語A（第3回）"), (3, "第2回作り話英語A 第3回 問題"))], 止めない=True)
        仕込み("講座名に回が読めない（止めずに印）", "講座名が揃っていない", lambda d: d["ファイル"][3].update(講座名="作り話英語A 問題"), 止めない=True)
        # 過去問の年度（D-199）: 課題ID の末尾は年度4桁・答案「…英語 2023」と題「大学別 過去問添削講座 … 2023 問題」は同じ講座・同じ回
        年度 = lambda d, 名答, 名題, 課="英語_作り話A_2023": [d["ファイル"][k].update(課題ID=課, 講座名=n) for k, n in ((0, 名答), (1, 名答), (3, 名題))]
        仕込み("過去問の年度4桁の課題ID と年度の講座名（止めない・揃っていないの印も出ない）", "",
               lambda d: 年度(d, "作り話大学 英語 2023", "大学別 過去問添削講座 作り話大学 英語 2023 問題"), 止めない=True)
        for 直し in (True, False):   # 直しを外すと（年度を回と見ない）答案と題の講座名が揃っていないの印が出る
            global 過去問の年度も回
            過去問の年度も回 = 直し
            d = json.loads(json.dumps(受))
            年度(d, "作り話大学 英語 2023", "大学別 過去問添削講座 作り話大学 英語 2023 問題")
            (案件 / "受付.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            止, 印, _ = 確かめる(案件, 元)
            揃わない = any("講座名が揃っていない" in x for x in 印)
            当 = (not 揃わない and not 止) if 直し else 揃わない
            ok &= 当
            print(f"  {'○' if 当 else '×'} 過去問の年度を回と見る（D-199）{'' if 直し else 'の直しを外すと印が出る'}: 揃っていないの印 {'あり' if 揃わない else 'なし'}・止め {len(止)}")
        過去問の年度も回 = True
        仕込み("過去問の講座名の年度が課題ID の年度と違う", "の回と違う",
               lambda d: 年度(d, "作り話大学 英語 2023", "大学別 過去問添削講座 作り話大学 英語 2024 問題"))
        仕込み("年度でも3桁や5桁の課題ID は止める", "の形でない", lambda d: 年度(d, "作り話大学 英語 2023", "作り話大学 英語 2023", 課="英語_作り話A_202"))
        仕込み("題の形でも、同じ講座・同じ回に課題ID が2つなら止める", "課題ID が2つ",
               lambda d: (d["ファイル"][3].update(講座名="作り話英語A 第3回 問題"), d["ファイル"][1].update(課題ID="英語_作り話A_04", 講座名="作り話英語A（第3回）")))
        仕込み("取得したフォルダにない名前", "取得したフォルダにない", lambda d: d["ファイル"][0].update(元="ない.pdf"))
        仕込み("答案ID の付け替え（受け付けた後に 答案01 と 答案02 を入れかえた）", "別の中身で受け付けてある",
               lambda d: (d["ファイル"][0].update(答案ID="答案02"), d["ファイル"][1].update(答案ID="答案01")))
        _作り話のPDF(元 / "答案_10000004.pdf", "Sakubun Eigo B dai1kai kaito", 3)   # 解答解説と同じ中身
        shutil.copyfile(元 / "模範解答_B1.pdf", 元 / "答案_10000004.pdf")
        仕込み("同じファイルが2回", "中身が同じ", lambda d: d["ファイル"].append(
            {"元": "答案_10000004.pdf", "種類": "答案", "課題ID": "英語_作り話B_01", "答案ID": "答案04", "講座名": "作り話英語B（第1回）"}))
        仕込み("同じファイルの2つ目を先に 使わない にした（止めない）", "", lambda d: d["ファイル"].insert(0,
            {"元": "答案_10000004.pdf", "種類": "使わない", "理由": "同じファイルの2つ目"}), 止めない=True)
        (元 / "答案_10000004.pdf").unlink()
        _作り話のPDF(元 / "答案_10000005.pdf", "Sakubun Eigo C dai2kai kaito", 2, 横=True)
        仕込み("解答解説だけで答案がない（印・止めない）", "解答解説だけで答案がない", lambda d: d["ファイル"].append(
            {"元": "答案_10000005.pdf", "種類": "解答解説", "課題ID": "英語_作り話C_02", "講座名": "作り話英語C（第2回）"}), 止めない=True)
        # ページの乱れ（D-128）: 2ページ目を逆さにした答案・順の違う答案は印。直しを外すと出ない
        global ページの乱れを見る, ページの欠けを見る
        逆 = fitz.open(元 / "答案_10000001.pdf"); 逆[1].set_rotation(180); 逆.save(元 / "答案_10000006.pdf"); 逆.close()
        r6 = fitz.open(元 / "答案_10000006.pdf")   # set_rotation は表示の向きだけなので、画像にして逆さの原本を作る
        o = fitz.open()
        for i, pg in enumerate(r6):   # 1ページ目も逆さ（「1/2」は逆さにすると同じ形に読めない・「2/2」だけの試しでは回したか分からない）
            q = o.new_page(width=595, height=842); q.insert_image(q.rect, pixmap=pg.get_pixmap(dpi=150), rotate=180 if i == 0 else 0)
        o.save(元 / "答案_10000007.pdf"); r6.close(); (元 / "答案_10000006.pdf").unlink()
        _作り話のPDF(元 / "答案_10000008.pdf", "Sakubun Eigo A dai3kai answer 8", 2, 番号=["2/2", "1/2"])
        足す = lambda d: d["ファイル"].extend([{"元": "答案_10000005.pdf", "種類": "使わない", "理由": "前の仕込みの残り"}, {"元": "答案_10000007.pdf", "種類": "答案", "課題ID": "英語_作り話A_03", "答案ID": "答案07", "講座名": "作り話英語A（第3回）"},
                                              {"元": "答案_10000008.pdf", "種類": "答案", "課題ID": "英語_作り話A_03", "答案ID": "答案08", "講座名": "作り話英語A（第3回）"}])
        仕込み("2ページ目が逆さの答案（印・止めない・D-128）", "2ページ目が逆さ", 足す, 止めない=True)
        仕込み("1ページ目（1/2）が逆さの答案（印・止めない・D-128）", "1ページ目が逆さ（上下が反対）らしい（ページの上の端に逆さの「1/2」", 足す, 止めない=True)
        仕込み("下のページ番号の順が違う答案（印・止めない・D-128）", "順が違う", 足す, 止めない=True)
        ページの乱れを見る = False
        d = json.loads(json.dumps(受)); 足す(d); (案件 / "受付.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        外す = 確かめる(案件, 元)[1]
        ページの乱れを見る = True
        当 = not any("逆さ" in x or "順が違う" in x for x in 外す)
        ok &= 当
        print(f"  {'○' if 当 else '×'} 直しを外すと逆さ・順の違いの印が出ない（D-128）")
        # D-344: 別の生徒（別の回）のページが混ざる → 分母が違う・同じ番号が2回 は止め。読み違いと確かめたら 別の答案ではない で印に。旗を外すと止まらない
        global 別の答案のページを止める
        _作り話のPDF(元 / "答案_10000009.pdf", "Sakubun Eigo A dai3kai answer 9", 3, 番号=["1/3", "2/5", "3/3"])
        混 = lambda 行: (lambda d: d["ファイル"].append(dict({"元": "答案_10000009.pdf", "種類": "答案", "課題ID": "英語_作り話A_03",
                                                           "答案ID": "答案09", "講座名": "作り話英語A（第3回）"}, **行)))
        仕込み("下の番号の分母が違うページが混ざる答案（止め・D-344）", "分母が違う（/3・/5）", 混({}))
        仕込み("読み違いと確かめて 別の答案ではない を書いた（印・止めない・D-344）", "別の答案ではない（見出しは同じ生徒ID）で進めた",
               lambda d: (足す(d), 混({"別の答案ではない": "見出しは同じ生徒ID"})(d)), 止めない=True)
        別の答案のページを止める = False
        d = json.loads(json.dumps(受)); 混({})(d); (案件 / "受付.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        外す = 確かめる(案件, 元)[0]
        別の答案のページを止める = True
        当 = not any("混ざっているらしい" in x for x in 外す)
        ok &= 当
        print(f"  {'○' if 当 else '×'} 直しを外すと別の答案のページで止まらない（D-344）")
        (元 / "答案_10000009.pdf").unlink()
        # D-345: 中身ごと横向きのページ（向きの印なし）→ 横のページ で /Rotate を足した写し。値の誤りは止め
        _作り話のPDF(元 / "答案_10000011.pdf", "Sakubun Eigo A dai3kai answer 11", 2, 横=True)
        横行 = lambda 値: (lambda d: (足す(d), d["ファイル"].append({"元": "答案_10000011.pdf", "種類": "答案", "課題ID": "英語_作り話A_03",
                                                              "答案ID": "答案11", "講座名": "作り話英語A（第3回）", **({"横のページ": 値} if 値 is not None else {})})))
        仕込み("横のページ の値が 90・270 でない（止め・D-345）", "横のページ", 横行({"1": 45}))
        仕込み("横向きのページの印が 横のページ を案内する（印・D-345）", "\"横のページ\"", 横行(None), 止めない=True)
        b0 = 写しの中身(元 / "答案_10000011.pdf", [], None, {"1": 270})
        d0 = fitz.open(stream=b0, filetype="pdf")
        当 = d0[0].rotation == 270 and d0[1].rotation == 0 and d0[0].rect.height > d0[0].rect.width \
            and 写しの中身(元 / "答案_10000011.pdf", [], None, {"1": 270}) == b0 and 写しの中身(元 / "答案_10000011.pdf", []) != b0
        ok &= 当
        print(f"  {'○' if 当 else '×'} 横のページ の写しは そのページだけ /Rotate 270 でたて・何回作っても同じバイト（D-345）")
        (元 / "答案_10000011.pdf").unlink()
        # D-292（B1 案1）: 下の番号も逆さの番号もない答案の2ページ目を絵ごと逆さに → 字の並びの向きで印「字が右から左へ並ぶ」。旗を外すと出ない
        global 字の向きも見る
        if 文字認識がある():
            文 = ["The old farmer walked to the market every morning with his dog.", "He sold fresh honey and talked with many friendly people there.",
                  "In the evening he wrote about the weather in a small notebook.", "His grandson later read the notebook and learned about the village."]
            d9 = fitz.open()
            for 頁 in range(2):
                q = d9.new_page(width=595, height=842)
                for j, s in enumerate(文):
                    q.insert_text((60, 120 + 40 * j), s, fontsize=14, fontname="helv")
            d9.save(R / "向き.pdf"); src = fitz.open(R / "向き.pdf"); o = fitz.open()
            for 頁, pg in enumerate(src):
                q = o.new_page(width=595, height=842); q.insert_image(q.rect, pixmap=pg.get_pixmap(dpi=150), rotate=180 if 頁 == 1 else 0)
            o.save(元 / "答案_10000009.pdf"); src.close(); o.close()
            向き足す = lambda d: (足す(d), d["ファイル"].append({"元": "答案_10000009.pdf", "種類": "答案", "課題ID": "英語_作り話A_03", "答案ID": "答案09", "講座名": "作り話英語A（第3回）"}))
            仕込み("番号のない答案の2ページ目が逆さ（字の並びの向き・印・止めない・D-292）", "2ページ目が逆さ（上下が反対）らしい（下の番号は読めないが、字が右から左へ並ぶ", 向き足す, 止めない=True)
            d = json.loads(json.dumps(受)); 向き足す(d); (案件 / "受付.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            入れ = 確かめる(案件, 元)[1]
            字の向きも見る = False
            try:
                外す = 確かめる(案件, 元)[1]
            finally:
                字の向きも見る = True
            当 = not any("右から左へ" in x for x in 外す) and not any("1ページ目" in x and ("右から左へ" in x or "向きを確かめられない" in x) for x in 入れ)
            ok &= 当
            print(f"  {'○' if 当 else '×'} 直しを外すと字の並びの向きの印が出ない・正立の1ページ目には出ない（D-292）")
            (元 / "答案_10000009.pdf").unlink()   # 後の仕込みの受付.json に載らないので消す
        # D-280: 受付.json に 逆さのページ を書けば、印は「直して進む」に変わり、受け付ける が向きを直した写しと 読む写し を作る
        逆さ = lambda ps: (lambda d: (足す(d), d["ファイル"][-2].update({"逆さのページ": ps})))
        仕込み("逆さのページを書いた答案（印は直して進む・止めない・D-280）", "1ページ目が逆さ（上下が反対）だった", 逆さ([1]), 止めない=True)
        仕込み("逆さのページが答案のページ数の外（止める・D-280）", "逆さのページ [3]", 逆さ([3]))
        global 逆さを直す
        for 直し in (True, False):
            逆さを直す = 直し
            with tempfile.TemporaryDirectory() as t2:
                写 = Path(t2) / 案件.name
                shutil.copytree(案件, 写)
                for f in 写.rglob("*"):
                    if f.is_file():
                        f.chmod(0o644)
                d = json.loads(json.dumps(受)); 逆さ([1])(d)
                (写 / "受付.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
                with contextlib.redirect_stdout(io.StringIO()):
                    r = 受け付ける(写, 元)
                記 = [x for x in json.loads((写 / "案件.json").read_text(encoding="utf-8"))["ファイル"] if x.get("答案ID") == "答案07"] if r == 0 else []
                写し = 写 / "向きを直した" / "答案07.pdf"
                if 直し:
                    当 = (r == 0 and 記 and 記[0].get("読む写し", {}).get("回したページ") == [1] and 写し.exists()
                         and fitz.open(写し)[0].rotation == (fitz.open(写 / 記[0]["受領"])[0].rotation + 180) % 360
                         and fitz.open(写し)[1].rotation == fitz.open(写 / 記[0]["受領"])[1].rotation
                         and 記[0]["読む写し"]["SHA256"] == SHA(写し) == hashlib.sha256(写しの中身(写 / 記[0]["受領"], [1])).hexdigest()
                         and 写しを確かめる(写, 記[0], "向きを直した/答案07.pdf") == []
                         and len(写しを確かめる(写, 記[0], 記[0]["受領"])) == 1)
                    if 当:   # 写しの中身が違う（古い写し・手で作った写し）と止める
                        写し.chmod(0o644); 写し.write_bytes(写しの中身(写 / 記[0]["受領"], [2]))
                        当 = any("合わない" in x for x in 写しを確かめる(写, 記[0], "向きを直した/答案07.pdf"))
                    print(f"  {'○' if 当 else '×'} 受け付ける が向きを直した写し（1ページ目だけ 180 度・同じ SHA）と 読む写し を書き、写しを確かめる が受領のまま読んだ下書きと違う写しを止める（D-280）")
                else:
                    当 = r == 0 and 記 and "読む写し" not in 記[0] and not 写し.exists()
                    print(f"  {'○' if 当 else '×'} 直しを外すと写しも 読む写し も作らない（D-280）")
                ok &= bool(当)
        逆さを直す = True
        # D-307: 傾きを直すページ（受付.json の形の止め・写しを作る・旗を外すと作らない・角の外に出る墨の印）
        傾け = lambda m: (lambda d: (足す(d), d["ファイル"][-2].update({"傾きを直すページ": m})))
        仕込み("傾きを直すページが答案のページ数の外（止める・D-307）", "傾きを直すページ {'3': 4}", 傾け({"3": 4}))
        仕込み("傾きを直すページの度が 10 を越える（止める・D-307）", "傾きを直すページ {'1': 12}", 傾け({"1": 12}))
        仕込み("傾きを直すページと逆さのページが同じ（止める・D-307）", "傾きを直すページ と 逆さのページ が同じページ 1",
               lambda d: (傾け({"1": 4})(d), d["ファイル"][-2].update({"逆さのページ": [1]})))
        global 傾きを直す
        for 直し in (True, False):
            傾きを直す = 直し
            with tempfile.TemporaryDirectory() as t2:
                写 = Path(t2) / 案件.name
                shutil.copytree(案件, 写)
                for f in 写.rglob("*"):
                    if f.is_file():
                        f.chmod(0o644)
                d = json.loads(json.dumps(受)); 傾け({"1": -4.0})(d)
                (写 / "受付.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
                with contextlib.redirect_stdout(io.StringIO()):
                    r = 受け付ける(写, 元)
                記 = [x for x in json.loads((写 / "案件.json").read_text(encoding="utf-8"))["ファイル"] if x.get("答案ID") == "答案07"] if r == 0 else []
                写し = 写 / "向きを直した" / "答案07.pdf"
                if 直し:
                    受領 = 写 / 記[0]["受領"] if 記 else None
                    当 = (r == 0 and 記 and 記[0].get("読む写し", {}).get("傾きを直すページ") == {"1": -4.0} and 記[0]["読む写し"].get("回したページ") == []
                         and 写し.exists() and 記[0]["読む写し"]["SHA256"] == SHA(写し)
                         == hashlib.sha256(写しの中身(受領, [], {"1": -4.0})).hexdigest() == hashlib.sha256(写しの中身(受領, [], {"1": -4.0})).hexdigest()
                         and fitz.open(写し)[1].get_text() == fitz.open(受領)[1].get_text()
                         and 写しを確かめる(写, 記[0], "向きを直した/答案07.pdf") == [] and len(写しを確かめる(写, 記[0], 記[0]["受領"])) == 1
                         and 写しの中身(受領, [1]) == 写しの中身(受領, [1], None) != 写しの中身(受領, [], {"1": -4.0}))
                    print(f"  {'○' if 当 else '×'} 受け付ける が傾きを直した写し（1ページ目だけ −4 度・2回作って同じ SHA・2ページ目はそのまま）と 読む写し を書き、写しを確かめる が通る（D-307）")
                else:
                    当 = r == 0 and 記 and "読む写し" not in 記[0] and not 写し.exists()
                    print(f"  {'○' if 当 else '×'} 直しを外すと傾きの写しも 読む写し も作らない（D-307）")
                ok &= bool(当)
        傾きを直す = True
        角 = fitz.open()
        for 点 in ((8, 8), None):
            pg = 角.new_page(width=595, height=842)
            pg.insert_text((200, 400), "Sakubun Eigo", fontsize=20, fontname="helv")
            if 点:
                pg.draw_rect(fitz.Rect(*点, 点[0] + 20, 点[1] + 20), color=(0, 0, 0), fill=(0, 0, 0))
        n1, n2 = 傾きで切れる墨(角, 0, 4.0), 傾きで切れる墨(角, 1, 4.0)
        当 = n1 > 切れる墨の下限 and n2 == 0
        print(f"  {'○' if 当 else '×'} 角に墨のあるページは 4 度回すと角の外に出る墨を数える（{n1}）・真ん中だけのページは 0（{n2}）（D-307）")
        ok &= 当
        (元 / "答案_10000007.pdf").unlink(); (元 / "答案_10000008.pdf").unlink()
        # D-183: 下のページ番号で答案のページが欠ける・重なる（全部のページに同じ N の番号があるときだけ）
        for 名, 番, 狙い in (("欠け", ["1/3", "3/3"], "3 ページのうち 2 ページがない"), ("重なり", ["1/2", "1/2", "2/2"], "1 ページが2回ある"),
                          ("番号のない余分なページ（言わない）", ["1/2", "2/2", ""], None), ("そろった答案（言わない）", ["1/3", "2/3", "3/3"], None)):
            _作り話のPDF(元 / "答案_10000009.pdf", "Sakubun Eigo A dai3kai answer 9", len(番), 番号=番)
            d = json.loads(json.dumps(受)); d["ファイル"].append({"元": "答案_10000005.pdf", "種類": "使わない", "理由": "前の仕込みの残り"}); d["ファイル"].append({"元": "答案_10000009.pdf", "種類": "答案", "課題ID": "英語_作り話A_03", "答案ID": "答案09", "講座名": "作り話英語A（第3回）"})
            (案件 / "受付.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            止, 印 = 確かめる(案件, 元)[:2]
            当 = not 止 and (any(狙い in x and "その答案だけ止めて" in x for x in 印) if 狙い else not any("ページがない" in x or "2回ある" in x for x in 印))
            if 狙い:
                ページの欠けを見る = False
                外 = 確かめる(案件, 元)[1]
                ページの欠けを見る = True
                当 = 当 and not any(狙い in x for x in 外)
            ok &= 当
            print(f"  {'○' if 当 else '×'} 答案のページの{名}（D-183）: {止[:1]} 狙い {狙い or '印なし'}{'・直しを外すと出ない' if 狙い else ''}（{[x[:90] for x in 印 if 'ページ' in x][:2]}）")
            (元 / "答案_10000009.pdf").unlink()
        # D-183（想定の表 受付-PDF の暗号・受付-PDF の壊れ）: パスワードの要る PDF は止める（前は道具が落ちた）・持ち主のパスワードだけの PDF は通る・
        # 終わりが切れて道具が直した PDF は印
        _作り話のPDF(R / "部品" / "z.pdf", "Sakubun Eigo A dai3kai answer 9")
        d0 = fitz.open(R / "部品" / "z.pdf")
        d0.save(元 / "答案_10000009.pdf", encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="u", owner_pw="o")
        b = (R / "部品" / "z.pdf").read_bytes()
        for 名, 作る, 狙い in (("開くのにパスワードが要る答案 → 止める", lambda: d0.save(元 / "答案_10000009.pdf", encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="u", owner_pw="o"), ("止", "パスワードが要る")),
                            ("持ち主のパスワードだけの答案（開ける）→ 止めない・印なし", lambda: d0.save(元 / "答案_10000009.pdf", encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="o", permissions=0), ("なし", "")),
                            ("終わりが切れて道具が直した答案 → 印", lambda: (元 / "答案_10000009.pdf").write_bytes(b[:int(len(b) * 0.7)]), ("印", "道具が直して開いた"))):
            作る()
            d = json.loads(json.dumps(受)); d["ファイル"].append({"元": "答案_10000005.pdf", "種類": "使わない", "理由": "前の仕込みの残り"}); d["ファイル"].append({"元": "答案_10000009.pdf", "種類": "答案", "課題ID": "英語_作り話A_03", "答案ID": "答案09", "講座名": "作り話英語A（第3回）"})
            (案件 / "受付.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            try:
                止, 印 = 確かめる(案件, 元)[:2]
                出 = f"止 {[x[:60] for x in 止]}・印 {[x[:60] for x in 印 if '答案_10000009' in x]}"
                当 = {"止": any(狙い[1] in x for x in 止), "印": not 止 and any(狙い[1] in x for x in 印),
                     "なし": not 止 and not any("答案_10000009" in x and "答案ID の付け方" not in x for x in 印)}[狙い[0]]
            except Exception as e:
                当, 出 = False, f"落ちた {type(e).__name__} {e}"
            ok &= 当
            print(f"  {'○' if 当 else '×'} {名}（D-183）: {出}")
            (元 / "答案_10000009.pdf").unlink()
        # D-183（想定の表 答案-回転の印）: 回転の印 90 の答案ページは受付では横向きの印（読み取りが回転の印を見て絵を作る・D-177）
        _作り話のPDF(元 / "答案_10000009.pdf", "Sakubun Eigo A dai3kai answer 9")
        d1 = fitz.open(元 / "答案_10000009.pdf"); d1[1].set_rotation(90); d1.saveIncr()
        d = json.loads(json.dumps(受)); d["ファイル"].append({"元": "答案_10000005.pdf", "種類": "使わない", "理由": "前の仕込みの残り"}); d["ファイル"].append({"元": "答案_10000009.pdf", "種類": "答案", "課題ID": "英語_作り話A_03", "答案ID": "答案09", "講座名": "作り話英語A（第3回）"})
        (案件 / "受付.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        止, 印 = 確かめる(案件, 元)[:2]
        当 = not 止 and any("答案_10000009" in x and "2ページ目が横向き" in x for x in 印)
        ok &= 当
        print(f"  {'○' if 当 else '×'} 回転の印 90 の答案ページ → 印「横向き」・止めない（D-183）: {[x[:70] for x in 止 + 印 if '答案_10000009' in x]}")
        d1.close(); (元 / "答案_10000009.pdf").unlink()
        ok &= _試す_つながり(R)
        ok &= _試す_形の表(R)
        ok &= _試す_文字認識の時間切れ(R)
    global 改訂も見る, 中身で比べる
    with tempfile.TemporaryDirectory() as t:   # D-246: 前の案件の同じ課題ID の解答解説と比べる
        R = Path(t)
        import fitz as _fz
        def _作る(p: Path, 字: str, 日: str):
            d = _fz.open(); pg = d.new_page(); pg.insert_text((72, 72), 字)
            d.set_metadata({"creationDate": 日}); d.save(p); d.close()
        for 名 in ("2026-01-01_前", "2026-02-01_前2"):
            (R / 名 / "受領").mkdir(parents=True)
            _作る(R / 名 / "受領" / "解答解説_英語_作り話_03.pdf", "answer a", "D:20260101000000")
        _作る(R / "新.pdf", "answer b", "D:20260301000000")
        _作る(R / "同.pdf", "answer a", "D:20260301000000")   # 作った日付だけ違う（サイトから取り直すとこうなる・D-254）
        (R / "2026-01-01_前" / "課題" / "英語_作り話_03").mkdir(parents=True)
        (R / "2026-01-01_前" / "課題" / "英語_作り話_03" / "資料読み取り.json").write_text("{}", encoding="utf-8")
        (R / "2026-01-01_前" / "課題" / "英語_作り話_03" / "確認_資料.json").write_text("{}", encoding="utf-8")
        知 = 前の解答解説と比べる("英語_作り話_03", R / "同.pdf", R)[1]
        当 = len(知) == 1 and "本人が確かめて確定した読み取りがある: 2026-01-01_前" in 知[0] and not 前の解答解説と比べる("英語_作り話_03", R / "同.pdf", R)[0]
        中身で比べる = False
        外 = len(前の解答解説と比べる("英語_作り話_03", R / "同.pdf", R)[0])
        中身で比べる = True
        当 = 当 and 外 == 1
        ok &= 当
        print(f"  {'○' if 当 else '×'} 作った日付だけ違う同じ解答解説は「同じ中身」・本人が確定した読み取りの場所を知らせる（直しを外すと「違う」の印）: {外}（D-254）")
        結 = [len(前の解答解説と比べる("英語_作り話_03", R / "新.pdf", R)[0]), len(前の解答解説と比べる("英語_作り話_03", R / "同.pdf", R)[1]),
             len(前の解答解説と比べる("英語_作り話_04", R / "新.pdf", R)[0])]
        改訂も見る = False
        外 = len(前の解答解説と比べる("英語_作り話_03", R / "新.pdf", R)[0])
        改訂も見る = True
        当 = 結 == [1, 1, 0] and 外 == 0
        ok &= 当
        print(f"  {'○' if 当 else '×'} 前に受け付けた同じ課題の解答解説と中身が違えば印・同じなら知らせ（直しを外すと印なし）: {結}（D-246）")
    print("試す:", "合格" if ok else "不合格")
    return 0 if ok else 1


def _試す_文字認識の時間切れ(R: Path) -> bool:
    """D-391: 文字認識が時間切れ・異常終了なら、待つ時間を延ばしてやり直し、返らなければ止める。2回目で返れば進む。直しを外すと黙って空。"""
    global 文字認識, 文字認識の時間切れで止める
    元 = 文字認識
    d = R / "偽の文字認識"
    d.mkdir(exist_ok=True)
    def 偽(名, 中):
        f = d / 名
        f.write_text("#!/bin/sh\n" + 中 + "\n", encoding="utf-8")
        f.chmod(0o755)
        return f
    遅い = 偽("遅い", "sleep 3; echo '[]'")
    壊れ = 偽("壊れ", "echo だめ >&2; exit 3")
    二回目 = 偽("二回目", f"if [ -f {d}/印 ]; then echo '[{{\"text\": \"1/2\"}}]'; else touch {d}/印; sleep 3; fi")
    結 = {}
    try:
        for 名, f in (("遅い", 遅い), ("壊れ", 壊れ), ("二回目", 二回目)):
            文字認識 = f
            try:
                結[名] = 文字認識する(R / "x.png", (0.3, 0.3))
            except SystemExit:
                結[名] = "止まる"
        文字認識の時間切れで止める = False
        文字認識 = 遅い
        try:
            外す = 文字認識する(R / "x.png", (0.3,))
        except SystemExit:
            外す = "止まる"
    finally:
        文字認識, 文字認識の時間切れで止める = 元, True
    当 = 結 == {"遅い": "止まる", "壊れ": "止まる", "二回目": [{"text": "1/2"}]} and 外す == []
    print(f"  {'○' if 当 else '×'} 文字認識が時間切れ・異常終了なら止まる・やり直しで返れば進む・直しを外すと黙って空（{結}・{外す}・D-391）")
    return 当


def _試す_つながり(R: Path) -> bool:
    """サイトでまとめて取った解答解説（2つの PDF をつないだ1つの PDF）を分けて受け付ける（D-066）。"""
    import contextlib, io
    ok = True
    元 = R / "取得2"
    _作り話のPDF(元 / "答案_20000001.pdf", "Matome A dai3kai answer 1")
    _作り話のPDF(元 / "答案_20000002.pdf", "Matome B dai1kai answer 2")
    _作り話のPDF(R / "部品" / "A.pdf", "Matome A dai3kai kaito", 4)
    _作り話のPDF(R / "部品" / "B.pdf", "Matome B dai1kai kaito", 3)
    _作り話のPDF(R / "部品" / "C.pdf", "Matome C dai2kai kaito", 2)
    _つなぐ(元 / "模範解答_まとめ.pdf", R / "部品" / "A.pdf", R / "部品" / "B.pdf", R / "部品" / "C.pdf")
    案件 = R / "案件2"
    案件.mkdir()
    受 = {"ファイル": [
        {"元": "答案_20000001.pdf", "種類": "答案", "課題ID": "英語_まとめA_03", "答案ID": "答案01", "講座名": "まとめ英語A（第3回）"},
        {"元": "答案_20000002.pdf", "種類": "答案", "課題ID": "英語_まとめB_01", "答案ID": "答案02", "講座名": "まとめ英語B（第1回）"},
        {"元": "模範解答_まとめ.pdf", "種類": "解答解説", "課題ID": "英語_まとめA_03", "講座名": "まとめ英語A（第3回）", "ページ": [1, 4]},
        {"元": "模範解答_まとめ.pdf", "種類": "解答解説", "課題ID": "英語_まとめB_01", "講座名": "まとめ英語B（第1回）", "ページ": [5, 7]},
        {"元": "模範解答_まとめ.pdf", "種類": "使わない", "理由": "答案のない講座の解答解説", "ページ": [8, 9]}]}

    def 書く(d):
        (案件 / "受付.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")

    def 仕込み(名, 狙い, 変える, 止めない=False):
        nonlocal ok
        d = json.loads(json.dumps(受))
        変える(d)
        書く(d)
        止, 印, _ = 確かめる(案件, 元)
        文 = " / ".join(止 + 印)
        当 = (狙い in " / ".join(印) and not 止) if 止めない else (狙い in " / ".join(止))
        ok &= 当
        print(f"  {'○' if 当 else '×'} {名}: 狙い「{狙い}」・出た {文[:160] or '止まらない'}")

    print("つながった PDF（D-066）:")
    with contextlib.redirect_stdout(io.StringIO()) as 出:
        一覧(案件, 元)
    当 = "3 講座がつながっている" in 出.getvalue() and (案件 / "作業" / "受付" / "01_p05.png").exists() and "ページ [8, 9]" in 出.getvalue()
    ok &= 当
    print(f"  {'○' if 当 else '×'} 一覧が切れ目（[1, 4]・[5, 7]・[8, 9]）と各範囲の1ページ目の上の画像を出す")
    仕込み("ページ を付けずに1行で書く", "3 講座がつながっている", lambda d: (d["ファイル"].pop(4), d["ファイル"].pop(3), d["ファイル"][2].pop("ページ")))
    仕込み("範囲が重なる", "重なる", lambda d: d["ファイル"][3].update(ページ=[4, 7]))
    仕込み("範囲が抜ける", "どの行にも入っていない", lambda d: d["ファイル"].pop(4))
    仕込み("切れ目と合わない", "切れ目", lambda d: (d["ファイル"][2].update(ページ=[1, 3]), d["ファイル"][3].update(ページ=[4, 7])))
    仕込み("ページ を付けた行と付けない行", "混ざっている", lambda d: d["ファイル"][4].pop("ページ"))
    仕込み("範囲の形が違う", "の形でない", lambda d: d["ファイル"][3].update(ページ=[5, 99]))
    仕込み("1講座の中で番号が振り直される物を1行でまたぐ（止めずに印）", "つに分かれる",
           lambda d: (d["ファイル"].pop(3), d["ファイル"][2].update(ページ=[1, 7]),
                     d["ファイル"][1].update(種類="使わない", 理由="x")), 止めない=True)
    書く(受)
    with contextlib.redirect_stdout(io.StringIO()):
        r = 受け付ける(案件, 元)
    A, B = 案件 / "受領" / "解答解説_英語_まとめA_03.pdf", 案件 / "受領" / "解答解説_英語_まとめB_01.pdf"
    案 = json.loads((案件 / "案件.json").read_text(encoding="utf-8")) if r == 0 else {"ファイル": []}
    原 = [x for x in (案件 / "原本のSHA256.txt").read_text(encoding="utf-8").split("\n") if x] if r == 0 else []
    当 = (r == 0 and len(fitz.open(A)) == 4 and len(fitz.open(B)) == 3
          and "Matome B dai1kai kaito" in fitz.open(B)[0].get_text() and not (A.stat().st_mode & stat.S_IWUSR)
          and len(原) == 4 and all(SHA(案件 / x.split("  ")[1]) == x.split("  ")[0] for x in 原)
          and [x.get("ページ") for x in 案["ファイル"]] == [None, None, [1, 4], [5, 7], [8, 9]])
    ok &= 当
    print(f"  {'○' if 当 else '×'} 分けて受け付ける（4ページと3ページ・答案のない講座は写さない・原本のSHA256.txt は 受領/ の物と合う・案件.json に範囲）")
    with contextlib.redirect_stdout(io.StringIO()):
        r = 受け付ける(案件, 元)
    ok &= r == 0
    print(f"  {'○' if r == 0 else '×'} もう一度流しても通る（分けた物を作り直さない）")
    # 案件.json ができる前に止まり、範囲を書き直して流し直した（受領/ に古い範囲の物が残る）
    (案件 / "案件.json").rename(案件 / "案件.json.控え")
    d = json.loads(json.dumps(受))
    d["ファイル"][2].update(ページ=[5, 7]); d["ファイル"][3].update(ページ=[1, 4])
    書く(d)
    with contextlib.redirect_stdout(io.StringIO()):
        r = 受け付ける(案件, 元)
    ok &= r == 1
    print(f"  {'○' if r == 1 else '×'} 受領/ に別の範囲の物が残っていれば止める（作り直さない）")
    (案件 / "案件.json.控え").rename(案件 / "案件.json")
    仕込み("受け付けた後に範囲の課題を入れかえる", "別の中身で受け付けてある",
           lambda d: (d["ファイル"][2].update(ページ=[5, 7]), d["ファイル"][3].update(ページ=[1, 4]),
                      d["ファイル"][2].update(講座名="まとめ英語A（第3回）")))
    # 番号のない PDF を分けた（確かめられない → 印）・つながっているらしいが途中が読めない（止める）
    元3 = R / "取得3"
    _作り話のPDF(元3 / "答案_30000001.pdf", "Bango nashi answer", 1, 番号=False)
    _作り話のPDF(元3 / "模範解答_番号なし.pdf", "Bango nashi kaito", 3, 番号=False)
    _作り話のPDF(元3 / "模範解答_途中.pdf", "Tochu kaito", 4, 番号=["1/2", "2/2", "1/2", None])
    案件3 = R / "案件3"
    案件3.mkdir()
    受3 = {"ファイル": [
        {"元": "答案_30000001.pdf", "種類": "答案", "課題ID": "英語_番号なし_01", "答案ID": "答案01", "講座名": "番号なし（第1回）"},
        {"元": "模範解答_番号なし.pdf", "種類": "解答解説", "課題ID": "英語_番号なし_01", "講座名": "番号なし（第1回）", "ページ": [1, 2]},
        {"元": "模範解答_番号なし.pdf", "種類": "使わない", "理由": "x", "ページ": [3, 3]},
        {"元": "模範解答_途中.pdf", "種類": "使わない", "理由": "x"}]}
    (案件3 / "受付.json").write_text(json.dumps(受3, ensure_ascii=False), encoding="utf-8")
    止, 印, _ = 確かめる(案件3, 元3)
    当 = not 止 and any("確かめられない" in x for x in 印)
    ok &= 当
    print(f"  {'○' if 当 else '×'} 下の番号がない PDF を分けた → 止めずに印（{(止 + 印)[:1]}）")
    受3["ファイル"][3] = {"元": "模範解答_途中.pdf", "種類": "解答解説", "課題ID": "英語_途中_01", "講座名": "途中（第1回）"}
    (案件3 / "受付.json").write_text(json.dumps(受3, ensure_ascii=False), encoding="utf-8")
    止, 印, _ = 確かめる(案件3, 元3)
    当 = any("読み切れない" in x for x in 止)
    ok &= 当
    print(f"  {'○' if 当 else '×'} 1/2 で始まり4ページ・3ページ目が 1/2・4ページ目が読めない → 止める")
    return ok


def _試す_形の表(R: Path) -> bool:
    """形の表と照らす（A-12・D-095）: 初めての講座・初めての答案のページ数・扱いの決まっていない字を印に、決まった字は知らせに。
    どれも止めない。作り話の形の表を使う（本物の 形の表.json は変わっていくので使わない）。本物の 形の表.json の形も確かめる。"""
    global 形の表のファイル, 講座の鍵を形の表で止める
    import contextlib, io
    ok = True

    def 見る(名, 当):
        nonlocal ok
        ok &= bool(当)
        print(f"  {'○' if 当 else '×'} {名}")

    print("形の表と照らす（D-095）:")
    try:
        本物 = 形の表を読む(ここ / "道具" / "形の表.json")
        見る(f"本物の 形の表.json の形が正しい（講座 {len(本物['講座'])}・形 {len(本物['形'])}）", len(本物["講座"]) >= 5 and len(本物["形"]) >= 30)
    except Exception as e:
        見る(f"本物の 形の表.json の形が正しい（{e}）", False)
    表 = {"講座": [
        {"講座": "英語_作り話長文", "教科": "英語", "講座名": ["作り話英語長文～スイスイⅡ～", "作り話英語長文～英文をスイスイ読む技術Ⅱ～"], "状態": "本物で通した",
         "通した回": [{"課題ID": "英語_作り話長文_05", "案件": "作り話", "答案のページ数": [2, 3]}]},
        {"講座": "英語_作り話まだ", "教科": "英語", "講座名": ["作り話まだの講座"], "状態": "まだ", "通した回": [], "メモ": "作り話"}],
        "フォントにない字": {"字": [{"字": "～", "コード": "U+FF5E", "すること": "〜 で書く", "本物": ["英語_作り話長文_05"]}]},
        "形": [{"形ID": "用紙-作り話", "軸": "用紙", "教科": "英語", "名前": "作り話", "状態": "本物で通した", "本物": ["英語_作り話長文_05"]}]}
    表のパス = R / "作り話の形の表.json"
    表のパス.write_text(json.dumps(表, ensure_ascii=False), encoding="utf-8")
    元の表 = 形の表のファイル
    形の表のファイル = 表のパス

    def PDF(p: Path, 文: str, ページ=2, 層=True, 足した字=""):
        doc = fitz.open()
        for i in range(ページ):
            pg = doc.new_page(width=595, height=842)
            if 層:
                pg.insert_text((60, 60), 文, fontsize=12, fontname="japan")
            if 足した字:   # 組み込みの japan にない字（㉑・ⓐ・𠮷）は 3 つ目の字体のファイルで文字の層に入れる（D-182）
                import 赤入れ部品 as _部
                pg.insert_font(fontname="zen", fontfile=_部.フォントの場所())
                _部.刷る(pg, (60, 90), 足した字, 12)
            pg.insert_text((280, 822), f"{i + 1}/{ページ}", fontsize=10, fontname="helv")
        if 足した字:
            doc.subset_fonts()
            _部.足した字体を仕上げる(doc)
        p.parent.mkdir(parents=True, exist_ok=True)
        doc.save(p)

    try:
        元 = R / "取得_形"
        PDF(元 / "答案_1.pdf", "answer", 2)
        PDF(元 / "答案_2.pdf", "answer", 4)
        PDF(元 / "解答解説.pdf", "作り話英語長文～英文をスイスイ読む技術Ⅱ～／作り話先生 第5回 問題 ― ～", 3)
        案件 = R / "案件_形"
        案件.mkdir()
        受 = {"ファイル": [
            {"元": "答案_1.pdf", "種類": "答案", "課題ID": "英語_作り話長文_05", "答案ID": "答案01", "講座名": "作り話英語長文～スイスイⅡ～（第5回）"},
            {"元": "答案_2.pdf", "種類": "使わない", "理由": "x"},
            {"元": "解答解説.pdf", "種類": "解答解説", "課題ID": "英語_作り話長文_05", "講座名": "作り話英語長文～英文をスイスイ読む技術Ⅱ～／作り話先生 第5回 問題"}]}
        字の確かめ = fitz.open(元 / "解答解説.pdf")[0].get_text()
        見る("作り話の解答解説の文字の層から「～」「―」が読み戻せる（試しの前提）", "～" in 字の確かめ and "―" in 字の確かめ)

        def 回す(変える=None):
            d = json.loads(json.dumps(受))
            if 変える:
                変える(d)
            (案件 / "受付.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            知 = []
            止, 印, _ = 確かめる(案件, 元, 知)
            return 止, 印, 知

        止, 印, 知 = 回す()
        形の印 = [x for x in 印 if "講座名が揃っていない" not in x]   # 書き方の違いの印は前からの印（D-067）
        見る(f"知っている講座（答案と解答解説で講座名の書き方が違う）・知っているページ数・決まった字だけ → 形の表の印なし（{形の印[:1]}）",
             not 止 and not 形の印 and any("本物で通した" in x for x in 知))
        見る("決まった字「～」は知らせ（1行）に出て、置き換えの表の「―」は出ない",
             any("U+FF5E" in x and "決まっている" in x for x in 知) and not any("U+2015" in x for x in 知 + 印))

        def 仕込み(名, 狙い, 変える, 前に=None):
            if 前に:
                前に()
            止, 印, 知 = 回す(変える)
            当 = not 止 and any(狙い in x for x in 印)
            見る(f"{名}: 狙い「{狙い}」・止めない（{(止 + 印)[:1]}）", 当)

        仕込み("形の表にない講座", "形の表にない", lambda d: [d["ファイル"][k].update(講座名=n) for k, n in
               ((0, "知らない講座（第5回）"), (2, "知らない講座 第5回 問題"))])
        仕込み("形の表にあるがまだ本物で通していない講座", "まだ本物で通していない", lambda d: [d["ファイル"][k].update(講座名=n, 課題ID="英語_作り話まだ_05") for k, n in
               ((0, "作り話まだの講座（第5回）"), (2, "作り話まだの講座 第5回 問題"))])   # 課題ID も講座に合わせる（D-382 の止めに当たらないように）
        仕込み("この講座で初めての答案のページ数（4）", "初めてのページ数", lambda d: d["ファイル"].__setitem__(1,
               {"元": "答案_2.pdf", "種類": "答案", "課題ID": "英語_作り話長文_05", "答案ID": "答案02", "講座名": "作り話英語長文～スイスイⅡ～（第5回）"}))
        PDF(元 / "解答解説.pdf", "作り話英語長文～英文をスイスイ読む技術Ⅱ～ 第5回 問題 ʃ ː Tōkyō", 3)   # D-132: 発音記号は別の字体で刷る → 知らせ（印でない）
        止, 印, 知 = 回す()
        見る("発音記号（ʃ ː）と Zen にない字（ō）が解答解説にある → 印でなく知らせ「別の字体（Inter）で刷る」（D-132・D-133）",
             not 止 and not any("U+0283" in x or "U+02D0" in x for x in 印) and any("U+0283" in x and "Inter" in x for x in 知) and any("U+02D0" in x for x in 知)
             and any("U+014D" in x and "Zen Maru Gothic にない字" in x for x in 知) and not any("U+014D" in x for x in 印))
        _フォント()
        import 赤入れ部品 as _部品
        _部品.別の字体で刷る = False
        try:
            止, 印, 知 = 回す()
            見る("（直しを外すと）発音記号は今までどおり印「扱いが決まっていない」になる", any("U+0283" in x and "扱いが決まっていない" in x for x in 印))
        finally:
            _部品.別の字体で刷る = True
        # D-182: Zen にも Inter にもない字（㉑・ⓐ・𠮷）は 3 つ目の字体 Noto Sans JP で刷る → 印でなく知らせ。「～」は扱いの決まった字の知らせのまま
        PDF(元 / "解答解説.pdf", "作り話英語長文～英文をスイスイ読む技術Ⅱ～ 第5回 問題 ～", 3, 足した字="㉑ ⓐ \U00020bb7")
        止, 印, 知 = 回す()
        見る("丸数字 ㉑・ⓐ・𠮷 が解答解説にある → 印でなく知らせ「別の字体（Noto Sans JP）で刷る」・「～」は決まった扱いの知らせのまま（D-182）",
             not 止 and not any(k in x for x in 印 for k in ("U+3251", "U+24D0", "U+20BB7")) and all(any(k in x and "Noto Sans JP" in x for x in 知) for k in ("U+3251", "U+24D0", "U+20BB7"))
             and any("U+FF5E" in x and "扱いは決まっている" in x for x in 知))
        _部品.足した字体で刷る = False
        try:
            止, 印, 知 = 回す()
            見る("（直しを外すと）㉑・ⓐ・𠮷 は印「扱いが決まっていない」になる", all(any(k in x and "扱いが決まっていない" in x for x in 印) for k in ("U+3251", "U+24D0", "U+20BB7")))
        finally:
            _部品.足した字体で刷る = True
        # D-183（想定の表 資料-合字・資料-組み合わせの字・資料-制御文字）: 資料の下書きで扱いの決まった字は印でなく知らせ（字そのものは出さない）
        _読 = _読み取りの道具()
        _字体 = next((f for f in _読.合字の字体の候補 if Path(f).exists()), None)
        if _字体:
            doc = fitz.open()
            for i in range(3):
                pg = doc.new_page(width=595, height=842)
                pg.insert_text((60, 60), "作り話英語長文～英文をスイスイ読む技術Ⅱ～ 第5回 問題", fontsize=12, fontname="japan")
                pg.insert_font(fontname="lig", fontfile=_字体)
                pg.insert_text((60, 90), "dif\ufb01cult \ufb02at better\u0336by", fontsize=12, fontname="lig")
                pg.insert_text((280, 822), f"{i + 1}/3", fontsize=10, fontname="helv")
            doc.save(元 / "解答解説.pdf")
            止, 印, 知 = 回す()
            見る("解答解説の文字の層の合字 ﬁ ﬂ と U+0336 → 印でなく知らせ（合字は下書きが開く・U+0336 は あやしい 候補「—」・字そのものは出さない・D-183）",
                 not 止 and not any(k in x for x in 印 for k in ("U+FB01", "U+FB02", "U+0336"))
                 and any("U+FB01" in x and "開く" in x for x in 知) and any("U+FB02" in x for x in 知)
                 and any("U+0336" in x and "候補「—」" in x for x in 知) and not any("\u0336" in x for x in 知 + 印))
            _読.合字を開く, _読.組み合わせの字も化け = False, False
            try:
                止, 印, 知 = 回す()
                見る("（直しを外すと）合字と U+0336 は印「扱いが決まっていない」に戻る",
                     all(any(k in x and "扱いが決まっていない" in x for x in 印) for k in ("U+FB01", "U+0336")))
            finally:
                _読.合字を開く, _読.組み合わせの字も化け = True, True
        else:
            見る("合字の入る字体がこの機械にない（作り話の PDF を作れない）", False)
        見る("制御文字 U+0000・U+0012・ゼロ幅の空白 U+200B は下書きで止まる知らせ、離れた濁点 U+3099（下書きで試していない）は扱いなし＝印のまま（D-183）",
             all(資料の下書きの扱い(c) and "確かめる" in 資料の下書きの扱い(c) for c in "\x00\x12\u200b") and 資料の下書きの扱い("\u3099") is None)
        仕込み("文字の層のない解答解説", "文字の層がなく", None, lambda: PDF(元 / "解答解説.pdf", "", 3, 層=False))
        PDF(元 / "解答解説.pdf", "作り話英語長文～英文をスイスイ読む技術Ⅱ～／作り話先生 第5回 問題 ― ～", 3)
        仕込み("講座名に扱いの決まっていない字（どの字体にもない ɕ・D-182 で ㉑ は Noto Sans JP で刷れる）", "U+0255", lambda d: d["ファイル"][0].update(講座名="作り話英語長文～スイスイⅡ～ɕ（第5回）"))
        壊れた = R / "壊れた形の表.json"
        壊れた.write_text(json.dumps(dict(表, 形=[dict(表["形"][0], 状態="たぶん")]), ensure_ascii=False), encoding="utf-8")
        仕込み("形の表.json の形が違う（道具の不具合でも受付は止めない）", "形の表.json が読めず", None,
               lambda: globals().__setitem__("形の表のファイル", 壊れた))
        形の表のファイル = 表のパス
        仕込み("A4 でない答案（B5 たて）", "A4 の大きさでない", None,
               lambda: (lambda d: (d.new_page(width=516, height=729), d.new_page(width=516, height=729), d.save(元 / "答案_1.pdf")))(fitz.open()))
        PDF(元 / "答案_1.pdf", "answer", 2)
        # D-382: 講座名は形の表の講座（英語_作り話長文）なのに、課題ID の講座の鍵が違う（英語_作り話スイスイ2_05）→ 止める
        違う鍵 = lambda d: [d["ファイル"][k].update(課題ID="英語_作り話スイスイ2_05") for k in (0, 2)]
        止, 印, 知 = 回す(違う鍵)
        見る(f"講座名は形の表の 英語_作り話長文 なのに課題ID が 英語_作り話スイスイ2_05 → 止める「講座の鍵」（D-382・{止[:1]}）",
             any("講座の鍵" in x and "英語_作り話長文" in x and "英語_作り話スイスイ2_05" in x for x in 止))
        止, 印, 知 = 回す()
        見る("講座の鍵が形の表と同じ（英語_作り話長文_05）なら、この止めは出ない", not any("講座の鍵" in x for x in 止))
        止, 印, 知 = 回す(lambda d: [d["ファイル"][k].update(講座名=n, 課題ID="英語_知らない_05") for k, n in ((0, "知らない講座（第5回）"), (2, "知らない講座 第5回 問題"))])
        見る("形の表にない講座名なら、この止めは出ない（今までどおり印「形の表にない」）", not any("講座の鍵" in x for x in 止) and any("形の表にない" in x for x in 印))
        講座の鍵を形の表で止める = False
        try:
            止, 印, 知 = 回す(違う鍵)
            見る("（直しを外すと）講座の鍵が違っても止まらない", not any("講座の鍵" in x for x in 止))
        finally:
            講座の鍵を形の表で止める = True
        # 照らしが落ちても、前からの止めは隠れない（開けない PDF・課題ID のない行）
        (元 / "壊れた.pdf").write_bytes(b"not a pdf")
        止, 印, 知 = 回す(lambda d: d["ファイル"].append({"元": "壊れた.pdf", "種類": "答案", "課題ID": "英語_作り話長文_05", "答案ID": "答案03", "講座名": "作り話英語長文～スイスイⅡ～（第5回）"}))
        見る(f"開けない PDF の答案 → 前からの止め「PDF として開けない」が出る（照らしで落ちない）", any("PDF として開けない" in x for x in 止))
        (元 / "壊れた.pdf").unlink()
        止, 印, 知 = 回す(lambda d: d["ファイル"][2].pop("課題ID"))
        見る(f"課題ID のない解答解説（「～」入り） → 前からの止め「の形でない」が出る（照らしで落ちない）", any("の形でない" in x for x in 止))
        # 受け付けると、受付の印が 案件.json に残る（警告の一覧を作る.py が最後にもう一度出す）
        d = json.loads(json.dumps(受))
        d["ファイル"][2]["講座名"] = "作り話英語長文～英文をスイスイ読む技術Ⅱ～／作り話先生 第5回 問題"
        PDF(元 / "解答解説.pdf", "作り話英語長文～英文をスイスイ読む技術Ⅱ～ 第5回 問題 ɕ", 3)   # 発音記号は印でなくなった（D-132）・丸数字も（D-182）ので、どの字体にもない ɕ で
        (案件 / "受付.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()) as 出:
            r = 受け付ける(案件, 元)
        案 = json.loads((案件 / "案件.json").read_text(encoding="utf-8")) if r == 0 else {}
        見る("受け付けると、受付の印（扱いの決まっていない字）が 案件.json の 受付の印 に残り、受付の終わりに伝える段が出る",
             r == 0 and any("U+0255" in x for x in 案.get("受付の印", [])) and "受付の終わりに本人へ伝える" in 出.getvalue())
    finally:
        形の表のファイル = 元の表
    return ok


def main() -> int:
    a = sys.argv[1:]
    if a == ["--試す"]:
        return 試す()
    if len(a) != 3 or a[0] not in ("一覧", "確かめる", "受け付ける"):
        print(__doc__)
        return 2
    案件, 元 = Path(a[1]), Path(a[2])
    if not 元.is_dir():
        print(f"取得したフォルダがない: {元}")
        return 2
    if 元.resolve() == (案件 / "受領").resolve():
        print("取得したフォルダと 受領/ が同じ。取得した物は別のフォルダに置く")
        return 2
    案件.mkdir(parents=True, exist_ok=True)
    if a[0] == "一覧":
        一覧(案件, 元)
        return 0
    if a[0] == "確かめる":
        知らせ = []
        止, 印, _ = 確かめる(案件, 元, 知らせ)
        表示(止, 印, 知らせ)
        return 1 if 止 else 0
    return 受け付ける(案件, 元)


if __name__ == "__main__":
    sys.exit(main())
