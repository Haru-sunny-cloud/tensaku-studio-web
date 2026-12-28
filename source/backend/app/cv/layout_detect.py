"""用紙の枠の自動検出と、「用紙の型」の転写。

流れ: 直線の抽出 → 箱を組む → 種類を決める → 罫線を組にして解答欄 → 小問番号 → 設問に結ぶ。
同じ用紙の型があれば、目印の箱どうしを合わせて枠を写し、近い箱・罫線・印刷へ吸着させる。

返す枠は docs/architecture_contract.md の Field、型は SheetTemplate と同じ形の dict。
OCR は枠の見出し・小問番号・言語の判定にだけ使う。無効でも得点欄と解答欄は見つかる。
"""
from __future__ import annotations

import re
import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

from .ocr_engine import PRIORITY_PREFETCH, OcrEngine, OcrResult
from .page_cache import ByteLRU, PageCache, get_page_cache
from .snap import EXCLUDE_PAD, build_row, ink_script, ocr_strip, text_script

DETECTOR_VERSION = "1"

LINE_INK = 160
MIN_SIDE = 0.025  # 箱の辺の最短（ページの幅の割合）
TOUCH = 7  # 縦線と横線が触れているとみなす画素
INSET_PT = 1.5  # 枠は印刷の線の内側に置く
FOOTER_Y = 0.94
PITCH = 0.0485  # 罫線が1本だけの用紙で使う行の高さ
MAX_PITCH = 0.062
MIN_PITCH = 0.03  # 手書きの行の間隔はこれより広い
ALIGN = 0.03
MAX_ROWS_BELOW = 3  # 罫線の下に書き足した行を、ここまで見つける
PRINT_TALL = 0.0135  # 書き足しの字の並びはこれより背が高い（ページの高さの割合）。印刷の1行はこれより低い
ROW_INK = 30  # 行の下半分にこれより多い墨があれば、書いてある行
SNAP_PT = 6.0

Box = list[float]
SINGLE_ROLES = ("total", "grader", "overall", "message")
_HEADINGS = (
    ("total", re.compile(r"総\s*得?\s*点|合計")),
    ("grader", re.compile(r"添\s*削|採点者|担当")),
    ("overall", re.compile(r"講\s*評|コメント|総評")),
    ("message", re.compile(r"一\s*言|質問|からの")),
)
_NUMBER = re.compile(r"^[(（]\s*(\d{1,2})\s*[)）]")
_TOI = re.compile(r"^[問間]\s*(\d{1,2})(?!\d)")
_BARE = re.compile(r"^(\d{1,2})[.．]?$")
_BRACKETS = re.compile(r"[つっ]|【|※|カッコ|[(（\[]\s*[)）\]]|\d\s*[+＋十]")  # 「【（ ）2つ】※ … にはカッコをつけないように」
_POINTS = re.compile(r"(\d{1,3})\s*[点占]\s*$")  # 小さい「点」は「占」と読まれることがある


# ======================================================================
# 直線と箱
# ======================================================================

@dataclass(frozen=True)
class Stroke:
    """ほぼ水平か垂直な印刷の線。位置 = a + b * 進む向き（すべて画素）。"""

    a: float
    b: float
    lo: int
    hi: int

    def at(self, t: float) -> float:
        return self.a + self.b * t

    @property
    def mid(self) -> float:
        return self.at((self.lo + self.hi) / 2)

    @property
    def length(self) -> int:
        return self.hi - self.lo


@dataclass
class PageLayout:
    """1ページの線と箱。箱は線の中心を通る四角（ページ割合）。"""

    page: int
    width: int
    height: int
    horizontals: list[Stroke]
    verticals: list[Stroke]
    boxes: list[Box]
    grids: list[tuple[Box, int, int]] = field(default_factory=list)  # (外枠, 行数, 列数)
    skew_deg: float = 0.0


def find_strokes(gray: np.ndarray, min_len: int) -> list[Stroke]:
    """横の線。縦の線は gray.T を渡す。"""
    band = 5
    m = (gray < LINE_INK).astype(np.uint8)
    m = cv2.dilate(m, np.ones((band, 1), np.uint8))  # 傾いた線を1本に拾う
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((1, 4), np.uint8))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((1, 40), np.uint8))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(m)
    out = []
    for i, (x, y, w, h, _) in enumerate(stats[1:], 1):
        if w < 40 or h > band + 0.04 * w + 6:
            continue
        on = labels[y:y + h, x:x + w] == i
        ys = y + (on * np.arange(h)[:, None]).sum(0) / np.maximum(1, on.sum(0))
        xs = np.arange(x, x + w)
        b, a = np.polyfit(xs, ys, 1) if w >= 80 else (0.0, float(np.median(ys)))
        out.append(Stroke(float(a), float(b), int(x), int(x + w)))
    return [s for s in _join(out) if s.length >= min_len and _is_rule(gray, s)]


def _is_rule(gray: np.ndarray, s: Stroke) -> bool:
    """線に沿って墨がほぼ途切れず続くか。印刷の文字の並びは、中心の高さでは途切れる。"""
    xs = np.arange(s.lo, s.hi)
    ys = np.rint(s.a + s.b * xs).astype(int)[None, :] + np.arange(-2, 3)[:, None]
    ink = gray[np.clip(ys, 0, gray.shape[0] - 1), np.clip(xs, 0, gray.shape[1] - 1)[None, :]] < LINE_INK
    return bool(ink.any(0).mean() >= 0.8)


def _join(strokes: list[Stroke], gap: int = 12) -> list[Stroke]:
    """かすれて切れた同じ線をつなぐ。"""
    out: list[Stroke] = []
    for s in sorted(strokes, key=lambda s: s.lo):
        for i, p in enumerate(out):
            if -5 <= s.lo - p.hi <= gap and abs(p.at(p.hi) - s.at(s.lo)) <= 4:
                lo, hi = p.lo, max(p.hi, s.hi)
                y0, y1 = p.at(lo), s.at(s.hi) if s.hi >= p.hi else p.at(p.hi)
                b = (y1 - y0) / max(1, hi - lo)
                out[i] = Stroke(y0 - b * lo, b, lo, hi)
                break
        else:
            out.append(s)
    return out


def analyze_page(gray: np.ndarray, page: int) -> PageLayout:
    H, W = gray.shape
    side = int(MIN_SIDE * W)
    hs, vs = find_strokes(gray, side), find_strokes(gray.T, side)
    long = [s.b for s in hs if s.length >= 0.1 * W]
    skew = float(np.degrees(np.arctan(np.median(long)))) if long else 0.0
    boxes = _boxes(hs, vs, W, H, side)
    boxes, grids = _split_grids(boxes)
    return PageLayout(page, W, H, hs, vs, boxes, grids, skew)


def _touch(h: Stroke, v: Stroke) -> bool:
    x = v.at(h.at(v.mid))  # 傾いたページでは、長い縦線の x が高さで変わる
    y = h.at(x)
    return h.lo - TOUCH <= x <= h.hi + TOUCH and v.lo - TOUCH <= y <= v.hi + TOUCH


def _boxes(hs: list[Stroke], vs: list[Stroke], W: int, H: int, side: int) -> list[Box]:
    """縦線2本と、その両方に触れる横線2本の、いちばん小さい四角。下が開いた箱も拾う。"""
    vs = sorted(vs, key=lambda v: v.mid)
    on = [{i for i, h in enumerate(hs) if _touch(h, v)} for v in vs]
    out: list[Box] = []
    for i, left in enumerate(vs):
        for j in range(i + 1, len(vs)):
            right = vs[j]
            if right.mid - left.mid < side:
                continue
            xc = (left.mid + right.mid) / 2
            shared = sorted(on[i] & on[j], key=lambda k: hs[k].at(xc))
            between = [k for k in range(i + 1, j) if vs[k].mid - left.mid > 10 and right.mid - vs[k].mid > 10]
            for t, b in zip(shared, shared[1:]):
                if hs[b].at(xc) - hs[t].at(xc) < side:
                    continue
                if any(t in on[k] and b in on[k] for k in between):
                    continue
                y0, y1 = hs[t].at(xc), hs[b].at(xc)
                yc = (y0 + y1) / 2
                out.append([left.at(yc) / W, y0 / H, right.at(yc) / W, y1 / H])
            if shared and abs(left.hi - right.hi) <= 0.015 * H:  # 下線が片方に届いていない箱
                t = shared[-1]
                y0, y1 = hs[t].at(xc), min(left.hi, right.hi)
                if y1 - y0 >= 2 * side and not any(t in on[k] and vs[k].hi >= y1 - 0.015 * H for k in between):
                    yc = (y0 + y1) / 2
                    out.append([left.at(yc) / W, y0 / H, right.at(yc) / W, y1 / H])
    return _unique(out)


def _unique(boxes: list[Box], tol: float = 0.004) -> list[Box]:
    out: list[Box] = []
    for b in boxes:
        if not any(max(abs(p - q) for p, q in zip(b, o)) <= tol for o in out):
            out.append([float(v) for v in b])
    return sorted(out, key=lambda b: (b[1], b[0]))


def _split_grids(boxes: list[Box]) -> tuple[list[Box], list[tuple[Box, int, int]]]:
    """同じ大きさの箱が 3×5 以上並んだ所を、1つのマス目にまとめる。"""
    rest, grids = list(boxes), []
    while len(rest) >= 15:
        sizes = np.array([[b[2] - b[0], b[3] - b[1]] for b in rest])
        near = (abs(sizes[:, None] - sizes[None]) <= 0.003).all(2)
        same = np.flatnonzero(near[near.sum(1).argmax()])
        if len(same) < 15:
            break
        cells = [rest[i] for i in same]
        w, h = np.median(sizes[same], axis=0)
        group, todo = [cells[0]], cells[1:]
        grew = True
        while grew:  # 隣り合う物だけを1つの群にする
            joined = [c for c in todo if any(
                abs(c[0] - g[0]) <= 1.3 * w and abs(c[1] - g[1]) <= 1.6 * h for g in group)]
            todo = [c for c in todo if not any(c is j for j in joined)]
            group += joined
            grew = bool(joined)
        outer = [min(c[0] for c in group), min(c[1] for c in group), max(c[2] for c in group), max(c[3] for c in group)]
        cols, rows = round((outer[2] - outer[0]) / w), len(_levels([c[1] for c in group], 0.4 * h))
        ids = {id(c) for c in group}
        rest = [b for b in rest if id(b) not in ids]
        if rows >= 3 and cols >= 5:
            grids.append((outer, rows, cols))
        elif len(group) < 2:
            break
    return rest, grids


