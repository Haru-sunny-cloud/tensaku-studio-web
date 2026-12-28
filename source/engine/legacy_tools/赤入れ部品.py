"""赤入れの部品（描き方・大きさ・線の太さ・赤の色を1か所で決める。設計 §7・§7b-5）。

試し（道具/試し/記号を置く.py・D-381 で控えへ）も見本（道具/表現の見本.py）も、ここを呼ぶ。別々に描くと形がずれる（2026-11-15 に一度ずれた）。
本人確認済みの形（段階1-1・§7b-4）:
- 下線は、本当の始めと終わりに上向きの短い縦線を付ける（1行でも付ける）。
- 行をまたぐときは、折り返しの所に縦線を付けず、前の行の終わりと次の行の始めに、線の上に小さな矢じり（＞）を描く。
- 記号と点数は 10pt、字を少し太く（縁取り）、筆跡のない所では字の後ろに白い縁（罫線を字の所だけ隠す）。
"""
import fitz

RED = (0.86, 0.1, 0.1)
LINE_W = 1.2          # 下線の太さ（pt）
TICK = 4.0            # 下線の両端の上向きの縦線（pt）
CHEVRON = 2.5         # 折り返しの矢じりの大きさ（pt）
CHEVRON_W = 1.0
MARK_SIZE = 10        # 記号・点数の字（pt）
STROKE = 0.035        # 字の縁取り（字の大きさに対する割合）
HALO = 0.22           # 字の後ろの白い縁（割合）
MINUS = "−"           # 点数のマイナス（U+2212。全角の「－」は Zen Maru で「- 2」と間が空いて見える）
PLUS = "＋"


def 下線(区間: list[tuple[fitz.Page, fitz.Point, fitz.Point]], color=RED):
    """区間 = [(ページ, 始め, 終わり), …]（1行に1つ。読む順）。"""
    for page, p0, p1 in 区間:
        page.draw_line(p0, p1, color=color, width=LINE_W)
    pg0, a0, _ = 区間[0]
    pg0.draw_line(a0, fitz.Point(a0.x, a0.y - TICK), color=color, width=LINE_W)
    for (pga, _, e), (pgb, st, _) in zip(区間, 区間[1:]):
        for pgx, pt in ((pga, e), (pgb, st)):
            pgx.draw_polyline([fitz.Point(pt.x - CHEVRON, pt.y - CHEVRON), fitz.Point(pt.x + 0.5, pt.y),
                               fitz.Point(pt.x - CHEVRON, pt.y + CHEVRON)], color=color, width=CHEVRON_W)
    pg1, _, b1 = 区間[-1]
    pg1.draw_line(b1, fitz.Point(b1.x, b1.y - TICK), color=color, width=LINE_W)


回転をならす_する = True   # D-140。--試す では False にして、直しを外すと落ちることを見る


def 回転をならす(doc: fitz.Document) -> fitz.Document:
    """ページに回転の印（/Rotate 90 など・答案の PDF にある・ハイレベル国公立大英語の予行演習の答案02・D-140）がある原本を、見たとおりの
    向きの回転なしのページに置き直した写しにする。読み取り・位置の座標（page.rect とページの絵＝回転の後）と、線や字を描く座標（回転の前）が
    ずれ、下線が90度回って縦に引かれていた。回転のないページはそのまま写す。回転のあるページがなければ doc をそのまま返す（今までの答案は同じ）。"""
    if not 回転をならす_する or not any(p.rotation for p in doc):
        return doc
    out = fitz.open()
    out.insert_pdf(doc)   # 写し（原本のファイルは変えない）
    for p in out:
        if p.rotation:
            p.remove_rotation()   # 見た目を変えずに回転の印を外す（答案02 の4ページで画素の違い 0 を確かめた）
    return out


def 問の名(設問ID: str) -> str:
    """刷る設問の名。設問ID に「問」が入っていれば（国公立の 1-問4 など・不具合メモ 9）そのまま、なければ「問」を前に付ける。"""
    return 設問ID if "問" in 設問ID else f"問{設問ID}"


def 点数(書き方: str, 点=None, 配点=None) -> str:
    """表現の表の「点数」（"＋{点}" "−{点}" "＋0/{配点}" "減点なし"）を字にする。"""
    return 書き方.replace("－", MINUS).replace("+", PLUS).format(点=点, 配点=配点)


