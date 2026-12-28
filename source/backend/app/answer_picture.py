"""続きのページの「あなたの答案」。文字が打ち込まれていない欄は、紙の答案を切り抜いて、下線と記号を付けて載せる。

道具は、打ち込んだ文字を並べる作りなので、文字がないと伏せ字が刷られる。手書きをもう一度打ち込ませないための差し替え。
打ち込んである欄は、道具のまま文字で刷る。engine/ のファイルは変えない。
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pymupdf

from .overhang import row_extents

PICTURE = "答案の絵"            # 道具の「命令」に足す名前
DPI = 170
QUALITY = 70
LARGEST = 0.92                  # 原寸に対する大きさの上限
MARGIN = 3.0                    # 切り抜きの外側に残す幅（pt）
LABEL = 8.0                     # 記号の字の大きさ
GAP = 5.0
LEAD = 7.0                      # 引き出し線で結ぶ時に、記号を下線から離す幅（pt）
LEAD_WIDTH = 0.6                # 引き出し線の太さ（答案のページと同じ）
TOUCH = 1.5                     # 隣の指摘の下線と触れる端を、縮める幅（pt。答案のページと同じ）


class Label:
    """記号1つ（同じ所の指摘は1つにまとめる）。`box` は絵の左上からの場所、`end` は下線の終わり、`own` は最後の行の下線。"""

    def __init__(self, text: str, row: tuple | None, own: tuple[float, float] | None, end: pymupdf.Point):
        self.text, self.row, self.own, self.end = text, row, own, end
        self.box, self.lead = pymupdf.Rect(), False


def in_order(wanted: list[float], sizes: list[float], room: float, gap: float = 1.0) -> list[float]:
    """左から並ぶ物の左端。順を変えず、重ねず、置きたい所（`wanted`）からのずれが一番小さくなるように置く。入り切らない時だけ右へ出る。"""
    before = [sum(sizes[:n]) + gap * n for n in range(len(sizes))]
    groups: list[list[float]] = []      # [平均, 数]
    for target in (w - b for w, b in zip(wanted, before)):
        groups.append([target, 1])
        while len(groups) > 1 and groups[-2][0] > groups[-1][0]:
            (a, m), (b, n) = groups[-2:]
            groups[-2:] = [[(a * m + b * n) / (m + n), m + n]]
    most = room - before[-1] - sizes[-1] if sizes else 0.0
    return [max(0.0, min(value, most)) + b for value, b in zip([v for v, n in groups for _ in range(n)], before)]


def misread(label: Label, others: list[Label]) -> bool:
    """記号が、自分の下線よりほかの指摘の下線に付いて見えるか。"""
    def reach(line: tuple[float, float], y: float) -> tuple[float, float]:
        shared = min(label.box.x1, line[1]) - max(label.box.x0, line[0])
        return max(0.0, -shared) + max(0.0, label.box.y0 - y, y - label.box.y1), -max(0.0, shared)
    near = [reach(o.own, o.end.y) for o in others if o is not label and o.own]
    if label.own is None:               # 欄全体の指摘。どの下線にも付いて見えない所に置く
        return any(gap < LABEL / 2 for gap, _ in near)
    gap, shared = reach(label.own, label.end.y)
    return any(g < gap + 1 and s <= shared for g, s in near)


class Pictures:
    """1つの答案の切り抜き。`pages` は道具の「続きのページを組む」。"""

    def __init__(self, pages, folder: Path, unread: str, marks: dict[str, str]):
        self.pages, self.unread, self.marks = pages, unread, marks
        read = lambda name: json.loads((folder / name).read_text(encoding="utf-8"))
        self.places = read("位置.json")["指摘"]
        self.rows = {k: v["行"] for k, v in read("行の位置.json")["欄"].items()}
        reading = read("読み取り.json")
        self.boxes = [(x.get("欄ID"), x["ページ"], x["枠"]) for x in [*reading["欄"], *reading["用紙の欄"]]]
        self.source = folder.parent.parent / "受領" / f"{folder.name}.pdf"
        self.clips: dict[str, tuple[pymupdf.Rect, bytes]] = {}
        self.sizes: dict[str, tuple[float, float]] = {}

    # ---- 切り抜く範囲

    def clip(self, field: dict) -> tuple[pymupdf.Rect, bytes]:
        """字のある行だけの範囲（ページの pt）と、その絵。"""
        if field["欄ID"] not in self.clips:
            with pymupdf.open(self.source) as doc:
                page = doc[field["ページ"] - 1]
                self.sizes[field["欄ID"]] = page.rect.width, page.rect.height
                extents = self._extents(page, field)
                area = self._written(page, field, extents)
                shown = page.get_pixmap(clip=area, dpi=DPI, colorspace=pymupdf.csGRAY, annots=False)
                shown = self._clear_outside(shown, page, field, area, extents)
                self.clips[field["欄ID"]] = area, shown.tobytes("jpg", jpg_quality=QUALITY)
        return self.clips[field["欄ID"]]

    def _others(self, field: dict) -> list[list[float]]:
        return [box for name, page, box in self.boxes if page == field["ページ"] and name != field["欄ID"]]

    def _extents(self, page, field: dict) -> list[tuple[float, float]]:
        """行ごとの左右。枠の外まで書いた字があれば、そこまで。"""
        pix = page.get_pixmap(dpi=144, colorspace=pymupdf.csGRAY, annots=False)
        gray = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.stride)[:, :pix.width]
        return row_extents(gray, field["枠"], [(r["上"], r["下"]) for r in self.rows.get(field["欄ID"], [])], self._others(field))

    def _clear_outside(self, shown, page, field: dict, area: pymupdf.Rect, extents: list[tuple[float, float]]):
        """枠の外は、はみ出した字のある行の、その字の所だけを残して白くする。隣の設問番号や得点欄の線を載せない。"""
        w, h, zoom = page.rect.width, page.rect.height, DPI / 72
        x0, _, x1, _ = field["枠"]
        if area.x0 >= x0 * w and area.x1 <= x1 * w:
            return shown
        ys, xs = np.mgrid[0:shown.height, 0:shown.width]
        x, y = (xs + shown.x) / zoom / w, (ys + shown.y) / zoom / h
        keep = (x >= x0) & (x <= x1)
        for row, (left, right) in zip(self.rows.get(field["欄ID"], []), extents):
            on = lambda line: line[0] + line[1] * x
            keep |= (x >= left) & (x <= right) & (y >= on(row["上"])) & (y <= on(row["下"]))
        for a, b, c, d in self._others(field):
            keep &= ~((x >= a - 0.0015) & (x <= c + 0.0015) & (y >= b - 0.0015) & (y <= d + 0.0015)) | ((x >= x0) & (x <= x1))
        gray = np.frombuffer(shown.samples, dtype=np.uint8).reshape(shown.height, shown.stride)[:, :shown.width].copy()
        gray[~keep] = 255
        return pymupdf.Pixmap(pymupdf.csGRAY, shown.width, shown.height, gray.tobytes(), False)

    def _written(self, page, field: dict, extents: list[tuple[float, float]]) -> pymupdf.Rect:
        w, h = page.rect.width, page.rect.height
        x0, y0, x1, y1 = field["枠"]
        box = pymupdf.Rect(x0 * w, y0 * h, x1 * w, y1 * h) & page.rect
        at = lambda line, x: line[0] + line[1] * x
        middle = (x0 + x1) / 2
        used, left, right = [], [], []
        edges = [box.x0, box.x1]
        for row, (first, last) in zip(self.rows.get(field["欄ID"], []), extents):
            top, bottom = at(row["上"], middle) * h, at(row["下"], middle) * h
            # 罫線を数えないよう、行の内側だけを見る
            band = pymupdf.Rect(box.x0, top + 0.12 * (bottom - top), box.x1, bottom - 0.12 * (bottom - top)) & page.rect
            if band.is_empty:
                continue
            pix = page.get_pixmap(clip=band, dpi=72, colorspace=pymupdf.csGRAY, annots=False)
            dark = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.stride)[:, :pix.width] < 150
            columns = np.flatnonzero(dark.sum(0))
            if dark.sum() >= 12:
                used.append((top, bottom))
                left.append(band.x0 + columns[0] * band.width / pix.width)
                right.append(band.x0 + columns[-1] * band.width / pix.width)
                edges += [first * w, last * w]
        for place in self.places:                       # 下線の届く所までは必ず入れる
            for s in place["区間"] if place["欄ID"] == field["欄ID"] else []:
                left.append(s["x0"] * w)
                right.append(s["x1"] * w)
                y = at(s["下の罫線"], s["x0"]) * h
                used.append((y - 6, y))
        if not used:
            return box
        if min(edges) < box.x0:
            left.append(min(edges))
        if max(edges) > box.x1:
            right.append(max(edges))
        return pymupdf.Rect(max(min(edges), min(left) - MARGIN), min(t for t, _ in used) - 1,
                            min(max(edges), max(right) + MARGIN) + 1, max(b for _, b in used) + MARGIN + 1) & page.rect

    # ---- 並べる

    def compose(self, original):
        """道具の `答案を組む` の代わり。"""
        pages = self.pages

        def 答案を組む(g, 命令, x, y, 幅, q, 印を置き換える=True):
            unread = [e for e in q["欄"] if e["種類"] != "空欄" and any(self.unread in row for row in e["行"])]
            if not 印を置き換える or not unread:
                return original(g, 命令, x, y, 幅, q, 印を置き換える)
            left, room = x + pages.字下げ, 幅 - pages.字下げ
            shown = {mark for _, mark in q["印"]}
            total, line, cursor, copied = 0.0, 0.0, 0.0, []
            for e in q["欄"]:
                if e not in unread:
                    total, line, cursor = total + line, 0.0, 0.0
                    more, text = original(g, 命令, x, y + total, 幅, dict(q, 欄=[e], 印=[m for m in q["印"] if m[0]["欄ID"] == e["欄ID"]]))
                    total, copied = total + more, copied + text
                    continue
                area, _ = self.clip(e)
                scale = min(LARGEST, room / area.width)
                _, labels = self.arrange(e["欄ID"], scale, shown, g.幅)
                w = max([area.width * scale, *(v.box.x1 for v in labels)])
                high = max([area.height * scale + LABEL, *(v.box.y1 for v in labels)])
                if cursor and cursor + w > room:
                    total, line, cursor = total + line, 0.0, 0.0
                命令.append((PICTURE, left + cursor, y + total, scale, e["欄ID"], tuple(sorted(shown))))
                cursor, line = cursor + w + GAP, max(line, high)
            high = total + line
            # 札を横に置くと絵が小さくなるので、いつも札の下に置かせる
            return (high + pages.紙.height if x > pages.本文の左 else high), copied
        return 答案を組む

    # ---- 下線と記号の場所

    def _lines(self, field_id: str, shown) -> list[tuple[str, list[dict]]]:
        """記号と、その下線（紙の割合）。同じ行で隣り合う指摘の下線は、答案のページと同じように端を縮めて、1本に見せない。"""
        found = [(self.marks[p["指摘ID"]], [dict(s) for s in p["区間"]]) for p in self.places
                 if p["欄ID"] == field_id and self.marks.get(p["指摘ID"]) in shown]
        near, touch = 2 * TOUCH / self.sizes[field_id][0], TOUCH / self.sizes[field_id][0]
        spans = [(n, s, s["x0"], s["x1"]) for n, (_, lines) in enumerate(found) for s in lines]
        for n, a, a0, a1 in spans:
            for m, b, b0, b1 in spans:
                if n != m and a["下の罫線"] == b["下の罫線"] and a0 < b0 and a1 < b1 and b0 - a1 < near:
                    middle = (a1 + b0) / 2
                    a["x1"], b["x0"] = min(a["x1"], max(middle - touch, a0)), max(b["x0"], min(middle + touch, b1))
        return found

    def arrange(self, field_id: str, scale: float, shown, width) -> tuple[list[list[tuple]], list[Label]]:
        """下線と記号の場所（絵の左上から）。記号は自分の下線の終わりの下に、下線と同じ順で並べる。

        語が短くて、ほかの下線の記号に見える時は、下線の真ん中にそろえる。それでも離せない行は、記号を少し下げて、下線と細い線で結ぶ。
        """
        area, (w, h) = self.clips[field_id][0], self.sizes[field_id]
        to = lambda px, py: pymupdf.Point((px * w - area.x0) * scale, (py * h - area.y0) * scale)
        room, drawn, labels = area.width * scale, [], []
        for mark, spans in self._lines(field_id, shown):
            lines = []
            for s in spans:
                a, b = s["下の罫線"][0] + s.get("下線の差", 0.0), s["下の罫線"][1]
                lines.append((to(s["x0"], a + b * s["x0"]), to(s["x1"], a + b * s["x1"])))
            if lines:
                drawn.append(lines)
                label = Label(mark, tuple(spans[-1]["下の罫線"]), (lines[-1][0].x, lines[-1][1].x), lines[-1][1])
            else:                       # 欄全体
                label = Label(mark, None, None, pymupdf.Point(room, area.height * scale - 1))
            same = next((v for v in labels if v.row == label.row and abs(v.end.x - label.end.x) < 1 and abs(v.end.y - label.end.y) < 1), None)
            if same:
                same.text += mark
            else:
                labels.append(label)
        for row in self._rows(labels):
            for middle, lead in ((False, 0.0), (True, 0.0), (True, LEAD)):
                self._place(row, room, width, middle, lead)
                if not any(misread(v, labels) for v in row):
                    break
        return drawn, labels

    @staticmethod
    def _rows(labels: list[Label]) -> list[list[Label]]:
        """横に並ぶ記号のまとまり。罫線の傾きで高さが少し違っても、同じ行は左から。"""
        rows: list[list[Label]] = []
        for label in sorted(labels, key=lambda v: v.end.y):
            if rows and (label.row == rows[-1][0].row or label.end.y - rows[-1][-1].end.y < LABEL + 1):
                rows[-1].append(label)
            else:
                rows.append([label])
        return [sorted(row, key=lambda v: (v.end.x, v.own is None)) for row in rows]

    @staticmethod
    def _place(row: list[Label], room: float, width, middle: bool, lead: float) -> None:
        sizes = [width(v.text, LABEL) for v in row]
        wanted = [sum(v.own) / 2 - s / 2 if middle and v.own else min(v.end.x, room) - s for v, s in zip(row, sizes)]
        for label, left, size in zip(row, in_order(wanted, sizes, room), sizes):
            top = label.end.y + 1 + lead
            label.box, label.lead = pymupdf.Rect(left, top, left + size, top + LABEL), bool(lead and label.own)

    # ---- 描く

    def draw(self, page, x: float, y: float, scale: float, field_id: str, shown: tuple[str, ...], width) -> None:
        parts = self.pages.部品
        area, image = self.clips[field_id]
        page.insert_image(pymupdf.Rect(x, y, x + area.width * scale, y + area.height * scale), stream=image)
        at = pymupdf.Point(x, y)
        lines, labels = self.arrange(field_id, scale, shown, width)
        for line in lines:
            parts.文字の下線([(page, a + at, b + at) for a, b in line])
        for label in labels:
            if label.lead:
                middle = pymupdf.Point((label.own[0] + label.own[1]) / 2, label.end.y)
                page.draw_line(middle + at, pymupdf.Point((label.box.x0 + label.box.x1) / 2, label.box.y0) + at, color=parts.RED, width=LEAD_WIDTH)
            parts.刷る(page, (label.box.x0 + x, label.box.y1 - 1 + y), label.text, LABEL, color=parts.RED, fill=parts.RED, render_mode=2, border_width=0.03)


def attach(pages, folder: Path, unread: str, marks: dict[str, str]) -> None:
    """道具に差し込む。"""
    pictures = Pictures(pages, folder, unread, marks)
    shift, slide, draw = pages.ずらす, pages.横へ, pages.描く
    pages.答案を組む = pictures.compose(pages.答案を組む)
    pages.ずらす = lambda c, dy: (c[0], c[1], c[2] + dy, *c[3:]) if c[0] == PICTURE else shift(c, dy)
    pages.横へ = lambda c, dx: (c[0], c[1] + dx, *c[2:]) if c[0] == PICTURE else slide(c, dx)

    def 描く(doc, g, pg, *args, **options):
        record = draw(doc, g, pg, *args, **options)
        for put in pg["置いた"]:
            for c in put["命令"]:
                if c[0] == PICTURE:
                    _, x, y, scale, field_id, shown = c
                    pictures.draw(doc[-1], x + put.get("dx", 0), put["y"] + y, scale, field_id, shown, g.幅)
        return record
    pages.描く = 描く