def _levels(values: Iterable[float], tol: float) -> list[float]:
    """近い値をまとめた代表値。"""
    groups: list[list[float]] = []
    for v in sorted(values):
        if groups and v - groups[-1][-1] <= tol:
            groups[-1].append(v)
        else:
            groups.append([v])
    return [float(np.mean(g)) for g in groups]


# ======================================================================
# 検出の窓口
# ======================================================================

Step = Callable[[], None]


def _no_step() -> None:
    pass


class LayoutDetector:
    def __init__(self, cache: PageCache | None = None, ocr: OcrEngine | None = None):
        self._cache = cache or get_page_cache()
        self._ocr = ocr or OcrEngine.get()
        self._layouts = ByteLRU(64, lambda _: 1)        # 見終わったページ。読み取り・枠探し・組版の前と、同じ紙を何度も見る

    def page(self, pdf: str | Path, n: int, doc_key: str | None = None) -> PageLayout:
        key = (self._cache.document_key(pdf, doc_key), n)
        hit = self._layouts.get(key)
        if hit is None:
            self._layouts.put(key, hit := analyze_page(self._cache.gray(pdf, n, doc_key=doc_key), n))
        return hit

    def pages(self, pdf: str | Path, doc_key: str | None = None, *, step: Step = _no_step) -> list[PageLayout]:
        out = []
        for n in range(1, self._cache.info(pdf, doc_key).page_count + 1):
            out.append(self.page(pdf, n, doc_key))
            step()
        return out

    def detect(self, pdf: str | Path, *, question_ids: Sequence[str] | None = None,
               use_ocr: bool = True, doc_key: str | None = None, step: Step = _no_step, answers: bool = True) -> dict:
        """全ページの枠を見つける。step は、1ページの線・見出し・小問番号を見終わるたびに呼ぶ（1ページで3回）。

        answers: False なら解答欄を探さない（設問の番号と得点欄だけが要る時。手書きを読まないので速い）。
        question_ids: 課題に登録済みの設問 ID（用紙の順）。渡すと、それに結べた枠だけに question_id を付ける。
        → {"fields": Field[], "page_boxes": Box[][], "page_skew_deg": float[], "warnings": str[]}
        """
        use_ocr = use_ocr and self._ocr.enabled
        layouts = self.pages(pdf, doc_key, step=step)
        gray = {p.page: self._cache.gray(pdf, p.page, doc_key=doc_key) for p in layouts}
        size = self._cache.info(pdf, doc_key).page_sizes_pt
        inset = {p.page: (INSET_PT / size[p.page - 1][0], INSET_PT / size[p.page - 1][1]) for p in layouts}

        name = _name_table(layouts[0]) if layouts else None
        scores = _score_boxes(layouts, gray)
        special = self._special_boxes(layouts, gray, scores, use_ocr, step)
        taken: dict[int, list[Box]] = {p.page: [] for p in layouts}
        for page, box in scores + [(p, b) for p, b, *_ in special]:
            taken[page].append(box)
        numbers = self._numbers(layouts, gray, taken, step) if use_ocr else []
        if question_ids:  # 小問を読み落とした大問の番号は、設問の番号ではない
            numbers = [n for n in numbers if n["style"] != "boxed" or n["question_id"] in question_ids]
        groups = _answer_groups(layouts, taken) if answers else []

        fields: list[dict] = []
        if name is not None:
            fields.append(_field("name", "name", 1, _inside(name, inset[1]), name, 0.9, []))
        for page, box, role, conf, why in special:
            fields.append(_field(role, role, page, _inside(box, inset[page]), box, conf, why))
        score_fields = [_field("", "score", p, _inside(b, inset[p]), b, 0.97, []) for p, b in scores]
        answer_fields = [self._answer_field(gray[p], p, box, lines, taken[p], numbers, use_ocr)
                         for p, box, lines in groups]
        for p in layouts if answers else []:
            answer_fields += self._bracket_fields(gray[p.page], p, numbers, answer_fields, use_ocr)
        for p in layouts if answers else []:
            answer_fields += [self._grid_field(gray[p.page], p.page, g, use_ocr) for g in p.grids]
        number_fields = [_field("", "number", n["page"], n["box"], None, 0.95 if n["sure"] else 0.4,
                                [] if n["sure"] else ["weak_candidate"]) for n in numbers]
        warnings = _link(numbers, number_fields, score_fields, answer_fields, question_ids)
        stray = [f for f in answer_fields if f["question_id"] and f["box"][2] - f["box"][0] < 0.125 and any(
            g["question_id"] == f["question_id"] and g["box"][2] - g["box"][0] >= 0.3 for g in answer_fields)]
        answer_fields = [f for f in answer_fields if not any(f is x for x in stray)]  # 長い解答欄のそばの、短い筆跡や下線
        if question_ids:
            for role, made in (("number", number_fields), ("score", score_fields)):
                if made or role == "score" or score_fields:
                    made += _guess_missing(role, made, answer_fields, question_ids)
        for p in layouts:
            printed = [f["box"] for f in fields + number_fields + score_fields + answer_fields if f["page"] == p.page]
            for f in answer_fields:
                if f["page"] == p.page and f["rows_origin"] == "rule" and f["rows"] and not any(f["box"] == g[0] for g in p.grids):
                    others = [b for b in printed if b is not f["box"]]
                    for _ in range(MAX_ROWS_BELOW):
                        if not _add_row_below(gray[p.page], p, f, others):
                            break
        fields += number_fields + score_fields + answer_fields
        _name_fields(fields)
        for role in SINGLE_ROLES:
            if not any(f["role"] == role for f in fields):
                warnings.append(f"missing_{role}")
        fields.sort(key=lambda f: (f["page"], f["box"][1], f["box"][0]))
        return {
            "fields": fields,
            "page_boxes": [p.boxes for p in layouts],
            "page_skew_deg": [p.skew_deg for p in layouts],
            "warnings": warnings,
            "toi": [n["question_id"] for n in numbers if n["sure"] and n["style"] == "toi" and n["major"] is not None],
        }

    # ---- 課題を作る前に読む ----

    def read_sheet(self, pdf: str | Path, progress: Callable[[int, int], None] = lambda done, total: None,
                   doc_key: str | None = None) -> dict:
        """課題の下書き。用紙の得点欄から、設問の番号と配点を用紙の順に読む。

        → {"title": 講座名の欄の印刷, "questions": [{"id", "points"（読めなければ None）}]}。小問番号が読めない所は続き番号にする。
        progress: 終わった仕事の数と、全部の数。1ページを4つ（線・見出し・小問番号・配点）に数える。
        """
        total, done = self._cache.info(pdf, doc_key).page_count * 4, 0
        progress(0, total)

        def step() -> None:
            nonlocal done
            done += 1
            progress(done, total)
        found = self.detect(pdf, step=step, doc_key=doc_key, answers=False)
        toi = set(found["toi"])
        read, points = [], []
        for f in (f for f in found["fields"] if f["role"] == "score"):
            q = f["question_id"]
            read.append(re.sub(r"-(\d+)$", r"-問\1", q) if q in toi else q)
            points.append(self._points(self._cache.gray(pdf, f["page"], doc_key=doc_key), f["box"]))
            progress(done + f["page"] - 1, total)
        name = next((f["box"] for f in found["fields"] if f["role"] == "name"), None)
        return {
            "title": self._course_title(self._cache.gray(pdf, 1, doc_key=doc_key), name, found["page_boxes"][0]) if name else "",
            "questions": [{"id": q, "points": p} for q, p in zip(_fill_ids(read), points)],
        }

    def _line(self, crop: np.ndarray) -> str:
        cols = np.flatnonzero((crop < 128).any(0))
        if not len(cols):
            return ""
        got = self._ocr.recognize(np.pad(crop[:, cols[0]:cols[-1] + 1], 8, constant_values=255), PRIORITY_PREFETCH, 20.0)
        return got.text if got else ""

    def _points(self, gray: np.ndarray, box: Box) -> int | None:
        """得点欄に印刷された「/12点」。下の行から見る。"""
        H, W = gray.shape
        crop = gray[int(box[1] * H) + 2:int(box[3] * H) - 2, int(box[0] * W) + 2:int(box[2] * W) - 2]
        rows = np.flatnonzero((crop < 128).any(1))
        if not len(rows):
            return None
        cut = np.flatnonzero(np.diff(rows) > 4)
        for a, b in list(zip(np.r_[0, cut + 1], np.r_[cut, len(rows) - 1]))[::-1]:
            if rows[b] - rows[a] < 8:
                continue
            m = _POINTS.search(self._line(crop[rows[a]:rows[b] + 1]))
            if m and 1 <= int(m.group(1)) <= 100:
                return int(m.group(1))
        return None

    def _course_title(self, gray: np.ndarray, table: Box, boxes: list[Box]) -> str:
        """氏名の表のいちばん上の、いちばん広い欄。ほかの行（氏名など）は読まない。"""
        cells = [b for b in boxes if _contains(table, b, 0.01) and b[3] - b[1] < 0.05]
        if not cells:
            return ""
        top = min(b[1] for b in cells)
        b = max((b for b in cells if b[1] <= top + 0.006), key=lambda b: b[2] - b[0])
        H, W = gray.shape
        return self._read(gray[int(b[1] * H) + 5:int(b[3] * H) - 5, int(b[0] * W) + 5:int(b[2] * W) - 5]).strip()

    # ---- 見出しのある箱 ----

    def _special_boxes(self, layouts: list[PageLayout], gray: dict[int, np.ndarray],
                       scores: list[tuple[int, Box]], use_ocr: bool, step: Step = _no_step) -> list[tuple[int, Box, str, float, list[str]]]:
        """総得点欄・添削者欄・講評欄・一言欄。箱の上端 20pt の見出しを読む。"""
        found: list[tuple[int, Box, str, float, list[str]]] = []
        for p in layouts:
            mine = [b for q, b in scores if q == p.page]
            boxes = [b for b in p.boxes if b[1] > 0.25 and not any(b is m for m in mine)
                     and b[2] - b[0] >= 0.05 and b[3] - b[1] >= 0.03]
            if use_ocr:
                for b in boxes:
                    text = self._read_heading(gray[p.page], b)
                    role = next((r for r, pat in _HEADINGS if pat.search(text)), None)
                    if role:
                        found.append((p.page, b, role, 0.95, []))
            step()
        if use_ocr:
            out = []
            for role in SINGLE_ROLES:
                same = [f for f in found if f[2] == role]
                inner = [f for f in same if not any(o is not f and o[0] == f[0] and _contains(f[1], o[1]) for o in same)]
                many = len(inner) > 1
                out += [(p, b, r, 0.5 if many else c, ["duplicate_role"] if many else w) for p, b, r, c, w in inner]
            return out + _open_overall(layouts, out)
        return _guess_special(layouts, scores)

    def _read_heading(self, gray: np.ndarray, box: Box) -> str:
        H, W = gray.shape
        x0, x1 = int(box[0] * W) + 6, int(min(box[2], box[0] + 0.25) * W) - 6
        y0 = int(box[1] * H) + 6
        return self._read(gray[y0: min(y0 + 50, int(box[3] * H) - 6), x0:x1])

    def _read(self, crop: np.ndarray) -> str:
        """印刷の1行を読む。墨のある所に詰めてから渡す。"""
        if crop.size == 0:
            return ""
        ys, xs = np.nonzero(crop < 128)
        if len(ys) < 15:
            return ""
        rows = np.flatnonzero((crop < 128).any(1))
        cut = np.flatnonzero(np.diff(rows) > 6)  # 上の1行だけ
        for a, b in zip(np.r_[0, cut + 1], np.r_[cut, len(rows) - 1]):
            if rows[b] - rows[a] >= 10:
                part = crop[rows[a]:rows[b] + 1]
                cols = np.flatnonzero((part < 128).any(0))
                part = np.pad(part[:, cols[0]:cols[-1] + 1], 8, constant_values=255)
                got = self._ocr.recognize(part, PRIORITY_PREFETCH, 20.0)
                return got.text if got else ""
        return ""

    # ---- 小問番号 ----

    def _numbers(self, layouts: list[PageLayout], gray: dict[int, np.ndarray],
                 taken: dict[int, list[Box]], step: Step = _no_step) -> list[dict]:
        """左の列の印刷から「(1)」「問1」「1」を読む。大問は四角で囲んだ数字。"""
        found = []
        for p in layouts:
            H, W = p.height, p.width
            y0, y1 = int(0.2 * H), int(FOOTER_Y * H)
            x0, x1 = int(0.07 * W), int(0.20 * W)
            ink = (gray[p.page][y0:y1, x0:x1] < 128).astype(np.uint8)
            for s in p.horizontals:
                for x in range(max(s.lo, x0), min(s.hi, x1)):
                    y = int(round(s.at(x))) - y0
                    ink[max(0, y - 3):max(0, y + 4), x - x0] = 0
            for s in p.verticals:
                a, b = max(s.lo - 4, y0), min(s.hi + 4, y1)
                if a < b and s.length > 70:  # 短い縦線は「1」の画かもしれない
                    x = int(round(s.mid)) - x0
                    ink[a - y0:b - y0, max(0, x - 5):max(0, x + 6)] = 0
            framed = [b for b in p.boxes if b[0] < 0.2 and b[1] > 0.15 and b[2] - b[0] < 0.07 and b[3] - b[1] < 0.05]
            for b in framed:  # 大問の番号
                inner = gray[p.page][int(b[1] * H) + 7:int(b[3] * H) - 6, int(b[0] * W) + 7:int(b[2] * W) - 6]
                got = self._ocr.recognize(np.pad(inner, 12, constant_values=255), PRIORITY_PREFETCH, 20.0)
                parsed = _parse_number(got.text if got else "")
                if parsed is not None and parsed[1] == "bare":
                    found.append({"page": p.page, "box": b, "value": parsed[0], "style": "major", "sure": False})
            for b in taken[p.page] + framed:
                ink[max(0, int(b[1] * H) - y0):max(0, int(b[3] * H) - y0),
                    max(0, int(b[0] * W) - x0):max(0, int(b[2] * W) - x0)] = 0
            _, labels, stats, _ = cv2.connectedComponentsWithStats(ink)
            tall = np.flatnonzero(stats[1:, 3] > 50) + 1  # 番号のすぐ右に書いた大きなカッコ
            ink[np.isin(labels, tall)] = 0
            blob = cv2.dilate(ink, np.ones((5, 13), np.uint8))
            _, _, stats, _ = cv2.connectedComponentsWithStats(blob)
            for bx, by, bw, bh, _ in stats[1:]:
                if not (18 <= bh <= 60 and 14 <= bw <= 260):
                    continue
                sub = ink[by:by + bh, bx:bx + bw]
                ys, xs = np.nonzero(sub)
                if len(ys) < 20:
                    continue
                a, b = x0 + bx + int(xs.min()), y0 + by + int(ys.min())
                c, d = x0 + bx + int(xs.max()) + 1, y0 + by + int(ys.max()) + 1
                if not (14 <= d - b <= 48 and c - a >= 5):
                    continue
                clean = np.where(sub > 0, gray[p.page][y0 + by:y0 + by + bh, x0 + bx:x0 + bx + bw], 255).astype(np.uint8)
                got = self._ocr.recognize(np.pad(clean, 8, constant_values=255), PRIORITY_PREFETCH, 20.0)
                parsed = _parse_number(got.text if got else "")
                if parsed is None:
                    continue
                value, style = parsed
                if style == "bare" and bw > 60:
                    continue
                if c - a > 0.045 * W and style != "bare":  # すぐ右の本文や書き込みとつながっている
                    c = min(c, a + _number_width(got, style, sub.shape[1] + 16) - 8)
                found.append({"page": p.page, "box": [a / W, b / H, c / W, d / H], "value": value,
                              "style": style, "sure": False})
            step()
        # かっこ・「問」が付き、x が答案全体でそろう物だけを確実とする
        for style in ("paren", "toi"):
            same = [n for n in found if n["style"] == style]
            if not same:
                continue
            xs = np.array([n["box"][0] for n in same])
            home = xs[(abs(xs[:, None] - xs[None]) <= 0.01).sum(1).argmax()]
            for n in same:
                n["sure"] = bool(abs(n["box"][0] - home) <= 0.012)
        # かっこも「問」もない数字は、確実な番号と同じ列にある物だけを弱い候補に残す
        columns = [n["box"][0] for n in found if n["sure"]]
        found = [n for n in found if n["style"] != "bare" or not columns
                 or min(abs(n["box"][0] - x) for x in columns) <= 0.02]
        major, out = None, []
        found.sort(key=lambda n: (n["page"], n["box"][1]))
        for i, n in enumerate(found):
            if n["style"] == "major":
                major = n["value"]
                inside = next((m for m in found[i + 1:] if m["style"] == "major" or m["sure"]), None)
                if inside is None or inside["style"] == "major":  # 中に小問がない大問は、その番号が設問の番号
                    out.append({**n, "style": "boxed", "sure": True, "major": None, "question_id": str(major)})
                continue
            n["major"], n["question_id"] = major, _question_id(major, n)
            out.append(n)
        if any(n["style"] == "boxed" for n in out):  # 番号が四角の用紙では、裸の数字は答案の書き込み
            out = [n for n in out if n["style"] != "bare"]
        return out

    # ---- 解答欄 ----

    def _answer_field(self, gray: np.ndarray, page: int, box: Box, lines: list[tuple[list[float], list[float]]],
                      taken: list[Box], numbers: list[dict], use_ocr: bool) -> dict:
        exclude = taken + [n["box"] for n in numbers if n["page"] == page]
        rows = [r for r in _rows_from_lines(lines) if _lower_ink(gray, box, r, exclude) > ROW_INK]
        f = _field("", "answer", page, box, None, 0.9, [])
        f["rows"], f["rows_origin"] = rows, "rule"
        f["content"] = "文" if rows else "空欄"
        f["script"] = self._script(gray, box, rows, exclude, use_ocr)
        if rows and use_ocr and box[2] - box[0] <= 0.22 and "記号" in self._label_left(gray, box):
            f["content"] = "記号"
        return f

    def _bracket_fields(self, gray: np.ndarray, p: PageLayout, numbers: list[dict], answers: list[dict], use_ocr: bool) -> list[dict]:
        """「カッコを付けなさい」の英文。番号と「【（ ）2つ】」の指示の間にある印刷の行を、和訳とは別の解答欄にする。"""
        out = []
        mine = sorted((n for n in numbers if n["page"] == p.page and n["sure"]), key=lambda n: n["box"][1])
        right = max((s.mid / p.width for s in p.verticals
                     if 0.8 < s.mid / p.width < 0.97 and s.length > 0.3 * p.height), default=0.93) - 0.003
        for i, n in enumerate(mine):
            end = mine[i + 1]["box"][1] if i + 1 < len(mine) else FOOTER_Y
            tops = [f["box"][1] for f in answers if f["page"] == p.page and n["box"][1] < f["box"][1] < end]
            if not use_ocr or not tops or min(tops) - n["box"][1] < 0.03:
                continue
            box = [n["box"][2] + 0.004, n["box"][1] - 0.012, right, min(tops) + 0.03]
            first = min((f for f in answers if f["page"] == p.page and f["box"][1] == min(tops)), key=lambda f: f["box"][0])
            asked = "訳" in self._label_left(gray, [*first["box"][:3], first["rows"][0]["bottom"][0] if first["rows"] else first["box"][1] + 0.05])
            rows, end_of_english = [], 0
            for row in _rows_from_ink(_without_tall(gray, box), box, [], floor=0.03):
                strip = ocr_strip(gray, build_row(gray, box, row["top"], row["bottom"], []))
                got = self._ocr.recognize(strip, PRIORITY_PREFETCH, 20.0) if strip is not None else None
                text = got.text if got else ""
                head = re.split(r"[【※]", text)[0]
                english = len(re.findall(r"[A-Za-z]{2,}", head)) >= (1 if rows else 2)
                hint = bool(_BRACKETS.search(text))
                atoms = build_row(gray, box, row["top"], row["bottom"], []).atoms
                note = bool(atoms) and atoms[-1][1] - atoms[0][0] < 0.35 * (box[2] - box[0]) * gray.shape[1]
                if english or not hint and not note:    # 書き込みが重なって読めない行は、後ろに英文か指示があれば英文の行とみなす
                    rows.append(row)
                if english:
                    end_of_english = len(rows)
                if hint:
                    asked = True
                    break
            rows = self._without_notes(gray, box, rows[:end_of_english])
            if not rows or not asked:
                continue
            xc = (box[0] + box[2]) / 2
            box[3] = rows[-1]["bottom"][0] + rows[-1]["bottom"][1] * xc + 0.008
            f = _field("", "answer", p.page, box, None, 0.7, ["bracket"])
            f["rows"], f["rows_origin"], f["content"], f["script"] = rows, "ink", "文", "en"
            out.append(f)
        return out

    @staticmethod
    def _without_notes(gray: np.ndarray, box: Sequence[float], rows: list[dict]) -> list[dict]:
        """英文の行の間に生徒が書いたメモを除く。印刷の行より間が詰まっていて、墨が少ない。"""
        ink = {id(r): sum(b - a for a, b in build_row(gray, box, r["top"], r["bottom"], []).atoms) for r in rows}
        rows = list(rows)
        while len(rows) > 1:
            gaps = [b["bottom"][0] - a["bottom"][0] for a, b in zip(rows, rows[1:])]
            k = int(np.argmin(gaps))
            if gaps[k] >= 0.0235:       # 印刷の行の間は、どの用紙でも 0.03 以上ある
                break
            rows.remove(min(rows[k:k + 2], key=lambda r: ink[id(r)]))
        return rows

    def _grid_field(self, gray: np.ndarray, page: int, grid: tuple[Box, int, int], use_ocr: bool) -> dict:
        outer, count, _ = grid
        step = (outer[3] - outer[1]) / count
        rows = [{"top": [outer[1] + i * step, 0.0], "bottom": [outer[1] + (i + 1) * step, 0.0], "text": None}
                for i in range(count)]
        rows = [r for r in rows if build_row(gray, outer, r["top"], r["bottom"]).atoms]
        f = _field("", "answer", page, list(outer), outer, 0.8, ["grid"])
        f["rows"], f["rows_origin"], f["content"] = rows, "rule", "文" if rows else "空欄"
        f["script"] = self._script(gray, outer, rows, [], use_ocr)
        return f

    def _script(self, gray: np.ndarray, box: Box, rows: list[dict], exclude: list[Box], use_ocr: bool) -> str:
        if not rows:
            return "mixed"  # 手がかりがない。書いてある行ができたら snap 側が行ごとに見分ける
        inks = [build_row(gray, box, r["top"], r["bottom"], exclude) for r in rows]
        if use_ocr:
            for row in inks[:3]:
                strip = ocr_strip(gray, row)
                got = self._ocr.recognize(strip, PRIORITY_PREFETCH, 20.0) if strip is not None else None
                script = text_script(got.text) if got else None
                if script == "ja":
                    return "ja"
                if script == "en" and got and got.score >= 0.75:
                    return "en"
        return ink_script(inks)

    def _label_left(self, gray: np.ndarray, box: Box) -> str:
        H, W = gray.shape
        x1 = int(box[0] * W) - 2
        return self._read(gray[int((box[3] - 0.03) * H):int((box[3] + 0.002) * H), max(0, x1 - int(0.075 * W)):x1])


