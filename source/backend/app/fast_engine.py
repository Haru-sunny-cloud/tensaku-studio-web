"""組版の道具（engine/）を、答えを変えずに速くする。

道具は、紙の画像を1画素ずつ Python で数え、字の幅を毎回測り直すので、1答案に20秒ほどかかる。ここでは同じ数を numpy の
表引きで出す関数に差し替える。engine/ のファイルは変えない。どの関数も、元の関数と同じ値を返すこと（`test_fast_engine.py`）。
"""
from __future__ import annotations

import functools
import hashlib

import numpy as np

RULE = 2        # 罫線の上下、この画素までは筆跡に数えない（道具の決まり）


def _pixels(gray) -> np.ndarray:
    """`灰色` の画素を、写さずに表にする。"""
    found = getattr(gray, "_表", None)
    if found is None:
        found = gray._表 = np.frombuffer(gray.s, dtype=np.uint8)[:gray.w * gray.h].reshape(gray.h, gray.w)
    return found


def _rule_rows(page, line) -> np.ndarray:
    """画素の列ごとの、罫線の y。`int()` と同じく 0 の方へ切り捨てる。"""
    w, h = page.g.w, page.g.h
    return np.trunc((line[0] + line[1] * (np.arange(w) / w)) * h).astype(np.int64)


def _without_rules(page, mask: np.ndarray, margin: int) -> np.ndarray:
    """罫線の ±margin 画素と、マス目・スキャンの筋の縦線を消す。"""
    h, w = mask.shape
    columns = np.arange(w)
    for line in page.罫線:
        at = _rule_rows(page, line)
        for d in range(-margin, margin + 1):
            y = at + d
            ok = (y >= 0) & (y < h)
            mask[y[ok], columns[ok]] = False
    for x, spans in page.縦線.items():
        if 0 <= x < w:
            for a, b in spans:
                mask[max(0, a):max(0, b + 1), x] = False
    return mask


def _summed(mask: np.ndarray) -> np.ndarray:
    out = np.zeros((mask.shape[0] + 1, mask.shape[1] + 1), dtype=np.int32)
    inner = out[1:, 1:]
    np.cumsum(mask, axis=1, dtype=np.int32, out=inner)
    np.cumsum(inner, axis=0, out=inner)
    return out


def _count(table: np.ndarray, x0: int, y0: int, x1: int, y1: int) -> int:
    if x1 <= x0 or y1 <= y0:
        return 0
    return int(table[y1, x1] - table[y0, x1] - table[y1, x0] + table[y0, x0])


def _table(page, name: str, make) -> np.ndarray:
    """1ページに1回だけ作る表。罫線と縦線の数が変わったら作り直す。"""
    key = (len(page.罫線), sum(map(len, page.縦線.values())))
    tables = page.__dict__.setdefault("_数の表", {})
    if tables.get(name, (None,))[0] != key:
        tables[name] = (key, make())
    return tables[name][1]


def _ink(page) -> np.ndarray:
    return _table(page, "黒", lambda: _summed(_without_rules(page, _pixels(page.g) < 128, RULE)))


def _pencil(page) -> np.ndarray:
    def make():
        a = _pixels(page.g)
        dark, near = a < 128, np.zeros(a.shape, dtype=bool)
        h, w = a.shape
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                near[max(0, dy):h + min(0, dy), max(0, dx):w + min(0, dx)] |= \
                    dark[max(0, -dy):h + min(0, -dy), max(0, -dx):w + min(0, -dx)]
        return _summed(_without_rules(page, (a >= 128) & (a < 200) & ~near, 4))
    return _table(page, "鉛筆", make)


