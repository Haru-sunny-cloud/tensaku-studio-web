"""ざっくりしたドラッグを、筆跡に沿った下線に直す。

流れ: 欄を決める → 行を決める → 行を平らにして印刷を消す → 筆跡の塊 → 語にまとめる
      → 範囲を選ぶ → 下線の高さ。
主役は筆跡の画素。OCR は「どの塊までが1語か」の判断にだけ使い、OCR の座標を下線の端には使わない。
OCR が無効・未完了でも、隙間だけの区切りで必ず答えを返す。

返り値は docs/architecture_contract.md の SnapResponse・PageUnits・LineUnits と同じ形の dict。
"""
from __future__ import annotations

import difflib
import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import cv2
import numpy as np

from ..overhang import row_extents
from .ocr_engine import (
    CANDIDATE_SCORE,
    PRIORITY_DRAG,
    PRIORITY_VISIBLE,
    OcrChar,
    OcrEngine,
    OcrResult,
)
from .page_cache import ByteLRU, PageCache, get_page_cache

# ---- 定数（200dpi の画素。architecture_contract.md §5） ----
INK = 128
RULE_TOP, RULE_BOTTOM = 8, 4  # 罫線から除く幅
JOIN = 3  # これ以下の切れ目はつなぐ
MIN_INK = 3
GAP = 4  # 筆跡の下端から下線まで
ROW_COVER = 0.15
ROW_REACH = 0.2  # ドラッグの上端・下端が行の中心にここまで近ければ、届いたとみなす（隣の行との間隔の割合・約 6〜9pt）
WORD_COVER = 0.5
ASSIGN_COST = 0.4
SAME_END = 1.0  # 打った文から求めた下線の端が、いまの端とこれより近ければ同じとみる（行の高さの倍数）
UNDERLINED_COST, EDGE_NEAR = 3.0, 0.2  # 引いてある下線の語を決める時だけ許す費用と、端のずれ（行の高さの倍数）
READABLE = 0.8  # 読み取りの確かさがこれ以上の英文だけ、答案の文の下書きに使う
NO_INK_OFFSET = -0.004
JOINED = 1.15  # 日本語の塊がこれより長ければ（行の高さの倍数）、2字以上の続け字とみなす
FIELD_COVER = 0.85  # これ以上囲んだら「答案全体」も候補に出す
NEAR_FIELD = 0.02  # 欄の外をクリックしても、この近さなら当たりとする（ページ割合）
SIDE = 0.01  # 欄の左右の外へ見る幅（ページ割合）
OVERRUN = 0.05  # 行末が欄の右へはみ出した字を見る幅
EXCLUDE_PAD = 10  # 墨に数えない枠の外側の余り（枠は印刷の線の内側に置いてあるので、線ごと消す）
STRIP_PAD = 20  # OCR の切り抜きの左右の余白
AGREE = 8  # 2つの区切りの端が一致したとみなす差（約1mm）

Script = Literal["en", "ja", "mixed"]
Px = tuple[int, int]  # 行の帯の中の列。両端を含む

_JA = re.compile(r"[ぁ-んァ-ヶ一-龥々]")
_EN = re.compile(r"[A-Za-z]")
_ILLEGIBLE = "〓"
_PLAIN = str.maketrans("ıøØłŁđĐ", "ioOlLdD")  # 分けても普通の字にならない物
_CHAR_WIDTH = {
    **{c: 0.55 for c in "iljtf!|1"},
    **{c: 1.5 for c in "mwMW"},
    **{c: 1.15 for c in "ABCDEFGHKLNOPQRSTUVXYZ"},
    **{c: 0.25 for c in ".,;:'’‘"},
    **{c: 0.5 for c in "“”\"-–—/"},
}


# ======================================================================
# 行の帯と筆跡の塊
# ======================================================================

@dataclass(frozen=True)
class RowInk:
    """下の罫線を基準に平らにした1行。段 r は罫線から r - height 画素の高さ。"""

    packed: np.ndarray
    height: int
    width: int
    left: int  # 列 0 のページ上の画素
    page_w: int
    page_h: int
    bottom: tuple[float, float]
    top: tuple[float, float]
    atoms: tuple[Px, ...]
    core: tuple[int, int]  # 墨の芯（段）
    is_grid: bool

    @property
    def mask(self) -> np.ndarray:
        return np.unpackbits(self.packed, axis=1, count=self.width).astype(bool)

    def x(self, col: float) -> float:
        return (self.left + col) / self.page_w

    def col(self, x: float) -> float:
        return x * self.page_w - self.left

    def span(self, a: int, b: int) -> list[float]:
        return [self.x(a), self.x(b + 1)]

    def core_y(self, x: float) -> tuple[float, float]:
        """x の所での芯の上端と下端（ページ割合）。"""
        base = self.bottom[0] + self.bottom[1] * x
        return (base + (self.core[0] - self.height) / self.page_h,
                base + (self.core[1] + 1 - self.height) / self.page_h)


def ink_threshold(region: np.ndarray) -> float:
    """墨のしきい。薄い鉛筆の欄だけ、紙の明るさの 75% まで上げる。"""
    if region.size == 0 or int((region < INK).sum()) >= 200:
        return INK
    faint = 0.75 * float(np.median(region))
    return faint if faint > INK and int((region < faint).sum()) >= 400 else INK


def flatten(gray: np.ndarray, top: Sequence[float], bottom: Sequence[float], x0: int, x1: int,
            height: int | None = None, below: int = 0) -> tuple[np.ndarray, np.ndarray, int]:
    """下の罫線が水平になるように列ごとにずらした灰色の帯。→ (帯, 列ごとの上の罫線の段, 高さ)

    below: 罫線より下に足す段の数。
    """
    H, W = gray.shape
    cols = np.arange(x0, x1)
    fx = cols / W
    yb = np.rint((bottom[0] + bottom[1] * fx) * H).astype(int)
    yt = np.rint((top[0] + top[1] * fx) * H).astype(int)
    h = height or max(1, int(np.median(yb - yt)))
    ys = yb[None, :] - h + np.arange(h + below)[:, None]
    band = np.where((ys >= 0) & (ys < H), gray[np.clip(ys, 0, H - 1), cols[None, :]], 255)
    return band.astype(np.uint8), h - (yb - yt), h


def _runs(on: np.ndarray, join: int = 1) -> list[Px]:
    """True の列の続き。次の列との差が join 以下ならつなぐ。"""
    idx = np.flatnonzero(on)
    if idx.size == 0:
        return []
    cut = np.flatnonzero(np.diff(idx) > join)
    return list(zip(idx[np.r_[0, cut + 1]].tolist(), idx[np.r_[cut, idx.size - 1]].tolist()))


def _slanted_edges(mask: np.ndarray, tall: np.ndarray, near: np.ndarray) -> np.ndarray:
    """欄の左右の際で、傾いて2〜3列に分かれた印刷の縦線の列。"""
    out = np.zeros(mask.shape[1], bool)
    for a in np.flatnonzero(near[:-1]):
        window = slice(a, min(a + 3, mask.shape[1]))
        if near[window].all() and mask[:, window].any(1).sum() >= 0.9 * tall[window].max():
            out[window] |= mask[:, window].any(0)
    return out


def _rule_left(gray: np.ndarray, bottom: Sequence[float], x0: int, x1: int) -> int | None:
    """下の罫線の印刷が始まる列（x0 からの差）。行頭に「It is」などの印刷がある行で使う。"""
    H, W = gray.shape
    cols = np.arange(x0, x1)
    yc = np.rint((bottom[0] + bottom[1] * cols / W) * H).astype(int)
    ys = np.clip(yc[None, :] + np.arange(-3, 4)[:, None], 0, H - 1)
    on = (gray[ys, cols[None, :]] < 160).any(0)
    runs = [r for r in _runs(on, 14) if r[1] - r[0] >= 0.25 * (x1 - x0)]
    return runs[0][0] if runs else None