# ======================================================================
# 枠の部品
# ======================================================================

def _field(field_id: str, role: str, page: int, box: Box, snap_ref: Box | None, confidence: float,
           reasons: list[str], source: str = "detect") -> dict:
    box = [float(min(1.0, max(0.0, v))) for v in box]
    return {
        "id": field_id, "question_id": None, "role": role, "page": page, "box": box,
        "origin": "auto" if source == "detect" else "template",
        "confirmed": False, "deleted": False, "content": None, "script": None,
        "rows": [], "rows_origin": None,
        "auto": {"source": source, "box": list(box), "snap_ref": [float(v) for v in snap_ref] if snap_ref else None,
                 "confidence": confidence, "reasons": list(reasons), "detector_version": DETECTOR_VERSION},
        "edit": None, "legacy": {},
    }


def _inside(box: Box, inset: tuple[float, float]) -> Box:
    dx, dy = inset
    return [box[0] + dx, box[1] + dy, box[2] - dx, box[3] - dy]


def _contains(outer: Sequence[float], inner: Sequence[float], tol: float = 0.004) -> bool:
    return (outer[0] - tol <= inner[0] and outer[1] - tol <= inner[1]
            and outer[2] + tol >= inner[2] and outer[3] + tol >= inner[3])


def _name_table(p: PageLayout) -> Box | None:
    """1ページ目の上にある、氏名などの表の外枠。"""
    cells = [b for b in p.boxes if b[3] < 0.28 and b[2] - b[0] > 0.05]
    best: list[Box] = []
    left = list(cells)
    while left:
        group = [left.pop()]
        grew = True
        while grew:
            joined = [c for c in left if any(
                c[0] <= g[2] + 0.004 and g[0] <= c[2] + 0.004 and c[1] <= g[3] + 0.004 and g[1] <= c[3] + 0.004
                for g in group)]
            left = [c for c in left if not any(c is j for j in joined)]
            group += joined
            grew = bool(joined)
        if len(group) > len(best):
            best = group
    if len(best) < 4:
        return None
    x0, y0 = min(b[0] for b in best), min(b[1] for b in best)
    x1, y1 = max(b[2] for b in best), max(b[3] for b in best)
    # 外の太い線がかすれて端の列や段が箱にならなくても、罫線の伸びから外枠が分かる
    for s in p.horizontals:
        if y0 - 0.004 <= s.mid / p.height <= y1 + 0.004 and s.lo / p.width <= x1 and s.hi / p.width >= x1 - 0.01:
            x0 = min(x0, s.lo / p.width)
    for s in p.verticals:
        if x0 - 0.004 <= s.mid / p.width <= x1 + 0.004 and s.lo / p.height <= y1 and s.hi / p.height >= y1 - 0.01:
            y0 = min(y0, s.lo / p.height)
    return [x0, y0, x1, y1]


