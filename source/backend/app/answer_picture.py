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


class Pictures:
    """1つの答案の切り抜き。`pages` は道具の「続きのページを組む」。"""

    def __init__(self, pages, folder: Path, unread: str):
        self.pages, self.unread = pages, unread
        read = lambda name: json.loads((folder / name).read_text(encoding="utf-8"))
        self.places = read("位置.json")["指摘"]
        self.rows = {k: v["行"] for k, v in read("行の位置.json")["欄"].items()}
        reading = read("読み取り.json")
        self.boxes = [(x.get("欄ID"), x["ページ"], x["枠"]) for x in [*reading["欄"], *reading["用紙の欄"]]]
        self.source = folder.parent.parent / "受領" / f"{folder.name}.pdf"
        self.clips: dict[str, tuple[pymupdf.Rect, bytes]] = {}

    # ---- 切り抜く範囲

    def clip(self, field: dict) -> tuple[pymupdf.Rect, bytes]:
        """字のある行だけの範囲（ページの pt）と、その絵。"""
        if field["欄ID"] not in self.clips:
            with pymupdf.open(self.source) as doc:
                page = doc[field["ページ"] - 1]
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
                w, high = area.width * scale, area.height * scale + LABEL
                if cursor and cursor + w > room:
                    total, line, cursor = total + line, 0.0, 0.0
                命令.append((PICTURE, left + cursor, y + total, scale, e["欄ID"], tuple(sorted(shown))))
                cursor, line = cursor + w + GAP, max(line, high)
            high = total + line
            # 札を横に置くと絵が小さくなるので、いつも札の下に置かせる
            return (high + pages.紙.height if x > pages.本文の左 else high), copied
        return 答案を組む

    # ---- 描く

    def draw(self, page, x: float, y: float, scale: float, field_id: str, shown: tuple[str, ...], marks: dict[str, str], width) -> None:
        parts = self.pages.部品
        area, image = self.clips[field_id]
        page.insert_image(pymupdf.Rect(x, y, x + area.width * scale, y + area.height * scale), stream=image)
        w, h = self.pages.紙.width, self.pages.紙.height
        with pymupdf.open(self.source) as doc:
            place = next((p for p in self.places if p["欄ID"] == field_id), None)
            if place:
                w, h = doc[place["ページ"] - 1].rect.width, doc[place["ページ"] - 1].rect.height
        to = lambda px, py: pymupdf.Point(x + (px * w - area.x0) * scale, y + (py * h - area.y0) * scale)
        labels: list[list] = []         # [左, 高さ, 字]
        for p in self.places:
            mark = marks.get(p["指摘ID"])
            if p["欄ID"] != field_id or mark not in shown:
                continue
            lines = []
            for s in p["区間"]:
                a, b = s["下の罫線"][0] + s.get("下線の差", 0.0), s["下の罫線"][1]
                lines.append((page, to(s["x0"], a + b * s["x0"]), to(s["x1"], a + b * s["x1"])))
            if lines:
                parts.文字の下線(lines)
                end = lines[-1][2]
            else:                       # 欄全体
                end = pymupdf.Point(x + area.width * scale, y + area.height * scale - 1)
            same = next((v for v in labels if abs(v[1] - end.y) < 1 and abs(v[3] - end.x) < 1), None)
            if same:
                same[2] += mark
            else:
                labels.append([0.0, end.y, mark, end.x])
        limit = x + area.width * scale
        placed: list[pymupdf.Rect] = []
        for label in sorted(labels, key=lambda v: (v[1], v[3])):
            size = width(label[2], LABEL)
            left = max(x, min(label[3], limit) - size)
            box = pymupdf.Rect(left, label[1] + 1, left + size, label[1] + LABEL + 1)
            while hit := next((r for r in placed if r.intersects(box)), None):     # 記号どうしを重ねない
                box = pymupdf.Rect(hit.x1 + 1, box.y0, hit.x1 + 1 + size, box.y1)
            placed.append(box)
            parts.刷る(page, (box.x0, box.y1 - 1), label[2], LABEL, color=parts.RED, fill=parts.RED, render_mode=2, border_width=0.03)


def attach(pages, folder: Path, unread: str, marks: dict[str, str]) -> None:
    """道具に差し込む。"""
    pictures = Pictures(pages, folder, unread)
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
                    pictures.draw(doc[-1], x + put.get("dx", 0), put["y"] + y, scale, field_id, shown, marks, g.幅)
        return record
    pages.描く = 描く