def 字(page: fitz.Page, at: fitz.Point, s: str, fontfile: str, size=MARK_SIZE, 白い縁=True, color=RED):
    """記号・点数の字。白い縁は筆跡がまったくない所だけで使う（生徒の字は消さない）。"""
    if 白い縁:
        page.insert_text(at, s, fontsize=size, fontfile=fontfile, fontname="zen",
                         color=(1, 1, 1), render_mode=1, border_width=HALO)
    page.insert_text(at, s, fontsize=size, fontfile=fontfile, fontname="zen",
                     color=color, fill=color, render_mode=2, border_width=STROKE)


def 字の幅(s: str, fontfile: str, size=MARK_SIZE) -> float:
    return fitz.Font(fontfile=fontfile).text_length(s, size)


# ---------- 判定印・はなまる・ほめ言葉の印（本人決定 2026-11-15・D-024） ----------
# 形 A（14 の線）: ○△× は 道具/assets/判定印_14.svg。はなまるは本人の見本の絵から作り直した（花びら6枚を1筆＋中の渦）。
import math as _m
import re as _re
from pathlib import Path as _P

_SVG = {}
for _g in _re.finditer(r'<g id="(\w+)" transform="translate\(([\d.]+) ([\d.]+)\)">(.*?)</g>',
                       (_P(__file__).parent / "assets" / "判定印_14.svg").read_text(encoding="utf-8"), _re.S):
    _SVG[_g.group(1)] = [[tuple(map(float, p.split(","))) for p in m.group(1).split()]
                         for m in _re.finditer(r'points="([^"]+)"', _g.group(4))]
印の太さ = 0.045    # 印の大きさに対する線の太さ
判定印の大きさ = {"○": 15, "△": 13, "×": 12, "花": 22}   # 本番の大きさ（pt）


def _ゆらぎ(i, k=1.0):
    """手で描いた小さな揺れ（決まった値。毎回同じ形になる）。"""
    return k * (_m.sin(i * 0.9) * 0.6 + _m.sin(i * 2.3 + 1) * 0.4)


def はなまるの線(cx, cy, size):
    """本人の見本: 左上の花びらの付け根で小さく巻いてから時計回りに花びら6枚を1筆で描き、中に約2周半の渦、渦の外の端は右下へ抜ける。"""
    R = size * 0.5
    # 花びらの付け根（へこみ）の角度と、花びらごとの大きさ（少しずつ違う）
    cusp = [-125, -78, -22, 32, 95, 150, 235]          # 度。最後は最初＋360
    big = [0.98, 1.0, 0.9, 1.0, 0.95, 0.92]
    rc = 0.64
    out = []
    # 始めの小さな巻き
    a0 = _m.radians(cusp[0])
    bx, by = cx + R * rc * _m.cos(a0), cy + R * rc * _m.sin(a0)
    for i in range(0, 28):
        t = _m.radians(200 + i * 13)
        out.append((bx + R * 0.055 * _m.cos(t) + R * 0.03, by + R * 0.055 * _m.sin(t) + R * 0.05))
    n = 0
    for k in range(6):
        a, b = _m.radians(cusp[k]), _m.radians(cusp[k + 1])
        for s in range(41):
            u = s / 40
            ang = a + (b - a) * u
            rr = R * (rc + (big[k] - rc) * _m.sin(_m.pi * u) ** 0.45)
            out.append((cx + rr * _m.cos(ang) + _ゆらぎ(n, R * 0.008), cy + rr * _m.sin(ang) + _ゆらぎ(n + 7, R * 0.008)))
            n += 1
    # 中の渦（内側の端から時計回りに外へ。外の端は右下へ）
    sp = []
    turns = 2.75                      # 内側の端は左（155°）、外の端は右下（65°）で終わる
    for i in range(0, 220):
        t = i / 219
        ang = _m.radians(155) + t * turns * 2 * _m.pi
        rr = R * (0.05 + 0.40 * t + 0.08 * t ** 6)   # 最後は少し外へ開いて抜ける
        sp.append((cx + R * 0.03 + rr * _m.cos(ang) + _ゆらぎ(i, R * 0.005), cy - R * 0.02 + rr * 0.95 * _m.sin(ang)))
    return [out, sp]


def 判定印(page, 種類: str, cx: float, cy: float, size: float, color=RED):
    """種類: ○ △ × 花（はなまる）。cx, cy は印の中心、size は差し渡し（pt）。"""
    w = max(0.9, size * 印の太さ)
    if 種類 == "花":
        lines = はなまるの線(cx, cy, size)
    else:
        k = size / 100
        lines = [[(cx + (x - 50) * k, cy + (y - 50) * k) for x, y in poly]
                 for poly in _SVG[{"○": "correct", "△": "partial", "×": "incorrect"}[種類]]]
    for pts in lines:
        page.draw_polyline(pts, color=color, width=w, lineCap=1, lineJoin=1)