def _score_boxes(layouts: list[PageLayout], gray: dict[int, np.ndarray]) -> list[tuple[int, Box]]:
    """右側の小箱を大きさと x で集め、いちばん多い組を得点欄とする。"""
    cand = []
    for p in layouts:
        for b in p.boxes:
            w, h = b[2] - b[0], (b[3] - b[1]) * p.height / p.width
            if b[0] > 0.6 and 0.03 <= w <= 0.13 and 0.03 <= h <= 0.13:
                x0, x1 = int(b[0] * p.width) + 6, int(b[2] * p.width) - 6
                y0, y1 = int(b[1] * p.height) + 6, int(b[3] * p.height) - 6
                if (gray[p.page][y0:y1, x0:x1] < 128).mean() < 0.25:  # QR の角は中が黒い
                    cand.append((p.page, b, w, h, (b[0] + b[2]) / 2))
    if not cand:
        return []
    v = np.array([c[2:] for c in cand])
    near = (abs(v[:, None] - v[None]) <= np.array([0.008, 0.008, 0.02])).all(2)
    out = [(cand[i][0], cand[i][1]) for i in np.flatnonzero(near[near.sum(1).argmax()])]
    return out + _smudged_scores(layouts, out) if len(out) >= 3 else out


def _smudged_scores(layouts: list[PageLayout], found: list[tuple[int, Box]]) -> list[tuple[int, Box]]:
    """汚れや書き込みで縦の線が読めず、箱にならなかった得点欄。ほかの得点欄と同じ左右・同じ高さに、上下の線がある所。"""
    x0, x1, tall = (float(np.median(v)) for v in zip(*((b[0], b[2], b[3] - b[1]) for _, b in found)))
    out = []
    for p in layouts:
        edges = sorted(s.mid / p.height for s in p.horizontals
                       if abs(s.lo / p.width - x0) <= 0.012 and -0.012 <= s.hi / p.width - x1 <= 0.025)
        for top in edges:
            bottom = next((y for y in edges if abs(y - top - tall) <= 0.004), None)
            if bottom is None or any(q == p.page and b[1] < bottom and b[3] > top for q, b in found + out):
                continue
            out.append((p.page, [x0, top, x1, bottom]))
    return out


def _guess_special(layouts: list[PageLayout], scores: list[tuple[int, Box]]) -> list[tuple[int, Box, str, float, list[str]]]:
    """OCR がないとき: 最後のページの下 30% の箱に、並びと大きさから仮の種類を付ける。必ず人が確かめる。"""
    if not layouts:
        return []
    p = layouts[-1]
    mine = [b for q, b in scores if q == p.page]
    boxes = [b for b in p.boxes if b[1] > 0.7 and b[3] < 0.96 and b[2] - b[0] >= 0.05
             and not any(b is m for m in mine)]
    boxes = [b for b in boxes if not any(o is not b and _contains(b, o) for o in boxes)]
    wide = sorted((b for b in boxes if b[2] - b[0] >= 0.2), key=lambda b: b[0])
    slim = sorted((b for b in boxes if b[2] - b[0] < 0.2), key=lambda b: b[1])
    out = []
    why = ["heading_not_read"]
    if wide:
        out.append((p.page, wide[-1], "overall", 0.4, why))
    if len(wide) > 1:
        out.append((p.page, wide[0], "message", 0.4, why))
    for role, b in zip(("total", "grader"), slim):
        out.append((p.page, b, role, 0.4, why))
    return out


def _open_overall(layouts: list[PageLayout], found: list[tuple[int, Box, str, float, list[str]]]
                  ) -> list[tuple[int, Box, str, float, list[str]]]:
    """右の線がかすれて箱にならない講評欄。総得点欄・添削者欄の右から、横線の右の端まで。"""
    by_role = {f[2]: f for f in found}
    if "overall" in by_role or "total" not in by_role:
        return []
    page, total = by_role["total"][:2]
    below = by_role.get("grader") or by_role.get("message")
    if below is None or below[0] != page:
        return []
    p = next(p for p in layouts if p.page == page)
    y0, y1 = total[1], below[1][3]
    ends = [s.hi / p.width for s in p.horizontals if s.lo / p.width < total[2] + 0.1
            and min(abs(s.mid / p.height - y) for y in (y0, y1)) <= 0.012]
    if not ends or max(ends) - total[2] < 0.2 or y1 - y0 < 0.05:
        return []
    return [(page, [total[2], y0, max(ends), y1], "overall", 0.6, ["open_box"])]