def _patch_page(cls) -> None:
    slow_pencil, slow_lines, slow_rows, slow_row = cls.薄い鉛筆, cls.横線, cls.行たちの黒, cls.行に黒
    # 紙の左右からはみ出す範囲は、元の道具の数え方（隣の行の画素を読む）に任せる
    outside = lambda page, x0, x1: int(x0 * page.k) < 0 or int(x1 * page.k) > page.g.w

    def スキャンの縦の筋(self) -> list:
        g = self.g
        a, b = int(0.12 * g.w), int(0.88 * g.w)
        dark = (_pixels(g)[0:g.h:3, a:b] < 128).sum(0)
        runs, out = [], []
        for x in (a + np.flatnonzero(dark >= 0.6 * (g.h / 3))).tolist():
            if runs and x - runs[-1][-1] <= 1:
                runs[-1].append(x)
            else:
                runs.append([x])
        for c in runs:
            if len(c) <= 4:
                out += list(range(c[0] - 1, c[-1] + 2))
        return out

    def 黒(self, r) -> int:
        k = self.k
        x0, x1, y0, y1 = int(r.x0 * k), int(r.x1 * k), int(r.y0 * k), int(r.y1 * k)
        if x0 < 0 or y0 < 0 or x1 >= self.g.w or y1 >= self.g.h:
            return 10 ** 9
        return _count(_ink(self), x0, y0, x1, y1)

    def 薄い鉛筆(self, r, 縁: int = 4, 近さ: int = 2) -> int:
        if (縁, 近さ) != (4, 2):
            return slow_pencil(self, r, 縁, 近さ)
        g, k = self.g, self.k
        return _count(_pencil(self), max(0, int(r.x0 * k)), max(0, int(r.y0 * k)), min(g.w, int(r.x1 * k)), min(g.h, int(r.y1 * k)))

    def 横線(self, r) -> list:
        if outside(self, r.x0, r.x1):
            return slow_lines(self, r)
        k, g = self.k, self.g
        xs = np.arange(int(r.x0 * k), int(r.x1 * k), 2)
        y0, y1 = max(0, int(r.y0 * k)), min(g.h, int(r.y1 * k))
        out: list = []
        if not len(xs) or y1 <= y0:
            return out
        dark = (_pixels(g)[y0:y1][:, xs] < 128).sum(1)
        for y in (y0 + np.flatnonzero(dark > 0.3 * len(xs))).tolist():
            q = y / k
            if not out or q - out[-1] > 2:
                out.append(q)
        return out

    def 行たちの黒(self, 行たち, x0: float, x1: float) -> tuple[int, float]:
        if outside(self, x0, x1):
            return slow_rows(self, 行たち, x0, x1)
        k, g = self.k, self.g
        a, b = int(x0 * k), int(x1 * k)
        ys = sorted({yy for y in 行たち for yy in range(int(y * k), int((y + 1) * k)) if 0 <= yy < g.h})
        if b <= a or not ys:
            return 0, 0.0
        per = (_pixels(g)[ys, a:b] < 128).sum(0)
        return int(per.sum()), int((per > 0).sum()) / (b - a)

    def 行に黒(self, y_pt: float, x0: float, x1: float) -> bool:
        if outside(self, x0, x1):
            return slow_row(self, y_pt, x0, x1)
        k, g = self.k, self.g
        y = int(y_pt * k)
        if y >= g.h:
            return True
        middle = (x0 + x1) / 2 / self.W
        if any(abs(y - int((L[0] + L[1] * middle) * g.h)) <= RULE for L in self.罫線):
            return False
        a, b = int(x0 * k), int(x1 * k)
        n = len(range(a, b, 2))
        near = (_pixels(g)[max(0, y - 2):y + 3, a:b:2] < 128).sum(1).tolist()
        here = near[y - max(0, y - 2)]
        return not any(v > 0.3 * n for v in near) and here > 1

    for made in (スキャンの縦の筋, 黒, 薄い鉛筆, 横線, 行たちの黒, 行に黒):
        setattr(cls, made.__name__, made)


def _patch_fonts(parts) -> None:
    """1字の幅は変わらないので覚える。足す順も掛ける所も `Font.text_length` と同じにして、同じ小数を返す。"""
    parts.別の字体の名 = functools.lru_cache(maxsize=None)(parts.別の字体の名)
    slow = parts.混ぜた字体.text_length

    def text_length(self, s, fontsize=11, *args, **options):
        if args or options:
            return slow(self, s, fontsize, *args, **options)
        widths = self.__dict__.setdefault("_幅", {})
        total = 0
        for c in s:
            w = widths.get(c)
            if w is None:
                w = widths[c] = False if parts.別の字体で刷る字(c) else self.zen.text_length(c, 1)
            if w is False:
                return slow(self, s, fontsize)
            total += w
        return total * fontsize
    parts.混ぜた字体.text_length = text_length


def _patch_widths() -> None:
    """字体を紙に入れるたびに、全部の字の幅の表が作り直される。字体の中身が同じなら、前の表を使う。"""
    import pymupdf
    slow = pymupdf.Document._get_char_widths
    if getattr(slow, "_速い", False):
        return
    known: dict = {}

    def widths(self, xref, bfname, ext, ordering, limit, idx=0):
        try:
            content = self.extract_font(xref)[3] if ordering < 0 else b""
        except Exception:
            content = b""
        if not content:
            return slow(self, xref, bfname, ext, ordering, limit, idx)
        key = (hashlib.sha1(content).digest(), bfname, ext, limit, idx)
        if key not in known:
            known[key] = slow(self, xref, bfname, ext, ordering, limit, idx)
        return list(known[key])
    widths._速い = True
    pymupdf.Document._get_char_widths = widths


def speed_up(layout) -> None:
    """`答案のページを組む` の道具に、速い関数を入れる。1つの道具に1回だけ。"""
    if not getattr(layout, "_速い", False):
        layout._速い = True
        _patch_widths()
        _patch_page(layout.ページの絵)
        if not getattr(layout.部品, "_速い", False):
            layout.部品._速い = True
            _patch_fonts(layout.部品)