ほめ言葉の大きさ = 9.5


def ほめ言葉(page, x: float, y: float, 言葉: str, fontfile: str, size=ほめ言葉の大きさ, color=RED) -> fitz.Rect:
    """はんこの枠（形 2・本人決定）。字は太らせない（本人「もう少し線は細く」）。x, y は字の左下。枠の箱を返す。"""
    f = fitz.Font(fontfile=fontfile)
    w = f.text_length(言葉, size)
    pad = 3.5
    outer = fitz.Rect(x - pad, y - size - 0.5, x + w + pad, y + 3.5)
    page.draw_rect(outer, color=color, width=0.8, radius=0.35)
    page.draw_rect(fitz.Rect(outer.x0 + 1.6, outer.y0 + 1.6, outer.x1 - 1.6, outer.y1 - 1.6), color=color, width=0.3, radius=0.35)
    page.insert_text((x, y), 言葉, fontsize=size, fontfile=fontfile, fontname="zen", color=color)
    return outer


def ほめ言葉の箱(言葉: str, fontfile: str, size=ほめ言葉の大きさ) -> tuple[float, float]:
    f = fitz.Font(fontfile=fontfile)
    return f.text_length(言葉, size) + 7, size + 4


INK_MAX_PX = 20   # §7b: 箱の中の筆跡の画素（200dpi）の上限


def 番号の横に置く(番号: fitz.Rect, w: float, h: float, 筆跡, 置いた: list, 右端=585.0, 間=3.0, 近すぎる=None):
    """小問番号の横の余白に w×h の箱を置く（本人決定: 番号付近・重ねない・余白に）。
    候補: 番号の右（下をそろえる・真ん中・上の順に、それぞれ右へ 4pt ずつ）→ 番号の左。番号・筆跡（画素 20 以下）・置いた物と重ならない最初の所。
    筆跡(rect) は箱の中の黒い画素の数を返す関数。どこもだめなら None（呼ぶ側で止める）。
    近すぎる(r) を渡すと（D-143）、番号の左を先に試し、近すぎる(r) が真の候補は使わない（判定印が答案の1字目に触れて見える所の置き直し）。"""
    cy = (番号.y0 + 番号.y1) / 2
    行 = [番号.y1 - h, cy - h / 2, 番号.y0 - h - 1]        # 下をそろえる（罫線の上に乗る）・真ん中・上
    cands = [fitz.Rect(番号.x1 + 間 + 4 * k, y0, 番号.x1 + 間 + 4 * k + w, y0 + h) for y0 in 行 for k in range(14)]
    左 = fitz.Rect(番号.x0 - 間 - w, cy - h / 2, 番号.x0 - 間, cy + h / 2)
    cands = [左] + cands if 近すぎる is not None else cands + [左]
    # 右も左も筆跡で埋まっているとき: 番号のすぐ下、次にすぐ上（左の余白に寄せる・2026-11-16 本物の答案で右に置けなかった）
    for y0 in [番号.y1 + 間 + 4 * k for k in range(6)] + [番号.y0 - 間 - h - 4 * k for k in range(6)]:
        for x0 in (番号.x0, 番号.x1 - w, 28.5):
            cands.append(fitz.Rect(x0, y0, x0 + w, y0 + h))
    def 間の帯(r):   # 印と筆跡の間に 3pt 空ける。番号と反対の側の帯（2026-11-16 項目6: はなまるが答案の最初の字から 1pt で、触れて見えた）
        帯 = []
        if r.x0 < 番号.x1:
            帯.append(fitz.Rect(r.x0 - 3, r.y0, r.x0, r.y1))
        if r.x1 > 番号.x0:
            帯.append(fitz.Rect(r.x1, r.y0, r.x1 + 3, r.y1))
        return 帯
    def 間の道(r):   # 番号と印の間（同じ高さ）に字があれば、それを飛び越して行の中に置いたことになる（今週の不具合メモ 23・28:
        # 右へずらす候補が、英文の語の間・答案の1行目の字の細い所に入った）。番号の横＝間に何もない所だけ
        # 番号のすぐ横の 間 の幅は見ない（印刷の番号の字のはしが番号の枠から少し出る。そこは 間の帯 と同じく今までどおり）
        if r.x0 >= 番号.x1 + 間 + 1:
            return fitz.Rect(番号.x1 + 間, r.y0, r.x0, r.y1)
        if r.x1 <= 番号.x0 - 間 - 1:
            return fitz.Rect(r.x1, r.y0, 番号.x0 - 間, r.y1)
        return None
    for r in cands:
        if r.x0 < 28 or r.x1 > 右端 or r.intersects(番号) or any(r.intersects(o) for o in 置いた):
            continue   # 28pt ≒ 1cm の余白（R-84）
        道 = 間の道(r)
        if 道 is not None and 筆跡(道) > 2:
            continue
        if 近すぎる is not None and 近すぎる(r):
            continue
        if 筆跡(r) <= INK_MAX_PX and all(筆跡(b) <= 2 for b in 間の帯(r)):
            return r
    return None