def _answer_groups(layouts: list[PageLayout], taken: dict[int, list[Box]]
                   ) -> list[tuple[int, Box, list[tuple[list[float], list[float]]]]]:
    """箱の辺でない横線を、左右がそろい行間の近い物どうしで組にする。→ (ページ, 枠, [(上の線, 下の線)…])"""
    groups: list[tuple[PageLayout, list[Stroke]]] = []
    for p in layouts:
        W, H = p.width, p.height
        rules = []
        sides = [v.mid for v in p.verticals if v.length > 0.4 * H]
        left = min((x for x in sides if x < 0.2 * W), default=None)
        right = max((x for x in sides if 0.8 * W < x < 0.97 * W), default=None)     # その外は紙の端の影
        for s in p.horizontals:
            y = s.mid / H
            if (left is not None and s.lo < left - 0.01 * W) or (right is not None and s.hi > right + 0.01 * W) or (
                    left is not None and right is not None and s.length > 0.95 * (right - left)):
                continue  # 用紙の外枠と、読み取りで入った横の筋
            if y > 0.915 and s.length < 0.2 * W:
                continue  # 欄外の印刷とQRの線
            if s.length < 0.09 * W or not 0.2 < y < FOOTER_Y or s.lo > 0.8 * W:
                continue
            if any(_touch(s, v) and (abs(v.mid - s.lo) <= 12 or abs(v.mid - s.hi) <= 12) and v.length > 0.03 * H
                   for v in p.verticals):
                continue  # 箱の辺
            if any(b[0] <= (s.lo + s.hi) / 2 / W <= b[2] and b[1] - 0.004 <= y <= b[3] + 0.004
                   for b in taken[p.page] + [g[0] for g in p.grids]):
                continue
            rules.append(s)
        rules.sort(key=lambda s: s.mid)
        mine: list[list[Stroke]] = []
        for s in rules:
            alone = not any(o is not s and abs(o.mid - s.mid) <= 0.01 * H for o in rules)
            for g in mine:
                last = g[-1]
                left = s.lo - last.lo
                # 1行目だけは、行頭の印刷（「It is」など）のぶん右から始まってよい
                fits = abs(left) <= ALIGN * W or (len(g) == 1 and left < 0 and alone and g[0].length >= 0.3 * W)
                step = float(np.median([b.mid - a.mid for a, b in zip(g, g[1:])])) if len(g) > 1 else 0.0
                if step and abs(s.mid - last.mid - 2 * step) <= 0.15 * step and abs(left) <= ALIGN * W and abs(s.hi - last.hi) <= ALIGN * W:
                    g += [replace(last, a=(last.a + s.a) / 2, b=(last.b + s.b) / 2), s]  # 間の罫線が筆跡で見えない
                    break
                # マス目の最後の、途中で終わる行
                short = step and abs(left) <= 0.01 * W and s.hi < last.hi and abs(s.mid - last.mid - step) <= 0.15 * step
                if short or (0.02 * H <= s.mid - last.mid <= MAX_PITCH * H and fits and abs(s.hi - last.hi) <= ALIGN * W):
                    g.append(s)
                    break
            else:
                mine.append([s])
        groups += [(p, g) for g in mine]
    pitches = [(b.mid - a.mid) / p.height for p, g in groups for a, b in zip(g, g[1:])]
    # マス目の上の線と下の線の間は、行の間隔ではない。混ぜると、1行だけの欄が低くなって浮いた字の頭が切れる
    pitches = [v for v in pitches if v >= MIN_PITCH] or pitches
    pitch = float(np.median(pitches)) if pitches else PITCH
    out = []
    for p, g in groups:
        W, H = p.width, p.height
        lines = [[s.a / H, s.b * W / H] for s in g]
        own = float(np.median(np.diff([s.mid / H for s in g]))) if len(g) > 1 else pitch
        ceiling = max((s.mid / H for s in p.horizontals if s.mid < g[0].mid - 0.02 * H
                       and s.lo < g[0].hi and s.hi > g[0].lo and s.length > 0.3 * W), default=0.0)
        top = [max(lines[0][0] - own, ceiling - lines[0][1] * 0.5 + 0.003 if ceiling else 0.0), lines[0][1]]
        pairs = list(zip([top] + lines[:-1], lines))
        x0, x1 = min(s.lo for s in g) / W, max(s.hi for s in g) / W
        xc = (x0 + x1) / 2
        box = [x0, top[0] + top[1] * xc, x1, lines[-1][0] + lines[-1][1] * xc + 0.004]
        out.append((p.page, box, pairs))
    return out


def _rows_from_lines(lines: Iterable[tuple[Sequence[float], Sequence[float]]]) -> list[dict]:
    return [{"top": [float(v) for v in t], "bottom": [float(v) for v in b], "text": None} for t, b in lines]