def build_row(gray: np.ndarray, box: Sequence[float], top: Sequence[float], bottom: Sequence[float],
              exclude: Iterable[Sequence[float]] = ()) -> RowInk:
    """1行の帯・塊・芯を作る。exclude は墨に数えない枠（得点欄・小問番号など）。"""
    H, W = gray.shape
    x0 = max(0, int(round((box[0] - SIDE) * W)))
    x1 = min(W, int(round(min(0.97, box[2] + OVERRUN) * W)))
    x1 = max(x1, x0 + 2)
    band, rule_top, h = flatten(gray, top, bottom, x0, x1)
    rows = np.arange(h)[:, None]
    lo, hi = rule_top + RULE_TOP, h - RULE_BOTTOM
    inside = (rows >= lo[None, :]) & (rows < hi)
    mask = (band < ink_threshold(band)) & inside
    tall = np.maximum(1, hi - np.maximum(lo, 0))

    cols = np.arange(x0, x1)
    yb = np.rint((bottom[0] + bottom[1] * cols / W) * H).astype(int)
    for ex in exclude:
        in_x = (cols >= ex[0] * W - EXCLUDE_PAD) & (cols <= ex[2] * W + EXCLUDE_PAD)
        if in_x.any():
            y = yb[None, :] - h + rows
            mask &= ~(in_x[None, :] & (y >= ex[1] * H - EXCLUDE_PAD) & (y <= ex[3] * H + EXCLUDE_PAD))

    count = mask.sum(0)
    lines = count >= 0.9 * tall
    grid = _grid_cells(lines, h)
    near = np.minimum(abs(cols / W - box[0]), abs(cols / W - box[2])) <= 0.012
    lines |= _slanted_edges(mask, tall, near)
    mask[:, lines] = False

    atoms = _atoms(mask, lo, hi, h)
    left, right = box[0] * W - x0 - 6, box[2] * W - x0 + 6
    atoms = [a for a in atoms if a[1] > left and a[0] < right]
    if grid:
        atoms = _cell_atoms(mask, grid)
    else:
        start = _rule_left(gray, bottom, x0, x1)
        if start is not None:  # 罫線の始まりより完全に左の墨は、行頭の印刷
            kept = [a for a in atoms if a[1] >= start - 2]
            atoms = kept or atoms

    used = np.zeros(mask.shape[1], bool)
    for a, b in atoms:
        used[a:b + 1] = True
    per_row = (mask & used).sum(1)
    if per_row.sum():
        cum = np.cumsum(per_row) / per_row.sum()
        core = (int(np.searchsorted(cum, 0.10)), int(np.searchsorted(cum, 0.90)))
    else:
        core = (int(0.35 * h), int(0.9 * h))
    return RowInk(np.packbits(mask, axis=1), h, mask.shape[1], x0, W, H,
                  (float(bottom[0]), float(bottom[1])), (float(top[0]), float(top[1])),
                  tuple(atoms), core, bool(grid))


def _atoms(mask: np.ndarray, lo: np.ndarray, hi: int, h: int) -> list[Px]:
    """筆跡の塊。上の行から垂れた尾、3画素未満のごみ、右の離れたごみを除く。"""
    on = mask.any(0)
    first, last = mask.argmax(0), mask.shape[0] - 1 - mask[::-1].argmax(0)
    keep = on.copy()
    for a, b in _runs(on):
        size = max(1, hi - int(lo[a:b + 1].min()))
        up = (first[a:b + 1] - lo[a:b + 1]).min() / size
        down = (last[a:b + 1] - lo[a:b + 1]).max() / size
        if up <= 0.05 and down < 0.5:
            keep[a:b + 1] = False
    count = mask.sum(0)
    out = [(a, b) for a, b in _runs(keep, JOIN) if count[a:b + 1].sum() >= MIN_INK]
    while len(out) > 1:
        (_, prev), (a, b) = out[-2], out[-1]
        if a - prev > 0.5 * h and count[a:b + 1].sum() < 60:
            out.pop()
        else:
            break
    return out


def _grid_cells(lines: np.ndarray, h: int) -> list[Px]:
    """等しい間隔の縦線が4本以上あればマス目。マスの内側の列を返す。"""
    centers = [(a + b) / 2 for a, b in _runs(lines, 2)]
    if len(centers) < 4:
        return []
    gaps = np.diff(centers)
    pitch = float(np.median(gaps))
    if not 0.4 * h <= pitch <= 1.8 * h or np.mean(abs(gaps - pitch) <= 0.15 * pitch) < 0.6:
        return []
    cells: list[Px] = []
    for a, b in zip(centers, centers[1:]):
        n = max(1, round((b - a) / pitch))  # 縦線が途切れた所は等分する
        for i in range(n):
            cells.append((int(a + i * (b - a) / n) + 3, int(a + (i + 1) * (b - a) / n) - 3))
    return cells


def _cell_atoms(mask: np.ndarray, cells: list[Px]) -> list[Px]:
    return [(a, b) for a, b in cells if mask[:, a:b + 1].sum() >= 20]


def split_blob(row: RowInk, atom: Px) -> list[Px]:
    """続け字で行全体が1塊になったとき、墨の薄い縦の谷で仮に切る。"""
    a, b = atom
    ink = np.convolve(row.mask[:, a:b + 1].sum(0).astype(float), np.ones(5) / 5, "same")
    step, out, start = max(6, int(0.6 * row.height)), [], 0
    while len(ink) - start > 1.6 * step:
        lo, hi = start + step // 2, min(start + step + step // 2, len(ink) - 1)
        cut = lo + int(np.argmin(ink[lo:hi]))
        out.append((a + start, a + cut - 1))
        start = cut
    out.append((a + start, b))
    return out


def split_note(row: RowInk, atoms: Sequence[Px]) -> list[Px]:
    """行の上に書き足した字が、下の字どうしをつないだ塊を、下の字だけの切れ目で分ける。

    字の高さは行ごとに、塊の上端の中央値で決める。ほぼ1字分は上まで墨があり、2字ほどの幅がある塊だけを見る
    （濁点や背の高い字は分けない）。書き足しだけの列は、どの字にも入れない。
    """
    if len(atoms) < 4:
        return list(atoms)
    mask = row.mask
    first = mask.argmax(0)
    has = mask.any(0)
    tops = [int(first[a:b + 1][has[a:b + 1]].min()) for a, b in atoms]
    line = int(np.median(tops))
    tall = row.core[1] - line       # 字の高さ
    out: list[Px] = []
    for (a, b), top in zip(atoms, tops):
        body = line + tall // 3       # 書き足しの印の先が、字の頭の間まで入ることがある
        parts = [(a, b)]
        if top < line - 0.8 * tall and b + 1 - a > 1.8 * tall:
            under = mask[body:, a:b + 1]
            parts = [(a + p, a + q) for p, q in _runs(under.any(0), JOIN) if under[:, p:q + 1].sum() >= MIN_INK]
        out += parts if len(parts) > 1 else [(a, b)]
    return out


# ======================================================================
# 語にまとめる
# ======================================================================

def gap_words(atoms: Sequence[Px], h: float) -> list[Px]:
    """隙間だけで語に分ける。「字の間」と「語の間」が2群に分かれればその境、だめなら 0.18h。"""
    if len(atoms) < 2:
        return list(atoms)
    gaps = np.array([b[0] - a[1] for a, b in zip(atoms, atoms[1:])], float)
    v = np.sort(np.log(gaps + 1))
    total = v.var() + 1e-9
    best, cut = 0.0, None
    for i in range(1, len(v)):
        lo, hi = v[:i], v[i:]
        s = len(lo) * len(hi) / len(v) ** 2 * (hi.mean() - lo.mean()) ** 2
        if s > best:
            best, cut = s, (v[i - 1] + v[i]) / 2
    threshold = 0.18 * h
    if cut is not None and best / total >= 0.6 and len(gaps) >= 4:
        threshold = float(np.clip(np.exp(cut) - 1, 0.10 * h, 0.32 * h))
    out = [list(atoms[0])]
    for atom, gap in zip(atoms[1:], gaps):
        if gap < threshold:
            out[-1][1] = atom[1]
        else:
            out.append(list(atom))
    return [(a, b) for a, b in out]