# ---------- 字の置き場（フォント・折り返し。続きのページ・見本で共用・2026-11-15） ----------
import os as _os


def フォントの場所() -> str:
    """Zen Maru Gothic Medium（AGENTS.md）。プロジェクトに写した物（道具/assets/fonts/・OFL）を先に使う。ZEN_FONT で差し替えられる。"""
    for p in (_os.environ.get("ZEN_FONT", ""), str(_P(__file__).parent / "assets" / "fonts" / "ZenMaruGothic-Medium.ttf"),
              "/Library/Fonts/ZenMaruGothic-Medium.ttf", _os.path.expanduser("~/Library/Fonts/ZenMaruGothic-Medium.ttf")):
        if p and _os.path.exists(p):
            return p
    raise SystemExit("Zen Maru Gothic Medium が見つからない（道具/assets/fonts/ か ZEN_FONT で場所を指定）")


行頭に置かない = "、。，．,.）〕］｝〉》」』】”’)]}!?！？ー・：；:;々ゝゞぁぃぅぇぉっゃゅょァィゥェォッャュョ"
行末に置かない = "（〔［｛〈《「『【“‘([{"


def 折り返す(s: str, font: fitz.Font, size: float, 幅: float) -> list[str]:
    """字の幅で折り返す。英語は語の途中で折らない。行頭に句読点・閉じ括弧、行末に開き括弧を置かない（禁則）。
    1語が幅を超えるときだけ語の途中で折る。改行（\\n）はそのまま改行にする。"""
    行たち: list[str] = []
    for 段 in s.split("\n"):
        toks = _re.findall(r"[A-Za-z0-9'’\-]+|\s+|.", 段)
        行 = ""
        for t in toks:
            if font.text_length(行 + t, size) <= 幅 or not 行.strip():
                行 += t
                continue
            if t.isspace():
                行たち.append(行.rstrip())
                行 = ""
                continue
            # 禁則: t を行頭に置けないときは前の字ごと次の行へ送る（ぶら下げはしない）
            送る = ""
            if t[0] in 行頭に置かない:
                m = _re.search(r"([A-Za-z0-9'’\-]+|.)$", 行)
                送る, 行 = m.group(1), 行[:m.start()]
                # 送った字も行頭に置けない字（「点。」の後の「」」で「。」を送る）なら、置ける字が来るまでさかのぼる（今週の不具合メモ 34）
                while 送る[0] in 行頭に置かない and 行.strip():
                    m = _re.search(r"([A-Za-z0-9'’\-]+|.)$", 行)
                    送る, 行 = m.group(1) + 送る, 行[:m.start()]
            while 行 and 行[-1] in 行末に置かない:
                送る, 行 = 行[-1] + 送る, 行[:-1]
            if 行.strip():
                行たち.append(行.rstrip())
                行 = (送る + t).lstrip()
            else:
                行 = 行 + 送る + t
        行たち.append(行.rstrip())
    # 1語が幅を超える行は字で切る（英語の長い語・URL など）
    出 = []
    for 行 in 行たち:
        while font.text_length(行, size) > 幅 and len(行) > 1:
            k = len(行)
            while k > 1 and font.text_length(行[:k], size) > 幅:
                k -= 1
            出.append(行[:k])
            行 = 行[k:]
        出.append(行)
    return 出


def 文字の下線(区間: list[tuple[fitz.Page, fitz.Point, fitz.Point]], color=RED):
    """刷った文字（続きのページの「あなたの答案」）の下線。手書きではないので、両端の縦線と折り返しの矢じりは付けない（本人 2026-11-15）。"""
    for page, p0, p1 in 区間:
        page.draw_line(p0, p1, color=color, width=LINE_W)