def _lower_ink(gray: np.ndarray, box: Sequence[float], row: dict, exclude: Sequence[Box]) -> int:
    """行の下半分の墨。上の行のはみ出しだけの行を、書いてある行と数えないため。"""
    ink = build_row(gray, box, row["top"], row["bottom"], exclude)
    used = np.zeros(ink.width, bool)
    for a, b in ink.atoms:
        used[a:b + 1] = True
    return int(ink.mask[ink.height // 2:, used].sum())


def compute_rows(gray: np.ndarray, box: Sequence[float], exclude: Sequence[Box] = (),
                 layout: PageLayout | None = None) -> tuple[list[dict], str]:
    """人が置いた・動かした解答欄の行を求め直す。→ (rows, rows_origin)

    枠の中に罫線があればその間を行にし（"rule"）、なければ筆跡の並びから作る（"ink"）。
    """
    layout = layout or analyze_page(gray, 1)
    W, H = layout.width, layout.height
    xc = (box[0] + box[2]) / 2
    rules = []
    for s in layout.horizontals:
        y = s.at(xc * W) / H
        cover = (min(s.hi / W, box[2]) - max(s.lo / W, box[0])) / max(1e-6, box[2] - box[0])
        if cover >= 0.5 and box[1] + 0.012 <= y <= box[3] + 0.006:
            rules.append([s.a / H, s.b * W / H])
    rules.sort(key=lambda r: r[0] + r[1] * xc)
    if rules:
        ys = [r[0] + r[1] * xc for r in rules]
        pitch = float(np.median(np.diff(ys))) if len(ys) > 1 else ys[0] - box[1]
        room = ys[0] - box[1]
        lines = [([rules[0][0] - (pitch if room >= 1.5 * pitch else room), rules[0][1]], rules[0])]
        lines += list(zip(rules, rules[1:]))
        if box[3] - ys[-1] >= 0.6 * pitch:  # 最後の罫線の下まで枠を広げたら、書き足しの行も見る
            lines.append((rules[-1], [rules[-1][0] + pitch, rules[-1][1]]))
        rows = _rows_from_lines(lines)
        return [r for r in rows if _lower_ink(gray, box, r, exclude) > ROW_INK], "rule"
    return _rows_from_ink(gray, box, exclude), "ink"


def _add_row_below(gray: np.ndarray, p: PageLayout, f: dict, others: Sequence[Box]) -> bool:
    """最後の罫線の下に生徒が書き足した行を、欄に足す。

    足りずに下へ書く人は多い。行がないと、そこをなぞっても指摘できない。印刷の線・ほかの枠にかかる所には足さない。
    """
    box, last = f["box"], f["rows"][-1]
    xc = (box[0] + box[2]) / 2
    end = last["bottom"][0] + last["bottom"][1] * xc
    if box[3] - end > 0.012:        # 途中の行で終わっている（下にまだ罫線がある）
        return False
    pitch = last["bottom"][0] - last["top"][0]
    row = {"top": list(last["bottom"]), "bottom": [last["bottom"][0] + pitch, last["bottom"][1]], "text": None}
    room = [box[0], end + 0.004, box[2], end + pitch]
    if room[3] > FOOTER_Y or any(b[0] < room[2] and b[2] > room[0] and b[1] < room[3] and b[3] > room[1] for b in others):
        return False
    for s in p.horizontals:
        y = s.mid / p.height
        if room[1] < y < room[3] and s.lo / p.width < room[2] and s.hi / p.width > room[0] and s.length > 0.04 * p.width:
            return False
    ink = build_row(gray, box, row["top"], row["bottom"], others)
    written = [(a, b) for a, b in ink.atoms if b - a >= 0.12 * ink.height]
    strokes = sum(int(ink.mask[:, a:b + 1].sum()) for a, b in written)
    used = np.zeros(ink.width, bool)
    for a, b in written:
        used[a:b + 1] = True
    lines = np.flatnonzero(ink.mask[:, used].any(1))
    if not len(lines) or lines[-1] - lines[0] < PRINT_TALL * p.height:      # 解答欄のあとに続く印刷の文（「last met.」など）
        return False
    if len(written) >= 2 and sum(b - a for a, b in written) >= 0.6 * ink.height and strokes >= 8 * ROW_INK:
        f["rows"].append(row)
        f["box"] = [box[0], box[1], box[2], end + pitch + 0.004]
        return True
    return False


def _without_tall(gray: np.ndarray, box: Sequence[float]) -> np.ndarray:
    """書き込んだカッコ（字より背の高い塊）を消した紙。カッコの端が、行の間に別の行を作らないようにする。"""
    H, W = gray.shape
    y0, y1, x0, x1 = int(box[1] * H), int(box[3] * H), int(box[0] * W), int(box[2] * W)
    part = gray[y0:y1, x0:x1].copy()
    n, label, stats, _ = cv2.connectedComponentsWithStats((part < 128).astype(np.uint8), connectivity=8)
    height = stats[1:, cv2.CC_STAT_HEIGHT]
    letters = height[(stats[1:, cv2.CC_STAT_AREA] >= 12) & (height > 0.004 * H)]
    if len(letters) < 8:
        return gray
    part[np.isin(label, 1 + np.flatnonzero(height > 1.4 * np.percentile(letters, 75)))] = 255
    out = gray.copy()
    out[y0:y1, x0:x1] = part
    return out


def _rows_from_ink(gray: np.ndarray, box: Sequence[float], exclude: Sequence[Box], floor: float = 0.1) -> list[dict]:
    """罫線のない欄: 筆跡の横の投影を谷で切り、行ごとに下端の直線を仮の罫線とする。"""
    H, W = gray.shape
    x0, y0, x1, y1 = int(box[0] * W), int(box[1] * H), int(np.ceil(box[2] * W)), int(np.ceil(box[3] * H))
    ink = gray[y0:y1, x0:x1] < 128
    if ink.size == 0:
        return []
    ink = ink.copy()
    pad = EXCLUDE_PAD
    for e in exclude:
        ink[max(0, int(e[1] * H) - y0 - pad):max(0, int(e[3] * H) - y0 + pad),
            max(0, int(e[0] * W) - x0 - pad):max(0, int(e[2] * W) - x0 + pad)] = False
    profile = np.convolve(ink.sum(1).astype(float), np.ones(5) / 5, "same")
    if profile.max() < 1:
        return []
    idx = np.flatnonzero(profile > floor * np.percentile(profile[profile > 0], 95))
    cut = np.flatnonzero(np.diff(idx) > 1)
    bands = [[int(a), int(b) + 1] for a, b in zip(idx[np.r_[0, cut + 1]], idx[np.r_[cut, len(idx) - 1]])]
    while len(bands) > 1:  # 濁点・句読点だけの低い帯は、近い帯へつなぐ
        heights = [b - a for a, b in bands]
        i = int(np.argmin(heights))
        if heights[i] >= 0.3 * np.median(heights) and heights[i] >= 10:
            break
        gaps = [(bands[k + 1][0] - bands[k][1], k) for k in (i - 1, i) if 0 <= k < len(bands) - 1]
        _, k = min(gaps)
        bands[k:k + 2] = [[bands[k][0], bands[k + 1][1]]]
    bands = [b for b in bands if b[1] - b[0] >= 10 and ink[b[0]:b[1]].sum() >= ROW_INK]
    if not bands:
        return []
    bottoms = []
    for a, b in bands:
        sub = ink[a:b]
        has = np.flatnonzero(sub.any(0))
        low = b - 1 - sub[::-1].argmax(0)[has]
        slope, base = 0.0, float(np.percentile(low, 80))
        keep = np.ones(len(has), bool)
        for _ in range(2):  # g・y の尾や句読点の外れ値を除いて2回
            if keep.sum() >= 60 and np.ptp(has[keep]) >= 0.3 * (x1 - x0):
                slope, base = np.polyfit(has[keep], low[keep], 1)
                slope = float(np.clip(slope, -0.05, 0.05))
                base = float(np.median(low[keep] - slope * has[keep]))
            keep = abs(low - slope * has - base) <= 0.2 * (b - a)
        bottoms.append((float(base) + RULE_CLEAR, slope))
    xc = (x1 - x0) / 2
    mids = [b + s * xc for b, s in bottoms]
    tall = max(b - a for a, b in bands) + 2 * RULE_CLEAR
    pitch = max(float(np.median(np.diff(mids))), 20.0) if len(mids) > 1 else float(tall)
    rows = []
    for i, (base, slope) in enumerate(bottoms):
        up = min(pitch, mids[i] - mids[i - 1]) if i else pitch
        b = slope * W / H
        a = (base + y0 - slope * x0) / H
        rows.append(([a - up / H, b], [a, b]))
    return _rows_from_lines(rows)


RULE_CLEAR = 6  # 筆跡の下端から仮の罫線までの画素


# ======================================================================
# 設問に結ぶ
# ======================================================================

def _parse_number(text: str) -> tuple[int, str] | None:
    text = text.strip()
    for pattern, style in ((_NUMBER, "paren"), (_TOI, "toi"), (_BARE, "bare")):
        m = pattern.match(text)
        if m and 1 <= int(m.group(1)) <= 40:
            return int(m.group(1)), style
    return None


def _number_width(got: OcrResult, style: str, width: int) -> int:
    """「(4)」「問1」の終わりの位置（切り抜きの画素）。次の字との中ほどで切る。"""
    text = "".join(c.char for c in got.chars)
    m = (_NUMBER if style == "paren" else _TOI).match(text)
    end = m.end() if m else len(text)
    if not 0 < end < len(got.chars):
        return width
    return int((got.chars[end - 1].x + got.chars[end].x) / 2 * width)


def _question_id(major: int | None, n: dict) -> str:
    own = f"({n['value']})" if n["style"] == "paren" else str(n["value"])
    return f"{major}-{own}" if major is not None else own


def _fill_ids(read: Sequence[str | None]) -> list[str]:
    """読めなかった番号と、前と同じ番号を、続きの番号にする。"""
    out: list[str] = []
    for q in read:
        if q is None or q in out:
            m = re.match(r"^(.*?)(\d+)(\)?)$", out[-1]) if out else None
            q = f"{m[1]}{int(m[2]) + 1}{m[3]}" if m else "1"
            while q in out:
                m = re.match(r"^(.*?)(\d+)(\)?)$", q)
                q = f"{m[1]}{int(m[2]) + 1}{m[3]}"
        out.append(q)
    return out


def link_by_order(fields: Sequence[dict], question_ids: Sequence[str]) -> list[str | None]:
    """設問の決まっていない枠を、用紙の順（ページ → 上から下）で設問に当てる。→ 枠ごとの設問 ID

    もう決まっている枠は変えない。小問番号（なければ得点欄、解答欄）を設問の頭とし、ほかの枠はその設問に入れる。
    用紙の設問のほうが多いときは、余りを前の設問（最後は、最後の設問）に入れる。
    """
    rank = {q: n for n, q in enumerate(question_ids)}
    out = [f["question_id"] if f["question_id"] in rank else None for f in fields]
    if not rank or all(out):
        return out
    kinds: dict[str, list[int]] = {"number": [], "score": [], "answer": [], "weak": []}
    for n in sorted(range(len(fields)), key=lambda n: (fields[n]["page"], fields[n]["box"][1], fields[n]["box"][0])):
        weak = "weak_candidate" in (fields[n]["auto"] or {}).get("reasons", [])
        kinds["weak" if weak and fields[n]["role"] == "number" else fields[n]["role"]].append(n)
    heads = kinds["number"]
    if not any(out):  # 番号の読み落としがあれば、得点欄のほうが設問の数に合う
        heads = min(heads, kinds["score"], key=lambda k: (len(k) != len(rank), -len(k)))
    heads = heads or kinds["score"] or kinds["answer"] or kinds["weak"]
    if not heads:
        return out

    def head_of(f: dict) -> int:
        """この枠が入る設問の頭（`heads` の何番目か）。"""
        middle = (f["box"][1] + f["box"][3]) / 2
        same = [i for i, n in enumerate(heads) if fields[n]["page"] == f["page"]]
        if fields[heads[0]]["role"] != "number" and same:
            return min(same, key=lambda i: abs(sum(fields[heads[i]]["box"][1::2]) / 2 - middle))
        y, lift = (f["box"][1] + 0.045, 0.01) if f["role"] == "answer" else (middle, 0.03)
        above = [i for i, n in enumerate(heads) if (fields[n]["page"], fields[n]["box"][1] - lift) <= (f["page"], y)]
        return above[-1] if above else 0

    inside = {n: head_of(f) for n, f in enumerate(fields) if n not in heads}
    for n, i in inside.items():  # 頭だけが決まっていなければ、中の枠に合わせる
        out[heads[i]] = out[heads[i]] or out[n]
    used, last = {q for q in out if q}, -1
    for i, n in enumerate(heads):
        if out[n] is None:
            limit = next((rank[out[m]] for m in heads[i + 1:] if out[m]), len(question_ids))
            free = (k for k in range(last + 1, limit) if question_ids[k] not in used)
            out[n] = question_ids[next(free, last if last >= 0 else min(limit, len(question_ids) - 1))]
            used.add(out[n])
        last = rank[out[n]]
    for n, i in inside.items():
        out[n] = out[n] or out[heads[i]]
    return out


def _link(numbers: list[dict], number_fields: list[dict], scores: list[dict], answers: list[dict],
          question_ids: Sequence[str] | None) -> list[str]:
    """小問番号から次の番号までを1設問とし、その中の得点欄・解答欄を結ぶ。

    `question_ids` があれば、名前や数が合わなくても用紙の順に全部を結ぶ。なければ、余りは結ばずに警告する。
    """
    warnings: list[str] = []
    order = [(n, f) for n, f in zip(numbers, number_fields) if n["sure"]]
    seen: dict[str, int] = {}
    for n, _ in order:
        seen[n["question_id"]] = seen.get(n["question_id"], 0) + 1
    ids = [n["question_id"] if seen[n["question_id"]] == 1 else None for n, _ in order]
    if any(i is None for i in ids):
        warnings.append("duplicate_number")
    if question_ids is not None:
        known = set(question_ids)
        if not all(i in known for i in ids) and len(question_ids) == len(order):
            ids = list(question_ids)  # 数がちょうど合えば、用紙の順に当てる
        elif not any(i in known for i in ids):
            majors = list(dict.fromkeys(n["major"] for n, _ in order))
            if None not in majors and len(majors) == len(question_ids):  # 大問の数だけ登録してある
                ids = [question_ids[majors.index(n["major"])] for n, _ in order]
        ids = [i if i in known else None for i in ids]

    in_order = sorted(scores, key=lambda f: (f["page"], f["box"][1]))
    if order:
        for (_, f), q in zip(order, ids):
            f["question_id"] = q
        for f, lift in [(f, 0.03) for f in scores] + [(f, 0.01) for f in answers]:
            # 得点欄は番号より少し上から始まることがある
            y = (f["box"][1] + f["box"][3]) / 2 if f["role"] == "score" else f["box"][1] + 0.045
            owner = None
            for (n, _), q in zip(order, ids):
                if n["page"] == f["page"] and n["box"][1] - lift <= y:
                    owner = q
            f["question_id"] = owner
    if order and question_ids and len(scores) == len(question_ids) and [f["question_id"] for f in in_order] != list(question_ids):
        # 番号を読み落とした・読み違えた。得点欄は設問と同じ数だけあるので、用紙の順に当てる。
        # 得点欄は解答欄の下のほうにそろうので、ほかの枠は、真ん中より下に終わる最初の得点欄の設問に入れる
        for f, q in zip(in_order, question_ids):
            if f["question_id"] != q:
                f["auto"]["reasons"].append("linked_by_order")
            f["question_id"] = q
        for f in number_fields + answers:
            near = [s for s in in_order if s["page"] == f["page"]]
            if near and (f["role"] == "answer" or f["question_id"] not in {s["question_id"] for s in near}):
                middle = (f["box"][1] + f["box"][3]) / 2
                f["question_id"] = next((s for s in near if s["box"][3] + 0.01 >= middle), near[-1])["question_id"]
    if question_ids:
        fields = number_fields + scores + answers
        for f, q in zip(fields, link_by_order(fields, question_ids)):
            if f["question_id"] != q:
                f["question_id"] = q
                f["auto"]["reasons"].append("linked_by_order")

    count: dict[str, int] = {}
    for f in scores:
        if f["question_id"]:
            count[f["question_id"]] = count.get(f["question_id"], 0) + 1
    for f in scores + answers:
        if f["question_id"] is None:
            f["auto"]["reasons"].append("unlinked")
        elif f["role"] == "score" and count[f["question_id"]] > 1:
            f["auto"]["reasons"].append("duplicate_score")
    if any(v > 1 for v in count.values()):
        warnings.append("duplicate_score")
    if any(f["question_id"] is None for f in scores):
        warnings.append("unlinked_score")
    if any(f["question_id"] is None for f in answers):
        warnings.append("unlinked_answer")
    return warnings


def _guess_missing(role: str, have: list[dict], answers: list[dict], question_ids: Sequence[str]) -> list[dict]:
    """線がかすれた得点欄や読めなかった小問番号を、同じ答案のほかの設問と同じ並びに置く。"""
    ends = {q: [min(g, key=lambda f: f["box"][1]), max(g, key=lambda f: f["box"][3])] for q in question_ids
            if (g := [f for f in answers if f["question_id"] == q and f["page"] == min(
                (a["page"] for a in answers if a["question_id"] == q), default=0)])}
    of = {f["question_id"]: f for f in have if "weak_candidate" not in f["auto"]["reasons"]}
    side = 0 if role == "number" else 1      # 番号は解答欄の上、得点欄は解答欄の下にそろう
    known = {q: (of[q]["box"], ends[q][side]["box"][1 + 2 * side]) for q in ends if q in of and of[q]["page"] == ends[q][side]["page"]}
    number = side == 0
    if len(known) < 2 and not number:
        return []
    out = []
    for q, pair in ends.items():
        if any(f["question_id"] == q for f in have):
            continue
        kin = [v for k, v in known.items() if k.rpartition("-")[0] == q.rpartition("-")[0]] or list(known.values())
        x0, w, h, dy = np.median([[b[0], b[2] - b[0], b[3] - b[1], b[1 + 2 * side] - y] for b, y in kin], axis=0) if len(known) >= 2 else (
            max(0.03, pair[0]["box"][0] - 0.05), 0.035, 0.02, 0.006)      # どの番号も読めない用紙では、解答欄のすぐ左
        y = pair[side]["box"][1 + 2 * side] + dy
        top = y if side == 0 else y - h
        f = _field("", role, pair[side]["page"], [x0, top, x0 + w, top + h], None, 0.4, ["guessed_place"])
        f["question_id"] = q
        out.append(f)
    return out


def _name_fields(fields: list[dict]) -> None:
    """答案の中で一意な ID を付ける。解答欄は <設問ID>（複数なら -1, -2…）、ほかは <設問ID>/<role>。"""
    answers: dict[str, list[dict]] = {}
    for f in fields:
        if f["role"] == "answer" and f["question_id"]:
            answers.setdefault(f["question_id"], []).append(f)
    for q, group in answers.items():
        group.sort(key=lambda f: (f["page"], round(f["box"][1], 2), f["box"][0]))
        for i, f in enumerate(group, 1):
            f["id"] = q if len(group) == 1 else f"{q}-{i}"
    used = {f["id"] for f in fields if f["role"] == "answer" and f["id"]}
    serial: dict[str, int] = {}
    for f in sorted(fields, key=lambda f: (f["page"], f["box"][1], f["box"][0])):
        if f["id"] and f["role"] == "answer":
            continue
        base = f"{f['question_id']}/{f['role']}" if f["question_id"] else (
            f["role"] if f["role"] in SINGLE_ROLES + ("name",) else None)
        if base is None or base in used:
            stem = base or f["role"]
            while True:
                serial[stem] = serial.get(stem, 1 if base else 0) + 1
                base = f"{stem}-{serial[stem]}"
                if base not in used:
                    break
        f["id"] = base
        used.add(base)


# ======================================================================
# 用紙の型
# ======================================================================

@dataclass(frozen=True)
class Affine:
    """x' = ax*x + bx, y' = ay*y + by（ページ割合）"""

    ax: float = 1.0
    bx: float = 0.0
    ay: float = 1.0
    by: float = 0.0

    def box(self, b: Sequence[float]) -> Box:
        return [self.ax * b[0] + self.bx, self.ay * b[1] + self.by, self.ax * b[2] + self.bx, self.ay * b[3] + self.by]

    def line(self, eq: Sequence[float]) -> list[float]:
        """y = a + b x を写した直線。"""
        slope = self.ay * eq[1] / self.ax
        return [self.ay * eq[0] + self.by - slope * self.bx, slope]

    def inverse(self) -> "Affine":
        return Affine(1 / self.ax, -self.bx / self.ax, 1 / self.ay, -self.by / self.ay)


def make_template(name: str, fields: Sequence[dict], page_boxes: Sequence[Sequence[Box]],
                  page_skew_deg: Sequence[float], source_sha256: str, template_id: str | None = None) -> dict:
    """確定した枠から SheetTemplate を作る。答案の字・氏名・元のファイル名は入れない。"""
    out = []
    for f in fields:
        if f.get("deleted"):
            continue
        auto = f.get("auto") or {}
        near = _nearest_box(f["box"], page_boxes[f["page"] - 1]) if f["role"] != "answer" else None
        out.append({
            "id": f["id"], "question_id": f["question_id"], "role": f["role"], "page": f["page"],
            "box": list(f["box"]), "snap_box": list(auto["snap_ref"]) if auto.get("snap_ref") else near,
            "rows": [{"top": list(r["top"]), "bottom": list(r["bottom"]), "text": None} for r in f["rows"]],
        })
    return {
        "schema_version": 1, "id": template_id or str(uuid.uuid4()), "name": name, "version": 1,
        "page_count": len(page_boxes), "made_from_sha256": source_sha256,
        "page_boxes": [[list(b) for b in boxes] for boxes in page_boxes],
        "page_skew_deg": list(page_skew_deg), "fields": out,
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def _nearest_box(box: Sequence[float], boxes: Sequence[Box], reach: float = 0.012) -> Box | None:
    best = min(boxes, key=lambda b: max(abs(p - q) for p, q in zip(b, box)), default=None)
    if best is None or max(abs(p - q) for p, q in zip(best, box)) > reach:
        return None
    return list(best)


def rank_templates(templates: Sequence[dict], page_boxes: Sequence[Sequence[Box]], limit: int = 3) -> list[dict]:
    """ページ数が同じ型を、箱の並びが似ている順に。位置合わせで採れるかは apply_template の matched で決める。"""
    def print_of(pages: Sequence[Sequence[Box]]) -> set[tuple]:
        return {(i, *(round(v / 0.02) for v in ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, b[2] - b[0], b[3] - b[1])))
                for i, boxes in enumerate(pages) for b in boxes}

    mine = print_of(page_boxes)
    scored = []
    for t in templates:
        if t["page_count"] != len(page_boxes):
            continue
        other = print_of(t["page_boxes"])
        scored.append((len(mine & other) / max(1, len(mine | other)), t))
    return [t for _, t in sorted(scored, key=lambda s: -s[0])[:limit]]


def align_boxes(source: Sequence[Box], target: Sequence[Box], size_pt: tuple[float, float],
                tolerance_pt: float = 2.5) -> tuple[Affine, list[tuple[Box, Box]]]:
    """型の箱をこの答案の箱へ重ねる倍率と位置。→ (変換, 合った組)"""
    PW, PH = size_pt
    scale = np.array([PW, PH, PW, PH])
    pairs = []
    for m in source:
        for d in target:
            dw = abs((d[2] - d[0]) - (m[2] - m[0])) * PW
            dh = abs((d[3] - d[1]) - (m[3] - m[1])) * PH
            if (dw <= 4 + 0.08 * (m[2] - m[0]) * PW and dh <= 4 + 0.08 * (m[3] - m[1]) * PH
                    and max(abs(p - q) for p, q in zip(m, d)) <= 0.06):
                pairs.append((m, d))
    # スキャンの外で押された角の印などは、中身がずれても動かない。ほかに2組以上あれば外す
    # 動いていない相手がある箱は、動いた組に数えない。同じ高さの行が並ぶ表では、1行ずれた組が正しい組より多く残ってしまう
    still = [(m, d) for m, d in pairs if (abs(np.subtract(m, d)) * scale).max() < 0.6]
    settled = {tuple(m) for m, _ in still}, {tuple(d) for _, d in still}
    moving = [(m, d) for m, d in pairs if tuple(m) not in settled[0] and tuple(d) not in settled[1]]
    if len(moving) >= 2:
        got = _best_fit(moving, scale, tolerance_pt)
        whole = _best_fit(pairs, scale, tolerance_pt)
        if len(got[1]) >= 2 and len(got[1]) + 1 >= len(whole[1]) - len(still):
            return got
        return whole
    return _best_fit(pairs, scale, tolerance_pt)


def _best_fit(pairs: list[tuple[Box, Box]], scale: np.ndarray, tol: float) -> tuple[Affine, list[tuple[Box, Box]]]:
    if not pairs:
        return Affine(), []
    M, D = np.array([p[0] for p in pairs]), np.array([p[1] for p in pairs])

    def matched(t: Affine) -> tuple[list[int], float]:
        moved = M * [t.ax, t.ay, t.ax, t.ay] + [t.bx, t.by, t.bx, t.by]
        err = (abs(moved - D) * scale).max(1)
        used_m: set[tuple] = set()
        used_d: set[tuple] = set()
        keep, total = [], 0.0
        for i in np.argsort(err):
            if err[i] > tol:
                break
            a, b = tuple(M[i]), tuple(D[i])
            if a in used_m or b in used_d:
                continue
            used_m.add(a)
            used_d.add(b)
            keep.append(int(i))
            total += float(err[i])
        return keep, total

    trials = [_solve(M[[i]], D[[i]]) for i in range(len(pairs))]
    centers = (M[:, :2] + M[:, 2:]) / 2
    if len(pairs) <= 60:
        trials += [_solve(M[[i, j]], D[[i, j]]) for i in range(len(pairs)) for j in range(i + 1, len(pairs))
                   if abs(centers[i] - centers[j]).max() >= 0.25]
    best_key, best_keep = None, []
    for t in trials:
        if t is None:
            continue
        keep, total = matched(t)
        if not keep:
            continue
        spread = round(float(max(np.ptp(M[keep][:, [0, 2]]), np.ptp(M[keep][:, [1, 3]]))) / 0.05)
        key = (len(keep), spread, -total)
        if best_key is None or key > best_key:
            best_key, best_keep = key, keep
    if not best_keep:
        return Affine(), []
    fit = _solve(M[best_keep], D[best_keep]) or Affine()
    keep = matched(fit)[0] or best_keep
    fit = _solve(M[keep], D[keep]) or fit
    return fit, [pairs[i] for i in keep]


def _solve(m: np.ndarray, d: np.ndarray) -> Affine | None:
    """最小二乗。広がりの足りない軸は、もう一方の軸の倍率を借りる。"""
    axes: list[float | None] = []
    for ks in ([0, 2], [1, 3]):
        x, y = m[:, ks].ravel(), d[:, ks].ravel()
        axes.append(float(np.polyfit(x, y, 1)[0]) if np.ptp(x) >= 0.25 else None)
    ax, ay = axes[0] or axes[1] or 1.0, axes[1] or axes[0] or 1.0
    if not (0.90 <= ax <= 1.10 and 0.90 <= ay <= 1.10):
        return None
    bx = float((d[:, [0, 2]] - ax * m[:, [0, 2]]).mean())
    by = float((d[:, [1, 3]] - ay * m[:, [1, 3]]).mean())
    return Affine(ax, bx, ay, by)


def apply_template(template: dict, pdf: str | Path, *, cache: PageCache | None = None, ocr: OcrEngine | None = None,
                   use_ocr: bool = True, doc_key: str | None = None) -> dict:
    """型の枠をこの答案へ写し、近い箱・罫線・印刷へ吸着させる。

    → {"matched": bool, "fields": Field[], "transforms": [[ax,bx,ay,by]…], "page_boxes", "page_skew_deg", "warnings"}
    matched が False なら型が合っていない。型なしの検出（LayoutDetector.detect）に戻すこと。
    """
    cache = cache or get_page_cache()
    detector = LayoutDetector(cache, ocr)
    use_ocr = use_ocr and detector._ocr.enabled
    layouts = detector.pages(pdf, doc_key)
    base = {"page_boxes": [p.boxes for p in layouts], "page_skew_deg": [p.skew_deg for p in layouts]}
    if len(layouts) != template["page_count"]:
        return {"matched": False, "fields": [], "transforms": [], "warnings": ["page_count"], **base}
    sizes = cache.info(pdf, doc_key).page_sizes_pt
    transforms, hits, warnings, matched = [], [], [], True
    for p, boxes in zip(layouts, template["page_boxes"]):
        t, pairs = align_boxes(boxes, p.boxes, sizes[p.page - 1])
        transforms.append(t)
        hits.append(len(pairs))
        if boxes and len(pairs) < 3 and len(pairs) < 0.6 * len(boxes):
            matched = False
            warnings.append(f"page_{p.page}_not_matched")

    fields, by_page = [], {}
    for tf in template["fields"]:
        page = tf["page"]
        p, t = layouts[page - 1], transforms[page - 1]
        size = sizes[page - 1]
        gray = cache.gray(pdf, page, doc_key=doc_key)
        moved, snap_ref, reasons = t.box(tf["box"]), None, []
        shift = 0.0
        if tf["snap_box"]:
            ref = t.box(tf["snap_box"])
            near = _snap_target(ref, p.boxes, size)
            if near is None:
                reasons.append("box_not_found")
            else:
                shift = max(abs(a - b) * s for a, b, s in zip(near, ref, (*size, *size)))
                moved = [m + n - r for m, n, r in zip(moved, near, ref)]
                snap_ref = near
        elif tf["role"] == "number":
            moved, shift = _recenter(gray, moved, size)
            if shift > 3:
                reasons.append("number_moved")
        if shift > 4:
            reasons.append("moved_far")
        if hits[page - 1] < 2 and template["page_boxes"][page - 1]:
            reasons.append("few_marks")
        if abs(p.skew_deg) > 0.5:
            reasons.append("skewed")
        f = _field(tf["id"], tf["role"], page, moved, snap_ref, 0.5 if reasons else 0.95, reasons, "template")
        f["question_id"] = tf["question_id"]
        fields.append(f)
        by_page.setdefault(page, []).append(f)

    for tf, f in zip(template["fields"], fields):
        if f["role"] != "answer":
            continue
        p, t = layouts[f["page"] - 1], transforms[f["page"] - 1]
        gray = cache.gray(pdf, f["page"], doc_key=doc_key)
        exclude = [o["box"] for o in by_page[f["page"]] if o["role"] in ("score", "number", "total", "grader")]
        box, moved = _snap_answer(f["box"], p, sizes[f["page"] - 1])
        if moved is None and tf["rows"]:
            f["auto"]["reasons"].append("rules_not_found")
            f["auto"]["confidence"] = 0.5
        f["box"], f["auto"]["box"] = box, list(box)
        rows, origin = compute_rows(gray, box, exclude, p)
        if origin == "ink" and tf["rows"]:  # 罫線がかすれて見つからない。型の線を写して使う
            lines = [(t.line(r["top"]), t.line(r["bottom"])) for r in tf["rows"]]
            rows = [r for r in _rows_from_lines(lines) if _lower_ink(gray, box, r, exclude) > ROW_INK]
            origin = "rule"
        f["rows"], f["rows_origin"], f["content"] = rows, origin, "文" if rows else "空欄"
        f["script"] = detector._script(gray, box, rows, exclude, use_ocr)
    return {"matched": matched, "fields": fields,
            "transforms": [[t.ax, t.bx, t.ay, t.by] for t in transforms], "warnings": warnings, **base}


def _snap_target(ref: Box, boxes: Sequence[Box], size: tuple[float, float]) -> Box | None:
    """写した箱にいちばん近く、大きさの合う箱。"""
    def error(b: Box) -> float:
        return max(abs(p - q) * s for p, q, s in zip(b, ref, (*size, *size)))

    fit = [b for b in boxes
           if abs((b[2] - b[0]) - (ref[2] - ref[0])) * size[0] <= 6 and abs((b[3] - b[1]) - (ref[3] - ref[1])) * size[1] <= 6]
    best = min(fit, key=error, default=None)
    return list(best) if best is not None and error(best) <= 15 else None


def _recenter(gray: np.ndarray, box: Box, size: tuple[float, float], margin_pt: float = 6.0) -> tuple[Box, float]:
    """小問番号の枠を、近くの印刷の墨へ寄せる。→ (枠, 動いた量 pt)"""
    H, W = gray.shape
    mx, my = margin_pt / size[0], margin_pt / size[1]
    x0, y0 = max(0, int((box[0] - mx) * W)), max(0, int((box[1] - my) * H))
    ink = (gray[y0:int((box[3] + my) * H), x0:int((box[2] + mx) * W)] < 128).astype(np.uint8)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(cv2.dilate(ink, np.ones((5, 13), np.uint8)))
    if n <= 1:
        return box, 0.0
    cx, cy = (box[0] + box[2]) / 2 * W - x0, (box[1] + box[3]) / 2 * H - y0
    want = (box[2] - box[0]) * W, (box[3] - box[1]) * H
    best, best_error = None, float("inf")
    for i in range(1, n):
        ys, xs = np.nonzero((labels == i) & (ink > 0))
        if len(ys) < 15:
            continue
        w, h = np.ptp(xs) + 1, np.ptp(ys) + 1
        if abs(w - want[0]) > 0.35 * want[0] + 6 or abs(h - want[1]) > 0.35 * want[1] + 6:
            continue
        dx, dy = (xs.min() + xs.max()) / 2 - cx, (ys.min() + ys.max()) / 2 - cy
        if max(abs(dx), abs(dy)) < best_error:
            best, best_error = (dx, dy), max(abs(dx), abs(dy))
    if best is None:
        return box, 0.0
    dx, dy = best[0] / W, best[1] / H
    return [box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy], max(abs(dx) * size[0], abs(dy) * size[1])


def _snap_answer(box: Box, p: PageLayout, size: tuple[float, float]) -> tuple[Box, float | None]:
    """解答欄の下端を、近い罫線へ寄せる。罫線がなければ (元の枠, None)。"""
    xc, best = (box[0] + box[2]) / 2 * p.width, None
    for s in p.horizontals:
        cover = (min(s.hi / p.width, box[2]) - max(s.lo / p.width, box[0])) / max(1e-6, box[2] - box[0])
        move = s.at(xc) / p.height + 0.004 - box[3]
        if cover >= 0.5 and abs(move) * size[1] <= 8 and (best is None or abs(move) < abs(best)):
            best = move
    if best is None:
        return box, None
    return [box[0], box[1] + best, box[2], box[3] + best], abs(best) * size[1]


def update_template(template: dict, edited: Sequence[dict], transforms: Sequence[Sequence[float]]) -> dict:
    """答案で直した枠を型の座標へ戻し、版を1つ上げた新しい型を返す（元の dict は変えない）。

    transforms は apply_template が返した物。型にない枠は足し、deleted の枠は型からも消す。
    """
    items = {f["id"]: f for f in template["fields"]}
    order = [f["id"] for f in template["fields"]]
    for f in edited:
        back = Affine(*transforms[f["page"] - 1]).inverse()
        if f.get("deleted"):
            items.pop(f["id"], None)
            continue
        if f["id"] not in items:
            order.append(f["id"])
        box = back.box(f["box"])
        items[f["id"]] = {
            "id": f["id"], "question_id": f["question_id"], "role": f["role"], "page": f["page"], "box": box,
            "snap_box": _nearest_box(box, template["page_boxes"][f["page"] - 1]) if f["role"] != "answer" else None,
            "rows": [{"top": back.line(r["top"]), "bottom": back.line(r["bottom"]), "text": None} for r in f["rows"]],
        }
    return {**template, "version": template["version"] + 1,
            "fields": [items[i] for i in dict.fromkeys(order) if i in items],
            "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}


# ======================================================================
# 人が動かした枠
# ======================================================================

def snap_box_to_lines(gray: np.ndarray, box: Sequence[float], size_pt: tuple[float, float],
                      handles: Sequence[str] | None = None, layout: PageLayout | None = None) -> tuple[Box, bool]:
    """動かした辺を、6pt 以内の印刷の線の内側へ寄せる。→ (枠, 吸いついたか)

    handles: 動かした辺（left・top・right・bottom）。None は本体の移動で、大きさを変えずに寄せる。
    """
    p = layout or analyze_page(gray, 1)
    W, H = p.width, p.height
    out = [float(v) for v in box]
    xc, yc = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2

    def nearest(i: int) -> float | None:
        upright = i % 2 == 0
        lines, along, across = (p.verticals, H, W) if upright else (p.horizontals, W, H)
        lo, hi = (box[1], box[3]) if upright else (box[0], box[2])
        size = size_pt[0] if upright else size_pt[1]
        inset = INSET_PT / size * (1 if i < 2 else -1)
        best = None
        for s in lines:
            if min(s.hi / along, hi) - max(s.lo / along, lo) < 0.5 * (hi - lo):
                continue
            move = s.at((yc if upright else xc) * along) / across + inset - box[i]
            if abs(move) * size <= SNAP_PT and (best is None or abs(move) < abs(best)):
                best = move
        return best

    names = ("left", "top", "right", "bottom")
    if handles is not None:
        moves = {i: nearest(i) for i in range(4) if names[i] in handles}
        for i, m in moves.items():
            if m is not None:
                out[i] += m
        return out, any(m is not None for m in moves.values())
    snapped = False
    for a, b in ((0, 2), (1, 3)):
        moves = [m for m in (nearest(a), nearest(b)) if m is not None]
        if moves:
            m = min(moves, key=abs)
            out[a] += m
            out[b] += m
            snapped = True
    return out, snapped