def bracket_words(row: RowInk) -> list[Px]:
    """生徒がカッコを書き込んだ印刷の英文。カッコは語より背が高いので外し、残りを隙間で語に分ける。カッコも1つの塊として選べる。

    カッコは語の間に書かれるので、そのまま隙間を見ると「been<how」のように前後の語がつながる。
    """
    n, label, stats, _ = cv2.connectedComponentsWithStats(row.mask.astype(np.uint8), connectivity=8)
    height = stats[1:, cv2.CC_STAT_HEIGHT]
    letters = height[(stats[1:, cv2.CC_STAT_AREA] >= MIN_INK) & (height > 0.12 * row.height)]
    if len(letters) < 4:
        return gap_words(row.atoms, row.height)
    tall = 1 + np.flatnonzero(height > 1.4 * np.percentile(letters, 75))
    first, last = row.atoms[0][0], row.atoms[-1][1]
    marks = [(int(stats[k, cv2.CC_STAT_LEFT]), int(stats[k, cv2.CC_STAT_LEFT] + stats[k, cv2.CC_STAT_WIDTH] - 1)) for k in tall]
    marks = sorted(m for m in marks if first <= m[0] and m[1] <= last)
    if not marks:
        return gap_words(row.atoms, row.height)
    rest = row.mask & ~np.isin(label, tall)
    count = rest.sum(0)
    atoms = [(a, b) for a, b in _runs(rest.any(0), JOIN) if first <= a and b <= last and count[a:b + 1].sum() >= MIN_INK]
    out: list[Px] = list(marks)
    middle = [(a + b) / 2 for a, b in marks]
    for a, b in gap_words(atoms, row.height) if atoms else []:       # 語の境は行全体の隙間で決め、カッコの所では必ず切る
        parts: list[list[Px]] = [[]]
        inside = [t for t in atoms if a <= t[0] and t[1] <= b]
        for t in inside:
            if parts[-1] and any(parts[-1][-1][1] - 2 <= m <= t[0] + 2 for m in middle):
                parts.append([])
            parts[-1].append(t)
        out += [(part[0][0], part[-1][1]) for part in parts]
    return sorted(out)


def assign_words(atoms: Sequence[Px], words: Sequence[str]) -> tuple[list[Px], float] | None:
    """行の全語を、左から順に塊の続きへ割り当てる（動的計画法）。→ (語ごとの左右, 費用の平均)

    借りるのは語の数とおおよその長さだけなので、つづりを読み違えても境目は動きにくい。
    """
    n, m = len(atoms), len(words)
    if m == 0 or n < m:
        return None
    width = [max(0.25, sum(_CHAR_WIDTH.get(c, 1.0) for c in w)) for w in words]
    unit = sum(b - a for a, b in atoms) / sum(width)
    if unit <= 0:
        return None
    want = [max(1.0, w) * unit * 1.12 for w in width]
    gaps = [atoms[i + 1][0] - atoms[i][1] for i in range(n - 1)]
    edge = max(1, sorted(gaps, reverse=True)[min(m - 2, len(gaps) - 1)]) if m > 1 else 1
    inf = float("inf")
    best = [[inf] * (n + 1) for _ in range(m + 1)]
    back = [[0] * (n + 1) for _ in range(m + 1)]
    best[0][0] = 0.0
    for i in range(1, m + 1):
        for j in range(i, n - (m - i) + 1):
            inner = 0.0
            for k in range(j - 1, i - 2, -1):  # 塊 k〜j-1 を語 i にする
                if k < j - 1:
                    inner = max(inner, gaps[k])
                w = atoms[j - 1][1] - atoms[k][0]
                if w > want[i - 1] * 3.2:
                    break
                if best[i - 1][k] == inf:
                    continue
                cost = ((w - want[i - 1]) / (0.45 * want[i - 1] + 0.6 * unit)) ** 2
                cost += 10 * max(0.0, inner / edge - 0.55) ** 2
                if j < n:
                    cost += 6 * max(0.0, 1 - gaps[j - 1] / edge) ** 2
                if best[i - 1][k] + cost < best[i][j]:
                    best[i][j], back[i][j] = best[i - 1][k] + cost, k
    if best[m][n] == inf:
        return None
    out, j = [], n
    for i in range(m, 0, -1):
        k = back[i][j]
        out.append((atoms[k][0], atoms[j - 1][1]))
        j = k
    return out[::-1], best[m][n] / m


# ======================================================================
# 範囲を選ぶ・下線の高さ
# ======================================================================

def select_words(units: Sequence[Px], x0: float, x1: float, cover: float = WORD_COVER) -> tuple[int, int]:
    """幅の半分以上なぞった最初の語から最後の語まで。なければ、重なりが最大の1語。"""
    cov = [max(0.0, min(b + 1, x1) - max(a, x0)) / (b + 1 - a) for a, b in units]
    hit = [i for i, c in enumerate(cov) if c >= cover]
    if not hit:
        def rank(i: int) -> tuple[float, float]:
            a, b = units[i]
            away = max(a - x1, x0 - b, 0.0)
            return cov[i] * (b + 1 - a), -away
        hit = [max(range(len(units)), key=rank)]
    return hit[0], hit[-1]