# ---------- Zen Maru Gothic にない字だけ別の字体で刷る（D-132 発音記号・D-133 で全部の字に広げた） ----------
# D-132（本人 2026-11-23「別の字体でいい」）: 発音記号（/ʌ/ の ʌ・ː・ˈ など）が Zen Maru Gothic Medium にない → Inter Medium（OFL・道具/assets/fonts/）で刷る。
# D-133（本人 2026-11-23「zenmaru で表現できないものは、そう言うふうにしてもらってもいい」）: 発音記号に限らず、Zen Maru Gothic になく
# Inter にある字（ō・ő・‒ など）は Inter で刷る。Zen Maru Gothic にある字は今までどおり Zen。順は ①Zen にある字はそのまま ②置き換えの表
# （続きのページを組む.py の 刷る字の表: ―→— など・同じ形の Zen の字があるので先に置き換える）③Inter ④（D-182）Noto Sans JP ⑤どれにもない字は今までどおり「字の欠け」で止める（「～」は置き換えの表の字なので Noto Sans JP にあっても止める）。
# 組み合わせの字（U+0300–036F・前の字に重ねる印）は試していないので入れない（止まる）。
別の字体で刷る = True   # --試す では False にして、直しを外すと落ちることを見る
発音記号の字体名 = "ipa"


def 発音記号の字体の場所() -> str:
    p = _P(__file__).parent / "assets" / "fonts" / "Inter-Medium.ttf"
    if not p.exists():
        raise SystemExit("発音記号の字体 Inter Medium が見つからない（道具/assets/fonts/Inter-Medium.ttf）")
    return str(p)


# D-182（本人 2026-11-27「字体を足しましょう。基本は Zen Maru Gothic で、ない場合はほかの字体を使ってよい」）: Zen にも Inter にもない字
# （㉑ 以上の丸数字・ⓐ〜ⓩ・⒑〜⒛・㋐〜・＄・記名の 𠮷 など）は 3 つ目の字体 Noto Sans JP Medium（OFL・道具/assets/fonts/）で刷る。
# 順は ①Zen ②置き換えの表（続きのページを組む.py の 刷る字の表・問題と答案の字だけ）③Inter ④Noto Sans JP ⑤どれにもない字は「字の欠け」で止める。
# ファイルは Noto Sans JP Medium（公式の SubsetOTF・CFF）から、Zen にも Inter にもない字だけを残して TrueType の形にした物（中の PDF で
# 字を絞れるように・MuPDF は CFF の字体を絞れず 4MB を越える）。作り方は assets/fonts/NotoSansJP-足した字-作り方.md。
# 足した字体で刷らない字（今までどおり止める・書き方の決まりがある）: 置き換えの表の字（―・～・－: 問題と答案は置き換えて刷り、
# 講座・説明・講評は「〜」などで書く・D-096・D-172・D-181）・合字（U+FB00–FB06・D-181 で下書きが開く）・組み合わせの字・見えない字。
足した字体で刷る = True   # --試す では False にして、直しを外すと落ちることを見る
足した字体名 = "noto"
足した字体のファイル = "NotoSansJP-Medium-足した字.ttf"
置き換えの表の字 = "\u2015\uff5e\uff0d"   # 続きのページを組む.py の 刷る字の表 の元の字（--試す で同じかを見る）


def 足した字体の場所() -> str:
    p = _P(__file__).parent / "assets" / "fonts" / 足した字体のファイル
    if not p.exists():
        raise SystemExit(f"3 つ目の字体が見つからない（道具/assets/fonts/{足した字体のファイル}）")
    return str(p)


_字体たち: dict = {}


def _字体(名: str) -> fitz.Font:
    if 名 not in _字体たち:
        _字体たち[名] = fitz.Font(fontfile={"zen": フォントの場所, 発音記号の字体名: 発音記号の字体の場所, 足した字体名: 足した字体の場所}[名]())
    return _字体たち[名]


def _字体の場所(名: str) -> str:
    return 発音記号の字体の場所() if 名 == 発音記号の字体名 else 足した字体の場所()


def 発音記号の範囲(c: str) -> bool:
    n = ord(c)
    return 0x0250 <= n <= 0x02FF or n == 0x014B


# 漢字と同じ形の別の字（部首の字 U+2E80–2FDF・互換の漢字 U+F900–FAFF・U+2F800–2FA1F）は、PDF の文字の層の化けに多く、
# 見た目で ふつうの漢字と区別できない（写すと違う字になる）→ 今までどおり止める（ふつうの漢字で書く・D-182 相談役）。
漢字と同じ形の範囲 = ((0x2E80, 0x2FDF), (0xF900, 0xFAFF), (0x2F800, 0x2FA1F))


def 足した字体で刷らない字(c: str) -> bool:
    import unicodedata as _ud
    n = ord(c)
    return (c in 置き換えの表の字 or 0xFB00 <= n <= 0xFB06 or _ud.category(c)[0] == "M" or 見えない字(c)   # M: 組み合わせの字（離れた濁点 U+3099 も）
            or any(a <= n <= b for a, b in 漢字と同じ形の範囲))


_字形の字 = None


def 足した字体の字形の字() -> dict:
    """足した字体の字形の番号 → 刷ってよい1つの字。1つの字形に2つ以上の字が当たる物（❿ と ➓・➡ と ⮕ など）は、写しの表で1つの字にしか
    戻せないので、いちばん小さい番号の字だけを刷る（ほかは今までどおり止める・D-182）。"""
    global _字形の字
    if _字形の字 is None:
        f, zen, ipa = _字体(足した字体名), _字体("zen"), _字体(発音記号の字体名)
        _字形の字 = {}
        for u in sorted(f.valid_codepoints()):
            g = f.has_glyph(u)
            c = chr(u)
            if g and g not in _字形の字 and not c.isspace() and not zen.has_glyph(u) and not ipa.has_glyph(u) and not 足した字体で刷らない字(c):
                _字形の字[g] = u
    return _字形の字


def 別の字体の名(c: str) -> str | None:
    """この字を刷る別の字体の名（Inter は "ipa"・Noto Sans JP は "noto"）。Zen で刷る字・どれにもない字は None。"""
    if len(c) != 1 or c.isspace() or 0x0300 <= ord(c) <= 0x036F or _字体("zen").has_glyph(ord(c)):
        return None
    if 別の字体で刷る and _字体(発音記号の字体名).has_glyph(ord(c)):
        return 発音記号の字体名
    if 足した字体で刷る and not 足した字体で刷らない字(c) and 足した字体の字形の字().get(_字体(足した字体名).has_glyph(ord(c))) == ord(c):
        return 足した字体名
    return None


def 別の字体で刷る字(c: str) -> bool:
    """この字を別の字体（Inter か Noto Sans JP）で刷るか。Zen Maru Gothic にない字（空白・組み合わせの字を除く・D-133・D-182）。"""
    return 別の字体の名(c) is not None


def 字体の見せる名(名: str | None) -> str:
    return {発音記号の字体名: "Inter", 足した字体名: "Noto Sans JP"}.get(名, "Zen Maru Gothic")


# D-181（想定の表 資料-制御文字・字-見えない字）: 制御文字（U+0000 など）・書式の字（ゼロ幅の空白 U+200B・ソフトハイフン U+00AD・BOM U+FEFF）・
# 私用領域（U+E000 など）は、Zen Maru Gothic か Inter に字形があっても「ない」とする（刷ると箱か何も見えない字になる。U+0000 は Inter に、
# U+00AD・U+200B・U+FEFF・U+E000 はどちらかに字形があり、字の欠けの検査を素通りしていた）。空白（isspace）は今までどおり見ない。
見えない字は刷らない = True   # --試す では False にして、直しを外すと落ちることを見る


def 見えない字(c: str) -> bool:
    import unicodedata as _ud
    return len(c) == 1 and not c.isspace() and _ud.category(c)[0] == "C"


def 区切る(s: str) -> list[tuple[str, str | None]]:
    """字の並びを (片, 別の字体の名 か None＝Zen) の並びに分ける。"""
    out: list[tuple[str, str | None]] = []
    for c in s:
        b = 別の字体の名(c)
        if out and out[-1][1] == b:
            out[-1] = (out[-1][0] + c, b)
        else:
            out.append((c, b))
    return out


class 混ぜた字体:
    """fitz.Font の代わり（has_glyph・text_length だけ）。Zen にない字は Inter か Noto Sans JP の幅で測り、ほかは Zen Maru Gothic のまま。
    別の字体の字のない文字列は Zen の text_length をそのまま返す（今までと同じ数）。"""

    def __init__(self, fontfile: str):
        self.zen = fitz.Font(fontfile=fontfile)

    def 別の字体(self, c: str) -> bool:
        return 別の字体で刷る字(c)

    def 別の字体の名(self, c: str) -> str | None:
        return 別の字体の名(c)

    def has_glyph(self, n: int, *a, **k):
        if 見えない字は刷らない and 見えない字(chr(n)):
            return 0
        return self.zen.has_glyph(n, *a, **k) or (1 if 別の字体で刷る字(chr(n)) else 0)

    def text_length(self, s: str, fontsize: float = 11, *a, **k) -> float:
        if not any(別の字体で刷る字(c) for c in s):
            return self.zen.text_length(s, fontsize, *a, **k)
        return sum((_字体(b) if b else self.zen).text_length(t, fontsize) for t, b in 区切る(s))