def _is_mark(row: RowInk, mask: np.ndarray, atom: Px) -> bool:
    """句読点らしい塊: 幅が 0.22h 未満で、帯の下半分だけにある。"""
    a, b = atom
    return b + 1 - a < 0.22 * row.height and not mask[: row.height // 2, a:b + 1].any()


def select_atoms(row: RowInk, units: Sequence[Px], x0: float, x1: float) -> tuple[int, int]:
    """字の塊。左右の端を別々に、いちばん合う塊の端へ寄せる。"""
    if x1 - x0 < 2:  # クリック
        i = min(range(len(units)), key=lambda k: max(units[k][0] - x0, x0 - units[k][1], 0.0))
        return i, i
    h, mask, n = row.height, row.mask, len(units)
    marks = [_is_mark(row, mask, u) for u in units]
    gap = [units[i + 1][0] - units[i][1] for i in range(n - 1)]

    def left(i: int) -> float:
        space = min(gap[i - 1] if i else 0.5 * h, 0.5 * h)
        return (abs(units[i][0] - x0) - 0.5 * space
                - 0.1 * h * (i > 0 and marks[i - 1]) + 0.1 * h * marks[i])

    def right(i: int) -> float:
        space = min(gap[i] if i < n - 1 else 0.5 * h, 0.5 * h)
        return abs(units[i][1] + 1 - x1) - 0.5 * space - 0.1 * h * (i < n - 1 and marks[i + 1])

    i, j = min(range(n), key=left), min(range(n), key=right)
    if i <= j:
        return i, j
    # 両端が入れ違ったら、なぞった範囲といちばん重なる1つ
    return select_words([units[k] for k in range(n)], x0, x1, cover=2.0)


def underline_offset(row: RowInk, a: float, b: float) -> float:
    """列 a〜b の筆跡の下端の80%点のすぐ下。下の罫線からの差（ページ割合、負＝上）。"""
    lo, hi = max(0, int(a)), min(row.width, int(b) + 1)
    sub = row.mask[:, lo:hi]
    has = sub.any(0) if sub.size else np.zeros(0, bool)
    if not has.any():
        return NO_INK_OFFSET
    low = sub.shape[0] - 1 - sub[::-1].argmax(0)[has] - row.height
    d = int(np.sort(low)[int(len(low) * 0.8)])
    deep = int(low.max())
    # 「ア」のように横棒が広い字は、80%点だと下線が横棒に重なる。1字ほどの範囲に限って最下点を使う
    # （広い範囲で使うと g・y の尾で下がりすぎる）。
    if deep - d > 0.15 * row.height and hi - lo <= 1.3 * row.height:
        under = np.flatnonzero(low > d + 0.15 * row.height)
        if len(under) >= 3 and under[-1] - under[0] == len(under) - 1:
            d = deep
    return min(d + GAP, -1) / row.page_h


# ======================================================================
# 行の読み
# ======================================================================

@dataclass
class Line:
    """欄の1行を、選択に使える形にした物。"""

    field: dict
    index: int
    row: RowInk
    script: Script
    source: Literal["transcript", "ocr", "ink"]
    units: list[Px]
    ink_units: list[Px]
    words: list[str] | None  # units と1対1の語（文から割り当てた場合）
    transcript: str | None
    ocr: OcrResult | None
    ocr_pending: bool
    single_blob: bool

    def as_units(self) -> dict:
        return {
            "field_id": self.field["id"],
            "line": self.index,
            "script": self.script,
            "source": self.source,
            "units": [self.row.span(*u) for u in self.units],
            "atoms": [self.row.span(*a) for a in self.row.atoms],
        }


def _strip_cols(row: RowInk) -> Px:
    """OCR に渡す切り抜きの左右（帯の列。右端は含まない）。"""
    return row.atoms[0][0] - STRIP_PAD, row.atoms[-1][1] + 1 + STRIP_PAD


def ocr_strip(gray: np.ndarray, row: RowInk) -> np.ndarray | None:
    """OCR に渡す切り抜き。罫線を消し、筆跡の高さに詰め、軽くぼかす。左右は白い余白にする。"""
    if not row.atoms:
        return None
    a, b = row.atoms[0][0], row.atoms[-1][1] + 1
    h, below = row.height, int(0.22 * row.height)
    band, rule_top, _ = flatten(gray, row.top, row.bottom, row.left + a, row.left + b, h, below)
    r = np.arange(band.shape[0])[:, None]
    # 罫線をまたぐ字の画（縦に長く続く墨）は残し、罫線の所の薄い墨だけを消す
    stroke = cv2.morphologyEx((band < 160).astype(np.uint8), cv2.MORPH_OPEN, np.ones((9, 1), np.uint8)) > 0
    rules = (abs(r - rule_top[None, :]) <= 5) | (abs(r - h) <= 5)
    band[rules & ~stroke] = 255
    used = np.flatnonzero(row.mask[:, a:b].any(1))
    band = band[max(0, int(used[0]) - 6): int(used[-1]) + int(0.18 * h)]
    band = np.pad(band, ((0, 0), (STRIP_PAD, STRIP_PAD)), constant_values=255)
    return cv2.GaussianBlur(band, (5, 5), 0)


def plain_letters(ocr: OcrResult) -> OcrResult:
    """英文と読めた行の、アクセント付きの字を普通の字にする（píano → piano）。手書きの点や汚れを、印と読み違えた物。字の数は変えない。"""
    if text_script(ocr.text) != "en":
        return ocr

    def plain(c: str) -> str:
        base = unicodedata.normalize("NFD", c)[0]
        return base if base.isascii() and base.isalpha() else c.translate(_PLAIN)
    return OcrResult("".join(map(plain, ocr.text)), ocr.score, tuple(OcrChar(plain(c.char), c.x, c.score) for c in ocr.chars))


def text_script(text: str) -> Script | None:
    if _JA.search(text):
        return "ja"
    return "en" if _EN.search(text) else None


def ink_script(rows: Iterable[RowInk]) -> Script:
    """文が何もないときの見当。日本語は語の幅が狭く（1字ずつ離れ）、縦に重なる画が多い。"""
    total = weight = 0.0
    for row in rows:
        if not row.atoms:
            continue
        length = (row.atoms[-1][1] - row.atoms[0][0]) / row.height
        words = gap_words(row.atoms, row.height)
        width = float(np.median([b - a for a, b in words])) / row.height
        sub = np.concatenate([row.mask[:, a:b + 1] for a, b in row.atoms], axis=1).astype(np.int8)
        strokes = float((np.diff(sub, axis=0) == 1).sum()) / sub.shape[1]
        total += length * ((0.5 - width) + (strokes - 1.82))
        weight += length
    return "ja" if weight >= 1.5 and total > 0 else "en"


class SnapEngine:
    """スナップの窓口。欄は contract の Field と同じ形の dict（id・role・page・box・rows など）で受け取る。"""

    def __init__(self, cache: PageCache | None = None, ocr: OcrEngine | None = None):
        self._cache = cache or get_page_cache()
        self._ocr = ocr or OcrEngine.get()
        self._rows = ByteLRU(12 * 1024 * 1024, lambda r: int(r.packed.nbytes) + 2048)

    # ---- 公開 ----

    def page_units(self, pdf: str | Path, page: int, fields: Sequence[dict], *,
                   use_ocr: bool = True, ocr_wait: float = 0.0, doc_key: str | None = None) -> dict:
        """1ページの全行の語と塊（PageUnits）。画面のホバーとドラッグ中の点灯に使う。"""
        ctx = _Context(self, pdf, page, fields, use_ocr, ocr_wait, doc_key, PRIORITY_VISIBLE)
        lines = [ctx.line(f, i) for f in ctx.answers for i in range(len(f["rows"]))]
        return {
            "page": page,
            "ocr_pending": any(line.ocr_pending for line in lines),
            "lines": [line.as_units() for line in lines],
            "extents": [{"field_id": f["id"], "line": i, "x": x} for f in ctx.answers for i, x in enumerate(row_extents(
                ctx.gray, f["box"], [(r["top"], r["bottom"]) for r in f["rows"]],
                [o["box"] for o in fields if o["page"] == page and not o.get("deleted") and o["id"] != f["id"]]))],
        }

    def read_field(self, pdf: str | Path, field: dict, fields: Sequence[dict], *, wait: float = 8.0,
                   doc_key: str | None = None) -> list[dict]:
        """欄の各行を英文として読んだ下書き。日本語の手書きは当てにならないので返さない。"""
        ctx = _Context(self, pdf, field["page"], fields, True, wait, doc_key, PRIORITY_DRAG)
        found = [ctx.line(field, i).ocr for i in range(len(field["rows"]))]
        return [{"field_id": field["id"], "line": i, "text": got.text.strip()} for i, got in enumerate(found)
                if got is not None and got.text.strip() and got.score >= READABLE and text_script(got.text) == "en"]

    def chars_of(self, pdf: str | Path, field: dict, spans: Sequence[dict], fields: Sequence[dict], *,
                 doc_key: str | None = None) -> list[list[int] | None]:
        """答案の文を打った後に、もう引いてある下線が何字目から何字目までかを求める。文のない行は None。"""
        ctx = _Context(self, pdf, field["page"], [field, *(f for f in fields if f["id"] != field["id"])], True, 5.0, doc_key, PRIORITY_DRAG)
        out: list[list[int] | None] = []
        for s in spans:
            raw = field["rows"][s["line"]].get("text") or ""
            line = ctx.line(field, s["line"]) if raw.strip() else None
            out.append(list(_chars_under(line, raw, s["x0"], s["x1"])) if line is not None and line.row.atoms else None)
        return out

    def under_letters(self, pdf: str | Path, field: dict, spans: Sequence[dict], old: Sequence[dict], fields: Sequence[dict], *,
                      doc_key: str | None = None) -> list[dict]:
        """打った文の字の番号（line・chars）を、紙の下線にする。いまの下線（old）の端がもう合っていれば、その端は動かさない。"""
        ctx = _Context(self, pdf, field["page"], [field, *(f for f in fields if f["id"] != field["id"])], True, 5.0, doc_key, PRIORITY_DRAG)
        out = []
        for s in sorted(spans, key=lambda s: s["line"]):
            line, row = ctx.line(field, s["line"]), ctx.row(field, s["line"])
            before = next((o for o in old if o["line"] == s["line"]), None)
            if not row.atoms:
                out.append(before or _raw_span(s["line"], field["box"][0], field["box"][2]))
                continue
            places = _all_places(line, field["rows"][s["line"]]["text"])[s["chars"][0]:s["chars"][1]]
            x0, x1 = row.span(min(p for p, _ in places), max(q for _, q in places))
            if before:      # 場所の見積もりは1字ほどずれることがある。人が紙に引いた端を、それだけで動かさない
                near = SAME_END * row.height / row.page_w
                x0 = before["x0"] if abs(before["x0"] - x0) <= near else x0
                x1 = before["x1"] if abs(before["x1"] - x1) <= near else x1
            if before and (x0, x1) == (before["x0"], before["x1"]) or x1 <= x0:
                out.append({**(before or _raw_span(s["line"], field["box"][0], field["box"][2])), "chars": s["chars"]})
            else:
                out.append(_span(s["line"], x0, x1, underline_offset(row, row.col(x0), row.col(x1) - 1), True, s["chars"]))
        return out

    def ink_clusters(self, pdf: str | Path, field: dict, fields: Sequence[dict] = (), *,
                     doc_key: str | None = None) -> list[dict]:
        """1つの欄の筆跡の塊の一覧（OCR は使わない）。塊ごとの墨の範囲と墨の量も返す。"""
        ctx = _Context(self, pdf, field["page"], fields or [field], False, 0.0, doc_key, PRIORITY_VISIBLE)
        out = []
        for i in range(len(field["rows"])):
            row = ctx.row(field, i)
            mask = row.mask
            clusters = []
            for a, b in row.atoms:
                sub = mask[:, a:b + 1]
                rows = np.flatnonzero(sub.any(1))
                base = row.bottom[0] + row.bottom[1] * row.x((a + b) / 2)
                x0, x1 = row.span(a, b)
                clusters.append({
                    "box": [x0, base + (int(rows[0]) - row.height) / row.page_h,
                            x1, base + (int(rows[-1]) + 1 - row.height) / row.page_h],
                    "ink": int(sub.sum()),
                })
            out.append({"field_id": field["id"], "line": i, "clusters": clusters})
        return out

    def snap(self, pdf: str | Path, page: int, rect: Sequence[float], fields: Sequence[dict], *,
             start: Sequence[float] | None = None, end: Sequence[float] | None = None,
             unit: Literal["auto", "word", "char"] = "auto", field_id: str | None = None,
             issues: Sequence[dict] = (), use_ocr: bool = True, ocr_wait: float = 0.0,
             doc_key: str | None = None) -> dict:
        """なぞった矩形を下線にする（SnapResponse）。保存はしない。

        ocr_wait: 読み終わっていない行を待つ秒数。0 なら待たず、筆跡だけで返して裏で読み始める。
        """
        rect = [min(rect[0], rect[2]), min(rect[1], rect[3]), max(rect[0], rect[2]), max(rect[1], rect[3])]
        ctx = _Context(self, pdf, page, fields, use_ocr, ocr_wait, doc_key, PRIORITY_DRAG)
        field, crowded = ctx.pick_field(rect, field_id)
        if field is None:
            return _response(None, None, "low", ["no_field"])
        reasons = ["multi_field"] if crowded else []
        if not field["rows"]:
            return _response(field, _target(field, "field", []), "low", reasons + ["no_ink"])

        picked = _pick_rows([ctx.row(field, i) for i in range(len(field["rows"]))], rect, start, end)
        ranges = _reading_ranges(picked, rect, start, end)
        lines = [ctx.line(field, i) for i in picked]
        chosen = [_choose(line, a, b, unit) for line, (a, b) in zip(lines, ranges)]
        all_units = [ctx.line(field, i).as_units() for i in range(len(field["rows"]))]
        whole = _covers_field(rect, field)

        if all(c is None for c in chosen):
            spans = [_raw_span(line.index, *_clip(rect, field)) for line in lines]
            target = _target(field, "spans", spans)
            more = [{"label": "答案全体", "target": _target(field, "field", [])}] if whole else []
            return _response(field, target, "low", reasons + ["no_ink"], alternatives=more, units=all_units)

        kept = [(line, c) for line, c in zip(lines, chosen) if c is not None]
        spans, text, source, candidates = _compose(kept)
        confidence, why = _confidence(kept)
        return _response(
            field, _target(field, "spans", spans, text, source), confidence, reasons + why,
            candidates=candidates, alternatives=_alternatives(field, kept, whole), units=all_units,
            existing=_existing(issues, field["id"], spans),
        )

    def adjust(self, pdf: str | Path, field_id: str, spans: Sequence[dict], fields: Sequence[dict], *,
               snap_to_ink: bool = True, use_ocr: bool = True, ocr_wait: float = 0.0,
               issues: Sequence[dict] = (), doc_key: str | None = None) -> dict:
        """つまみで動かした両端を受け取り、下線の高さを求め直す（SnapResponse）。区間は manual: true。

        snap_to_ink が False なら x0・x1 を1画素も動かさない。
        """
        field = next((f for f in fields if f["id"] == field_id and not f.get("deleted")), None)
        if field is None:
            return _response(None, None, "low", ["no_field"])
        ctx = _Context(self, pdf, field["page"], fields, use_ocr, ocr_wait, doc_key, PRIORITY_DRAG)
        kept: list[tuple[Line, _Choice]] = []
        out = []
        for s in sorted(spans, key=lambda s: s["line"]):
            if not 0 <= s["line"] < len(field["rows"]):
                raise ValueError("その行はありません")
            line = ctx.line(field, s["line"])
            x0, x1 = min(s["x0"], s["x1"]), max(s["x0"], s["x1"])
            if snap_to_ink:
                x0, x1 = _to_ink(line, x0, x1)
            a, b = line.row.col(x0), line.row.col(x1) - 1
            out.append(_span(line.index, x0, x1, underline_offset(line.row, round(a), round(b)), True))
            inside = [i for i, (p, q) in enumerate(line.units) if min(q, b) - max(p, a) >= 0.5 * (q - p)]
            if inside:
                kept.append((line, _Choice(line.units, inside[0], inside[-1], True)))
        _, text, source, candidates = _compose(kept) if kept else (None, "", None, [])
        units = [ctx.line(field, i).as_units() for i in range(len(field["rows"]))]
        return _response(field, _target(field, "spans", out, text, source),
                         "high" if kept else "low", [] if kept else ["no_ink"],
                         candidates=candidates, units=units, existing=_existing(issues, field["id"], out))

    # ---- 内部 ----

    def _row(self, gray: np.ndarray, key: str, page: int, field: dict, index: int,
             exclude: tuple[tuple[float, ...], ...]) -> RowInk:
        r = field["rows"][index]
        cache_key = (key, page, tuple(field["box"]), tuple(r["top"]), tuple(r["bottom"]), exclude)
        hit = self._rows.get(cache_key)
        if hit is None:
            hit = build_row(gray, field["box"], r["top"], r["bottom"], exclude)
            self._rows.put(cache_key, hit)
        return hit

    def forget(self) -> None:
        self._rows.clear()


class _Context:
    """1回の呼び出しの間だけ使う、ページと欄のまとまり。"""

    def __init__(self, engine: SnapEngine, pdf: str | Path, page: int, fields: Sequence[dict],
                 use_ocr: bool, wait: float, doc_key: str | None, priority: int):
        self.engine, self.wait, self.priority = engine, wait, priority
        self.use_ocr = use_ocr and engine._ocr.enabled
        self.key = engine._cache.document_key(pdf, doc_key)
        self.gray = engine._cache.gray(pdf, page, doc_key=doc_key)
        here = [f for f in fields if f["page"] == page and not f.get("deleted")]
        self.answers = [f for f in here if f["role"] == "answer"]
        self.others = tuple(tuple(f["box"]) for f in here if f["role"] in ("score", "number", "total", "grader"))
        self._lines: dict[tuple[str, int], Line] = {}

    def row(self, field: dict, index: int) -> RowInk:
        return self.engine._row(self.gray, self.key, field["page"], field, index, self.others)

    def line(self, field: dict, index: int) -> Line:
        key = (field["id"], index)
        if key not in self._lines:
            self._lines[key] = self._read_line(field, index)
        return self._lines[key]

    def _read_line(self, field: dict, index: int) -> Line:
        row = self.row(field, index)
        transcript = (field["rows"][index].get("text") or "").strip()
        if _ILLEGIBLE in transcript:
            transcript = ""
        ocr, pending = None, False
        if self.use_ocr and row.atoms:
            strip = ocr_strip(self.gray, row)
            future = self.engine._ocr.submit(strip, self.priority)
            if self.wait > 0:
                ocr = self.engine._ocr.recognize(strip, self.priority, self.wait)
            elif future.done() and not future.cancelled():
                ocr = future.result()
            ocr = ocr and plain_letters(ocr)
            pending = ocr is None and self.engine._ocr.status in ("ready", "loading") and not future.done()

        stated = field.get("script")
        script = (text_script(transcript)
                  or (stated if stated in ("en", "ja") else None)
                  or (text_script(ocr.text) if ocr else None)
                  or ink_script(self.row(field, i) for i in range(len(field["rows"]))))
        atoms = list(row.atoms)
        single = len(atoms) == 1 and atoms[0][1] - atoms[0][0] > 3 * row.height
        if single:
            atoms = split_blob(row, atoms[0])
        ink_units = gap_words(atoms, row.height)
        units, source, words = ink_units, "ink", None
        if row.is_grid:
            units = atoms
        elif script == "ja":        # 続け字で数文字が1塊になった所は、字の谷で分ける。まとめたままだと、隣の指摘と下線が重なる
            units = [u for a in split_note(row, atoms) for u in (split_blob(row, a) if a[1] - a[0] > JOINED * row.height else [a])]
            source = "ink"
        elif not single and row.atoms and "bracket" in ((field.get("auto") or {}).get("reasons") or []):
            units = bracket_words(row)
        elif not single:
            for name, text in (("transcript", transcript), ("ocr", ocr.text if ocr else "")):
                tokens = text.split()
                got = assign_words(atoms, tokens) if tokens else None
                if got is not None and got[1] <= ASSIGN_COST:
                    units, source, words = got[0], name, tokens
                    break
        return Line(field, index, row, script, source, units, ink_units, words,
                    transcript or None, ocr, pending, single)

    def pick_field(self, rect: Sequence[float], field_id: str | None) -> tuple[dict | None, bool]:
        """重なりが最大の解答欄。→ (欄, ほかの欄にも大きくかかったか)"""
        if field_id is not None:
            return next((f for f in self.answers if f["id"] == field_id), None), False
        x0, y0, x1, y1 = rect[0] - 1e-4, rect[1] - 1e-4, rect[2] + 1e-4, rect[3] + 1e-4
        areas = []
        for f in self.answers:
            b = f["box"]
            areas.append((max(0.0, min(x1, b[2]) - max(x0, b[0])) * max(0.0, min(y1, b[3]) - max(y0, b[1])), f))
        areas.sort(key=lambda t: -t[0])
        if areas and areas[0][0] > 0:
            crowded = len(areas) > 1 and areas[1][0] >= 0.3 * areas[0][0]
            return areas[0][1], crowded
        def distance(f: dict) -> float:
            b = f["box"]
            return max(b[0] - x1, x0 - b[2], b[1] - y1, y0 - b[3])
        near = min(self.answers, key=distance, default=None)
        return (near, False) if near is not None and distance(near) <= NEAR_FIELD else (None, False)


# ======================================================================
# 選択の部品
# ======================================================================

@dataclass(frozen=True)
class _Choice:
    units: list[Px]
    first: int
    last: int
    by_line_units: bool  # units が line.units（語なら文と対応する）か

    @property
    def cols(self) -> Px:
        return self.units[self.first][0], self.units[self.last][1]


def _pick_rows(rows: Sequence[RowInk], rect: Sequence[float], start: Sequence[float] | None = None,
               end: Sequence[float] | None = None) -> list[int]:
    """なぞった行。墨の芯と 0.15 以上重なる行と、上端・下端が中心のすぐ近くまで来ている行。なければ、中心がいちばん近い1行。

    行をまたぐドラッグは字の真ん中あたりから始まって終わるので、数 pt のずれで芯（約 9pt）との重なりが消える。
    端の近さも見て、始めの行と終わりの行を落とさない。隣の行の中心までは間隔の8割が残るので、1行のドラッグは広がらない。
    """
    xc = (rect[0] + rect[2]) / 2
    cores = [r.core_y(xc) for r in rows]
    middles = [(a + b) / 2 for a, b in cores]
    # 罫線は傾いているので、上端は始点の x、下端は終点の x での行の高さと比べる
    upper, lower = sorted((start, end), key=lambda p: p[1]) if start and end else ((xc, 0), (xc, 0))

    def touched(i: int) -> bool:
        a, b = cores[i]
        if max(0.0, min(b, rect[3]) - max(a, rect[1])) / max(1e-9, b - a) >= ROW_COVER:
            return True
        reach = ROW_REACH * min((abs(middles[i] - middles[j]) for j in (i - 1, i + 1) if 0 <= j < len(rows)), default=0.0)
        return (rect[1] <= sum(rows[i].core_y(upper[0])) / 2 + reach
                and rect[3] >= sum(rows[i].core_y(lower[0])) / 2 - reach)

    hit = [i for i in range(len(rows)) if touched(i)]
    if not hit:
        yc = (rect[1] + rect[3]) / 2
        return [min(range(len(rows)), key=lambda i: abs(middles[i] - yc))]
    return list(range(hit[0], hit[-1] + 1))


_INF = float("inf")


def _reading_ranges(rows: list[int], rect: Sequence[float], start: Sequence[float] | None,
                    end: Sequence[float] | None) -> list[tuple[float, float]]:
    """行ごとの左右（ページ割合）。複数行は文章の選択と同じ「始点→行末・行全体・行頭→終点」。"""
    if len(rows) == 1:
        return [(rect[0], rect[2])]
    s, e = start or (rect[0], rect[1]), end or (rect[2], rect[3])
    if s[1] > e[1]:  # 下から上へなぞった
        s, e = e, s
    return [(s[0], _INF)] + [(-_INF, _INF)] * (len(rows) - 2) + [(-_INF, e[0])]


def _choose(line: Line, x0: float, x1: float, unit: str) -> _Choice | None:
    row = line.row
    if not row.atoms:
        return None
    a = row.col(x0) if x0 != -_INF else -_INF
    b = row.col(x1) if x1 != _INF else _INF
    by_char = unit == "char" or (unit == "auto" and (line.script == "ja" or row.is_grid))
    if by_char:
        units = line.units if line.script == "ja" or row.is_grid else (
            split_blob(row, row.atoms[0]) if line.single_blob else list(row.atoms))
    else:
        units = line.units if line.script != "ja" else line.ink_units
    n = len(units)
    if a == -_INF and b == _INF:
        first, last = 0, n - 1
    elif b == _INF:
        first, last = _start_unit(units, a, by_char), n - 1
    elif a == -_INF:
        first, last = 0, _end_unit(units, b, by_char)
    elif by_char:
        first, last = select_atoms(row, units, a, b)
    else:
        first, last = select_words(units, a, b)
    return _Choice(units, first, last, units is line.units)


def _start_unit(units: Sequence[Px], x: float, by_char: bool) -> int:
    if by_char:
        return min(range(len(units)), key=lambda i: abs(units[i][0] - x))
    return next((i for i, (a, b) in enumerate(units) if (b + 1 - max(a, x)) / (b + 1 - a) >= WORD_COVER),
                len(units) - 1)


def _end_unit(units: Sequence[Px], x: float, by_char: bool) -> int:
    if by_char:
        return min(range(len(units)), key=lambda i: abs(units[i][1] + 1 - x))
    return next((i for i in reversed(range(len(units)))
                 if (min(units[i][1] + 1, x) - units[i][0]) / (units[i][1] + 1 - units[i][0]) >= WORD_COVER), 0)


def _to_ink(line: Line, x0: float, x1: float) -> tuple[float, float]:
    """両端を、字の半分以内のいちばん近い字の端へ寄せる。近くになければ動かさない。

    行の高さで決めると、行に比べて字が小さい時に、狙った字を越えて隣の字まで動いてしまう。
    """
    row = line.row
    inks = line.units if line.script == "ja" else row.atoms
    if not inks:
        return x0, x1
    reach = 0.5 * min(row.height, max(row.core[1] - row.core[0], 0.2 * row.height)) / row.page_w
    left = min((row.x(a) for a, _ in inks), key=lambda v: abs(v - x0))
    right = min((row.x(b + 1) for _, b in inks), key=lambda v: abs(v - x1))
    new0 = left if abs(left - x0) <= reach else x0
    new1 = right if abs(right - x1) <= reach else x1
    return (new0, new1) if new0 < new1 else (x0, x1)


# ======================================================================
# 応答を組む
# ======================================================================

def _span(line: int, x0: float, x1: float, offset: float, manual: bool, chars: list[int] | None = None) -> dict:
    return {"line": line, "x0": float(x0), "x1": float(x1), "underline_offset": float(offset),
            "chars": chars, "manual": manual}


def _raw_span(line: int, x0: float, x1: float) -> dict:
    return _span(line, x0, x1, NO_INK_OFFSET, False)


def _clip(rect: Sequence[float], field: dict) -> tuple[float, float]:
    b = field["box"]
    x0, x1 = max(rect[0], b[0]), min(rect[2], b[2])
    return (x0, x1) if x1 - x0 > 1e-3 else (b[0], b[2])


def _target(field: dict, kind: str, spans: list[dict], text: str = "", source: str | None = None) -> dict:
    return {"field_id": field["id"], "type": kind, "mark": "underline" if kind == "spans" else "bracket",
            "spans": spans, "text": text, "text_source": source if text else None}


def _response(field: dict | None, target: dict | None, confidence: str, reasons: list[str], *,
              candidates: list[dict] | None = None, alternatives: list[dict] | None = None,
              units: list[dict] | None = None, existing: list[str] | None = None) -> dict:
    return {
        "question_id": field.get("question_id") if field else None,
        "target": target,
        "confidence": confidence,
        "reasons": reasons,
        "text_candidates": candidates or [],
        "alternatives": (alternatives or [])[:4],
        "units": units or [],
        "existing_issue_ids": existing or [],
    }


def _choice_span(line: Line, choice: _Choice) -> dict:
    a, b = choice.cols
    x0, x1 = line.row.span(a, b)
    chars = _transcript_chars(line, choice)
    return _span(line.index, x0, x1, underline_offset(line.row, a, b), False, list(chars) if chars else None)


def _word_offsets(text: str) -> list[tuple[int, int]]:
    return [m.span() for m in re.finditer(r"\S+", text)]


def _transcript_chars(line: Line, choice: _Choice) -> tuple[int, int] | None:
    """選んだ範囲が、確定文の何字目から何字目までか。分からなければ None。"""
    if line.transcript is None:
        return None
    raw = line.field["rows"][line.index]["text"]
    if choice.first == 0 and choice.last == len(choice.units) - 1:
        lead = len(raw) - len(raw.lstrip())
        return lead, lead + len(line.transcript)
    if line.source == "transcript" and choice.by_line_units:
        offsets = _word_offsets(raw)
        return offsets[choice.first][0], offsets[choice.last][1]
    if line.script == "ja" and line.ocr is not None:
        a, b = choice.cols
        return _chars_under(line, raw, line.row.x(a), line.row.x(b + 1))
    return None


def _chars_under(line: Line, raw: str, x0: float, x1: float) -> tuple[int, int]:
    """下線の下にある字の番号。語に割り当てられた行は語の単位、ほかは字ごとの場所を求めて、半分以上かかる字。"""
    a, b = line.row.col(x0), line.row.col(x1)
    offsets = _word_offsets(raw)
    if text_script(raw) == "ja" or not offsets:
        places = _letter_places(line, raw)
        share = [(min(q + 1, b) - max(p, a)) / (q + 1 - p) for p, q in places]
        inside = [i for i, v in enumerate(share) if v >= 0.5] or [int(np.argmax(share))]
        return inside[0], inside[-1] + 1
    # 英文は語の途中で切らない。まず、読み取った字の場所で決める
    centers = _read_centers(line, raw, 0.75)
    if centers is not None:
        hit = [o for o in offsets if np.mean([a <= centers[i] <= b for i in range(*o)]) >= 0.5]
        if hit:
            return hit[0][0], hit[-1][1]
    if line.source == "transcript" and len(line.units) == len(offsets):
        share = [(min(q, b) - max(p, a)) / max(1, q - p) for p, q in line.units]
        inside = [i for i, v in enumerate(share) if v >= 0.5] or [int(np.argmax(share))]
        return offsets[inside[0]][0], offsets[inside[-1]][1]
    # 語の割り当てが少し怪しい行でも、下線の両端が割り当てた語の端に合うなら、その語とみてよい
    got = assign_words(line.row.atoms, raw.split())
    if got is not None and got[1] <= UNDERLINED_COST:
        words, near = got[0], EDGE_NEAR * line.row.height
        i = min(range(len(words)), key=lambda n: abs(words[n][0] - a))
        j = min(range(len(words)), key=lambda n: abs(words[n][1] - b))
        if i <= j and abs(words[i][0] - a) <= near and abs(words[j][1] - b) <= near:
            return offsets[i][0], offsets[j][1]
    # 字の幅の合計を、墨のある幅にならす
    edges = _even_edges(line.row, [0.5 if c.isspace() else _CHAR_WIDTH.get(c, 1.0) for c in raw])
    middle = (edges[:-1] + edges[1:]) / 2
    inside = np.flatnonzero((middle >= a) & (middle <= b))
    first, last = (int(inside[0]), int(inside[-1]) + 1) if len(inside) else (int(np.argmin(abs(middle - (a + b) / 2))),) * 2
    last = max(last, first + 1)
    hit = [o for o in offsets if min(o[1], last) - max(o[0], first) >= 0.5 * (o[1] - o[0])]
    hit = hit or [max(offsets, key=lambda o: min(o[1], last) - max(o[0], first))]
    return hit[0][0], hit[-1][1]


def _all_places(line: Line, raw: str) -> list[Px]:
    """字ごとの左右（帯の列）。英文は、字の属する語の左右。"""
    offsets = _word_offsets(raw)
    if text_script(raw) == "ja" or not offsets:
        return _letter_places(line, raw)
    centers = _read_centers(line, raw, 0.75)
    if centers is not None:
        words = _read_words(line.row, offsets, centers)
    elif line.source == "transcript" and len(line.units) == len(offsets):
        words = line.units
    elif got := assign_words(line.row.atoms, raw.split()):
        words = got[0]
    else:
        edges = _even_edges(line.row, [0.5 if c.isspace() else _CHAR_WIDTH.get(c, 1.0) for c in raw])
        words = [(int(edges[a]), int(edges[b])) for a, b in offsets]
    return [words[min(sum(o[1] <= i for o in offsets), len(words) - 1)] for i in range(len(raw))]


def _read_words(row: RowInk, offsets: Sequence[Px], centers: dict[int, float]) -> list[Px]:
    """読み取った字の場所から求めた、語の左右。墨の塊が、となりの語とつながっていない側は、塊の端まで広げる。"""
    out = []
    for n, (i, j) in enumerate(offsets):
        half = (centers[j - 1] - centers[i]) / max(1, j - 1 - i) / 2 or row.height / 5
        left = (centers[offsets[n - 1][1] - 1] + centers[i]) / 2 if n else row.atoms[0][0]
        right = (centers[j - 1] + centers[offsets[n + 1][0]]) / 2 if n + 1 < len(offsets) else row.atoms[-1][1]
        parts = [(max(a, left), min(b, right)) for a, b in row.atoms if left <= (a + b) / 2 <= right or a < centers[j - 1] and b > centers[i]]
        x0, x1 = min((p for p, _ in parts), default=centers[i] - half), max((q for _, q in parts), default=centers[j - 1] + half)
        out.append((int(min(x0, centers[i])), int(max(x1, centers[j - 1]))))
    return out


def _even_edges(row: RowInk, width: Sequence[float]) -> np.ndarray:
    """字の幅の割合のとおりに、行の墨の左端から右端までを分けた境目。"""
    left, right = row.atoms[0][0], row.atoms[-1][1] + 1
    total = np.concatenate([[0.0], np.cumsum(width)])
    return left + total / total[-1] * (right - left)


def _read_centers(line: Line, raw: str, least: float) -> dict[int, float] | None:
    """読み取った字と、打った文の字を突き合わせた、字の番号 → 字の中心（帯の列）。間の字は前後からならす。

    合う字が `least` の割合に届かない行は、当てにならないので None。0 なら、合った字だけを返す（ならさない）。
    """
    if line.ocr is None or not line.ocr.chars:
        return None
    solid = [i for i, c in enumerate(raw) if not c.isspace()]
    read = "".join(c.char for c in line.ocr.chars)
    blocks = difflib.SequenceMatcher(None, "".join(raw[i] for i in solid).lower(), read.lower(), autojunk=False).get_matching_blocks()
    known = {solid[m.a + k]: _char_col(line.row, line.ocr.chars[m.b + k].x) for m in blocks for k in range(m.size)}
    if not least:
        return known
    if not known or len(known) < least * len(solid):
        return None
    return dict(enumerate(np.interp(np.arange(len(raw)), list(known), list(known.values()))))


def _ja_width(c: str) -> float:
    """手書きの字の幅の見当（漢字が 1）。"""
    if c in "、。，．・":
        return 0.25
    if c.isspace():
        return 0.4
    if c.isascii() or c in "ぁぃぅぇぉっゃゅょァィゥェォッャュョ「」（）":
        return 0.6
    return 0.7 if "ぁ" <= c <= "ヿ" else 1.0


def _letter_places(line: Line, raw: str) -> list[Px]:
    """日本語の行の、字ごとの左右（帯の列）。左から順に、墨の切れ目へ字を割り当てる（動的計画法）。

    切れ目は、塊の隙間（切りやすい）と、続け字の中（墨が濃いほど切りにくい）。字の幅の見当と、読み取れた字の場所に合わせる。
    """
    row, h = line.row, line.row.height
    inside = np.zeros(row.width, bool)
    for a, b in row.atoms:
        inside[a:b + 1] = True
    ink = row.mask.sum(0) * inside
    thick = np.convolve(ink, np.ones(3) / 3, "same") / h
    left, right = row.atoms[0][0], row.atoms[-1][1] + 1
    cuts = {left: (0.0, 0.0), right: (0.0, 0.0)}      # 列 → (切る所の墨の濃さ, 隙間の広さ)
    for a, b in row.atoms:
        cuts |= {x: (float(thick[x]), 0.0) for x in range(a + 4, b - 3, 3)}
    for (_, a), (b, _) in zip(row.atoms, row.atoms[1:]):
        cuts[(a + 1 + b) // 2] = (0.0, (b - a) / h)
    at = np.array(sorted(cuts))
    dark, gap = np.array([cuts[x] for x in at]).T
    n, cols = len(at), np.arange(row.width)
    begin = np.minimum.accumulate(np.where(ink > 0, cols, row.width)[::-1])[::-1][np.minimum(at, row.width - 1)]    # 切れ目の右の、墨の始まり
    end = np.maximum.accumulate(np.where(ink > 0, cols, -1))[at - 1]      # 切れ目の左の、墨の終わり
    wide = end[None, :] + 1 - begin[:, None]        # [始めの切れ目, 終わりの切れ目] の間の墨の幅
    hole = np.array([np.maximum.accumulate(np.concatenate([[0.0], np.where(np.arange(n) > j, gap, 0.0)[:-1]])) for j in range(n)])  # 1字の中に残る隙間
    width = [_ja_width(c) for c in raw]
    unit = 0.9 * (right - left) / sum(width)
    fit = {w: np.where(wide > 0, ((wide - w * unit) / (0.45 * w * unit + 0.12 * unit)) ** 2 + 12 * np.maximum(0, hole - 0.12), np.inf)
           for w in set(width)}
    known = _read_centers(line, raw, 0) or {}
    best, back = np.where(np.arange(n) == 0, 0.0, np.inf), {}
    for i, c in enumerate(raw):
        if c.isspace():
            continue
        cost = fit[width[i]]
        if i in known:
            cost = cost + 3 * np.minimum(abs((begin[:, None] + end[None, :]) / 2 - known[i]) / unit, 2)
        total = best[:, None] + cost
        back[i] = total.argmin(0)
        best = total.min(0) + 4 * dark - 1.5 * np.minimum(gap, 0.4)
    if not np.isfinite(best[-1]):       # 字の数だけの切れ目がない
        edges = _even_edges(row, width)
        return [(int(a), max(int(a), int(b) - 1)) for a, b in zip(edges, edges[1:])]
    out, k = [(right - 1, right - 1)] * len(raw), n - 1
    for i in reversed(range(len(raw))):
        if i in back:
            j = back[i][k]
            out[i], k = (int(begin[j]), int(end[k])), j
        else:
            out[i] = (int(at[k]), int(at[k]))       # 空白
    return out


def _char_col(row: RowInk, x: float) -> float:
    """OCR の字の中心（切り抜きの幅の割合）→ 帯の列。"""
    a, b = _strip_cols(row)
    return a + x * (b - a)


def _line_text(line: Line, choice: _Choice, source: str) -> tuple[str, float] | None:
    """選んだ範囲の文と確かさ。"""
    if source == "transcript":
        chars = _transcript_chars(line, choice)
        return (line.field["rows"][line.index]["text"][chars[0]:chars[1]], 1.0) if chars else None
    ocr = line.ocr
    if ocr is None or ocr.score < CANDIDATE_SCORE:
        return None
    if line.source == "ocr" and choice.by_line_units and line.words:
        return " ".join(line.words[choice.first:choice.last + 1]), ocr.score
    a, b = choice.cols
    text = "".join(c.char for c in ocr.chars if a <= _char_col(line.row, c.x) <= b)
    whole = choice.first == 0 and choice.last == len(choice.units) - 1
    if whole:
        text = ocr.text
    elif line.script == "en":
        return None  # 語に割り当てられなかった英文は、空白の位置が分からない
    return (text, ocr.score) if text else None


def _compose(kept: list[tuple[Line, _Choice]]) -> tuple[list[dict], str, str | None, list[dict]]:
    spans = [_choice_span(line, c) for line, c in kept]
    candidates = []
    for source in ("transcript", "ocr"):
        parts = [_line_text(line, c, source) for line, c in kept]
        if parts and all(p is not None for p in parts):
            joint = "" if any(line.script == "ja" for line, _ in kept) else " "
            text = joint.join(p[0] for p in parts)
            if text and all(text != c["text"] for c in candidates):
                candidates.append({"text": text, "source": source, "score": float(min(p[1] for p in parts))})
    # 確定文だけを対象の文に入れる。OCR の文は候補として見せるだけ
    fixed = next((c for c in candidates if c["source"] == "transcript"), None)
    return spans, fixed["text"] if fixed else "", "transcript" if fixed else None, candidates


def _ink_choice(line: Line, choice: _Choice) -> _Choice | None:
    """同じ範囲を、隙間だけの区切りで選んだ物。端が食い違うときだけ返す。"""
    if line.source == "ink" or not choice.by_line_units:
        return None
    a, b = choice.cols
    i, j = select_words(line.ink_units, a, b + 1)
    p, q = line.ink_units[i][0], line.ink_units[j][1]
    return None if abs(p - a) <= AGREE and abs(q - b) <= AGREE else _Choice(line.ink_units, i, j, False)


def _confidence(kept: list[tuple[Line, _Choice]]) -> tuple[str, list[str]]:
    reasons: list[str] = []
    if any(line.single_blob for line, _ in kept):
        reasons.append("single_blob")
    for line, choice in kept:
        a, b = choice.cols
        if line.words and choice.by_line_units:
            words = line.words[choice.first:choice.last + 1]
            want = sum(_CHAR_WIDTH.get(c, 1.0) for w in words for c in w) + 0.6 * (len(words) - 1)
            total = sum(_CHAR_WIDTH.get(c, 1.0) for w in line.words for c in w) + 0.6 * (len(line.words) - 1)
            unit = (line.units[-1][1] - line.units[0][0]) / max(total, 0.1)
            if not 0.4 <= (b - a) / max(1.0, want * unit) <= 2.5:
                reasons.append("odd_width")
                break
    if reasons:
        return "low", reasons
    if any(_ink_choice(line, c) for line, c in kept):
        return "medium", ["ocr_ink_disagree"]
    if any(line.source == "ink" for line, _ in kept):
        return "medium", ["ink_only"]
    return "high", []


def _alternatives(field: dict, kept: list[tuple[Line, _Choice]], whole_field: bool) -> list[dict]:
    """左右へ1単位伸ばした物、もう一方の区切り、行全体の順。"""
    out: list[dict] = []
    seen = [_ends(kept)]

    def add(label: str, choices: list[tuple[Line, _Choice]]) -> None:
        if _ends(choices) in seen:
            return
        seen.append(_ends(choices))
        spans, text, source, _ = _compose(choices)
        out.append({"label": label, "target": _target(field, "spans", spans, text, source)})

    if whole_field:
        out.append({"label": "答案全体", "target": _target(field, "field", [])})
    (first_line, first), (last_line, last) = kept[0], kept[-1]
    name = "字" if last_line.script == "ja" else "語"
    if last.last + 1 < len(last.units):
        add(f"右へ1{name}", kept[:-1] + [(last_line, _Choice(last.units, last.first, last.last + 1, last.by_line_units))])
    if first.first > 0:
        add(f"左へ1{name}", [(first_line, _Choice(first.units, first.first - 1, first.last, first.by_line_units))] + kept[1:])
    other = [(line, _ink_choice(line, c) or c) for line, c in kept]
    add("筆跡の隙間で区切る", other)
    add("行全体", [(line, _Choice(c.units, 0, len(c.units) - 1, c.by_line_units)) for line, c in kept])
    return out


def _ends(choices: list[tuple[Line, _Choice]]) -> tuple:
    return tuple((line.index, *c.cols) for line, c in choices)


def _covers_field(rect: Sequence[float], field: dict) -> bool:
    b = field["box"]
    area = max(1e-9, (b[2] - b[0]) * (b[3] - b[1]))
    cross = max(0.0, min(rect[2], b[2]) - max(rect[0], b[0])) * max(0.0, min(rect[3], b[3]) - max(rect[1], b[1]))
    return cross / area >= FIELD_COVER


def _existing(issues: Sequence[dict], field_id: str, spans: list[dict]) -> list[str]:
    """同じ所にもう付いている指摘。どちらかの幅の半分以上が重なる物。"""
    out = []
    for issue in issues:
        t: dict[str, Any] = issue["target"]
        if t["field_id"] != field_id:
            continue
        if t["type"] == "field" or any(
            s["line"] == o["line"]
            and min(s["x1"], o["x1"]) - max(s["x0"], o["x0"]) >= 0.5 * min(s["x1"] - s["x0"], o["x1"] - o["x0"])
            for s in spans for o in t["spans"]
        ):
            out.append(issue["id"])
    return out