def 刷る(page: fitz.Page, at, s: str, fontsize: float, fontname: str = "zen", **kw):
    """page.insert_text の代わり。別の字体の字がなければ今までと同じ1回の insert_text。あれば片ごとに字体を変えて横に並べる
    （別の字体はそのページで初めて使うときだけ入れる）。"""
    if not any(別の字体で刷る字(c) for c in s):
        return page.insert_text(at, s, fontsize=fontsize, fontname=fontname, **kw)
    片たち = 区切る(s)
    for 名 in dict.fromkeys(b for _, b in 片たち if b):
        page.insert_font(fontname=名, fontfile=_字体の場所(名))
    x, y = (at.x, at.y) if isinstance(at, fitz.Point) else at
    zen = _字体("zen")
    for t, b in 片たち:
        page.insert_text((x, y), t, fontsize=fontsize, fontname=b or fontname, **kw)
        x += (_字体(b) if b else zen).text_length(t, fontsize)


def _足した字体の番号(doc: fitz.Document) -> set:
    """この道具が入れた 3 つ目の字体（ページの字体の名 "noto"・刷る が入れる）の xref。原本の答案ページが自分で入れた Noto Sans JP は触らない。"""
    return {f[0] for pg in doc for f in pg.get_fonts() if f[4] == 足した字体名 and "NotoSansJP" in f[3].replace(" ", "")}


def 足した字体を使った(doc: fitz.Document) -> bool:
    return bool(_足した字体の番号(doc))


_写しの表 = None


def _足した字体の写しの表() -> bytes:
    """3 つ目の字体の ToUnicode（字形の番号 → 字）。MuPDF は 𠮷 U+20BB7 のような BMP の外の字を4桁で切って書き（「₻」U+20BB になる）、
    写しの検査と生徒の写し取りが違う字になる → 字体の cmap から UTF-16（BMP の外は2つの組）で書き直す（D-182）。"""
    global _写しの表
    if _写しの表 is None:
        対 = sorted(足した字体の字形の字().items())   # 刷ってよい字だけ（1つの字形に1つの字）
        行 = []
        for i in range(0, len(対), 100):
            組 = 対[i:i + 100]
            行.append(f"{len(組)} beginbfchar")
            行 += [f"<{g:04X}> <{chr(u).encode('utf-16-be').hex().upper()}>" for g, u in 組]
            行.append("endbfchar")
        _写しの表 = ("/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n"
                   "/CIDSystemInfo <</Registry(Adobe)/Ordering(UCS)/Supplement 0>> def\n/CMapName /Adobe-Identity-UCS def\n/CMapType 2 def\n"
                   "1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n" + "\n".join(行) +
                   "\nendcmap\nCMapName currentdict /CMap defineresource pop\nend\nend\n").encode("ascii")
    return _写しの表


def 足した字体を仕上げる(doc: fitz.Document):
    """3 つ目の字体を使った PDF だけ、保存の前（subset_fonts の後）に写しの表（ToUnicode）を書き直す（BMP の外の字・D-182）。
    字は今までどおり保存の前の subset_fonts が絞る（足した字体のファイルは TrueType の形なので MuPDF が絞れる。絞らないと 4MB を越える）。
    使っていない PDF は今までと同じ（何もしない）。"""
    if not 足した字体を使った(doc):
        return
    for x in _足した字体の番号(doc):
        if doc.xref_get_key(x, "Subtype")[1] == "/Type0":
            t, v = doc.xref_get_key(x, "ToUnicode")
            if t == "xref":
                doc.update_stream(int(v.split()[0]), _足した字体の写しの表())


# ---------- 語の中の元の下線（D-132・本人 2026-11-23「刷って欲しいかも」・D-131） ----------
# 基準の問題の文字列に、発音の設問の語の中の下線を `br［下線］ea［/下線］d` の形で残してよい（中に空白・改行・角括弧のない短い物だけ）。
# 受け渡しの検査（基準の問題の止め・問題の照らし）は印を外した字で行い、続きのページは印を外した字を刷ってその字に黒い細い下線を引く。
# 番号のある下線（［下線(1)］）・空白をまたぐ下線・囲みなどは今までどおり「基準の問題」で止まる。
元の下線を残す = True   # --試す では False にして、直しを外すと落ちることを見る
元の下線の形 = _re.compile(r"［下線］([^\s［］]+?)［/下線］")
和文の下線の空白も = True   # D-228（私大和文英訳 第1回: 下線の和文に「10 時」＝文字の層の半角の空白）。--試す では False にして、直しを外すと止まることを見る
元の下線の形_和文 = _re.compile(r"［下線］((?=[^［］\n]*[ぁ-んァ-ヶ一-龥])[^［］\n]+?|[^\s［］]+?)［/下線］")   # 日本語を含めば空白があってよい（改行はだめ）


def 元の下線を外す(s: str) -> tuple[str, list[list[int]]]:
    """印を外した文字列と、下線の字の区間（外した後の字の位置・[始め, 終わり)）。元の下線を残す=False なら外さない。"""
    if not 元の下線を残す:
        return s, []
    out, 区, i = "", [], 0
    for m in (元の下線の形_和文 if 和文の下線の空白も else 元の下線の形).finditer(s):
        out += s[i:m.start()]
        a = len(out)
        out += m.group(1)
        区.append([a, len(out)])
        i = m.end()
    return out + s[i:], 区


# ---------- 軽い指摘の短い型（D-175・D-174 の案を本番に） ----------
短い型を使う = True   # --試す では False にして、直しを外すと落ちることを見る（足りなければ戻す道もこの1つ）
# 決まりの正本は 資料/規則/赤入れの部分.json の「短い型」（文の検査と同じ物を読む）
import json as _json
from pathlib import Path as _Path
_短い型 = _json.loads((_Path(__file__).resolve().parent.parent / "資料" / "規則" / "赤入れの部分.json").read_text(encoding="utf-8"))["短い型"]
軽い点数 = tuple(_短い型["点数"])   # 得点.json の項目の表示（−1 の − は U+2212）。＋0/N（得ていない）は重い（D-174 で測って決めたとおり）
軽い類型 = tuple(_短い型["類型"])
_選択 = _短い型["選択の取り違え"]
重く書く旗を見る = True   # D-216。--試す では False にして、直しを外すと短い型のままになることを見る
選択の取り違えも短く = True   # D-201。--試す では False にして、重い型に戻ることを見る


def 軽い指摘か(指: dict, 得点の設問: dict | None, 字数の項目=frozenset()) -> bool:
    """軽い指摘（−1点・−2点・減点なし で、類型が途中から誤りか減点なし）なら True。続きのページは短い型で刷る（D-175）。
    得点の設問: 得点.json のその設問。字数の減点（採点の追加の減点の 字数: true）の指摘は、字数と範囲を当てはめで言うので重いまま。"""
    if not 短い型を使う or not 得点の設問 or 指.get("類型") not in 軽い類型 or 指.get("項目ID") in 字数の項目:
        return False
    if 重く書く旗を見る and 指.get("重く書く") and 指.get("類型") != "減点なし":   # 点は小さいが理解の誤り（書く役が理由を付けた・D-216）
        return False
    表示 = next((k.get("表示") for k in 得点の設問.get("項目", []) if k.get("項目ID") == 指.get("項目ID")), None)
    if 選択の取り違えも短く and 指.get("型") in _選択["型"] and 指.get("結果") == "得ていない":
        # D-201: 配点の小さい選択の取り違え（＋0/N・N が上限以下）も短い型（名大英語A 2023 で2点の選択 19 個が1つ半ページずつだった）
        import re as _re
        m = _re.fullmatch(r"[＋+]0/([0-9]+)", 表示 or "")
        return bool(m and int(m.group(1)) <= _選択["満点の上限"])
    return 表示 in 軽い点数 or 表示 == "点なし"   # 採点基準の「最大 N 点」に達した後の1か所（D-232）


def 軽い指摘たち(赤入れ: dict, 得点: dict | None, 採点: dict | None = None) -> set:
    """赤入れ.json の指摘のうち軽い物の指摘ID（得点.json と、あれば採点.json の字数の減点から）。"""
    if 赤入れ.get("書き方") == "短め":   # 新しい版（D-408）は点にかかわらず全部の指摘を短い型で刷る
        return {指["指摘ID"] for 指 in 赤入れ.get("指摘", [])}
    if not 得点:
        return set()
    字数 = frozenset(追["追加ID"] for 追 in (採点 or {}).get("追加の減点", []) if 追.get("字数"))
    設問 = {s["設問ID"]: s for s in 得点.get("設問", [])}
    return {指["指摘ID"] for 指 in 赤入れ.get("指摘", []) if 軽い指摘か(指, 設問.get(指.get("設問ID")), 字数)}


def 講座と回(講座: str, 回: int) -> str:
    """見出しの「<講座> 第N回」（基準の要約・続きのページ）。過去問は回が年度（4桁・課題ID の末尾も4桁・D-199）で、講座名に年度が
    入っているので「第2023回」とせず講座名だけにする（講座名に年度がなければ「<講座> 2023年度」）。"""
    if 回 >= 1000:
        return 講座 if str(回) in 講座 else f"{講座} {回}年度"
    return f"{講座} 第{回}回"
