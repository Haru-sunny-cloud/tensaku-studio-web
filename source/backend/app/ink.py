"""返却PDF から、答案のページに刷った赤入れだけを、位置つきで取り出す。

画面は、これを原本の画像に重ねる。返却PDF と同じ字体・同じ位置なので、開き直さなくても仕上がりがそのまま見える。
どの行がどの指摘・設問の物かも付ける。書き直した指摘の行だけを、次の組版が届くまで薄くできる。
"""
from __future__ import annotations

import json
from pathlib import Path

import pymupdf

OURS = {"Zen Maru Gothic": "zen", "Inter": "inter", "Noto Sans JP": "noto"}
RED = (0.86, 0.1, 0.1)
Color = tuple[float, ...]


def _hex(color: Color | None) -> str | None:
    if color is None:
        return None
    rgb = tuple(color) * 3 if len(color) == 1 else color
    return "#" + "".join(f"{round(c * 255):02x}" for c in rgb[:3])


def _is_ours(color: Color | None) -> bool:
    return color is not None and len(color) == 3 and (all(abs(a - b) < 0.005 for a, b in zip(color, RED)) or min(color) > 0.995)


def _path(drawing: dict) -> str:
    out, at = [], None
    n = lambda *points: " ".join(f"{p.x:.2f} {p.y:.2f}" for p in points)
    for item in drawing["items"]:
        kind, points = item[0], item[1:]
        if kind in ("l", "c"):
            if at != points[0]:
                out.append(f"M {n(points[0])}")
            out.append(("L " if kind == "l" else "C ") + n(*points[1:]))
            at = points[-1]
        elif kind == "re":
            r = points[0]
            out.append(f"M {r.x0:.2f} {r.y0:.2f} H {r.x1:.2f} V {r.y1:.2f} H {r.x0:.2f} Z")
            at = None
        elif kind == "qu":
            q = points[0]
            out.append(f"M {n(q.ul)} L {n(q.ur)} L {n(q.lr)} L {n(q.ll)} Z")
            at = None
    if drawing.get("closePath"):
        out.append("Z")
    return " ".join(out)


def _family(name: str) -> str | None:
    return next((short for known, short in OURS.items() if known.replace(" ", "") in name.replace(" ", "")), None)


INK_EDGES, HALO_EDGE = (0.035, 0.03), 0.22      # 道具が付ける字の縁の太さ（字の大きさに対する割合。本文・続きのページ・白い縁）


def _edge(span: dict) -> float:
    """字の縁の太さ。リンク版の PyMuPDF は、字の前に引いた線の太さを返すことがあるので、道具が使わない太さなら決まりの太さにする。"""
    size, read = span["size"], span["linewidth"]
    known = (HALO_EDGE,) if min(span["color"]) > 0.99 else INK_EDGES
    return round(read if any(abs(read - size * r) < 0.011 for r in known) else size * known[0], 2)


def page_ink(page: pymupdf.Page) -> dict:
    """1ページの赤入れ。描く順に並べる。"""
    texts = []
    for span in page.get_texttrace():
        family = _family(span["font"])
        if family is None or not span["chars"]:
            continue
        first, last = span["chars"][0], span["chars"][-1]
        x, y = first[2]
        texts.append({"x": round(x, 2), "y": round(y, 2), "w": round(last[3][2] - x, 2), "size": round(span["size"], 2), "font": family,
                      "text": "".join(chr(c[0]) for c in span["chars"]), "color": _hex(span["color"]),
                      "stroke": _edge(span) if span["type"] == 1 else None})
    paths = [{"d": _path(d), "stroke": _hex(d["color"]), "width": round(d["width"] or 0, 2), "fill": _hex(d["fill"]),
              "box": [round(v, 2) for v in d["rect"]]}
             for d in page.get_drawings() if _is_ours(d["color"] or d["fill"]) and (d["color"] is None or _is_ours(d["color"]))]
    return {"width": page.rect.width, "height": page.rect.height, "texts": texts, "paths": paths}


def _tag_lines(pages: list[dict], placement: dict, issue_of: dict[str, str]) -> None:
    lines = {}
    for line in placement.get("説明の行", []):
        lines.setdefault((line["ページ"], round(line["y"])), []).append(line)
    for n, page in enumerate(pages, 1):
        for t in page["texts"]:
            near = [l for dy in (-1, 0, 1) for l in lines.get((n, round(t["y"]) + dy), [])
                    if abs(l["y"] - t["y"]) < 0.6 and l["x"] - 1 <= t["x"]]
            if near and abs(t["size"] - 9) < 0.01:
                line = max(near, key=lambda l: l["x"])
                t |= {"question": line["設問ID"], "issue": issue_of.get(line["指摘ID"])}


def _tag_blocks(pages: list[dict], placement: dict) -> None:
    """つかんで動かせる説明のかたまり。行・四角・見出しの印に、同じ名前を付ける。"""
    for block in placement.get("説明の塊", []):
        if block["ページ"] > len(pages):
            continue
        page, name, (x0, y0, x1, y1) = pages[block["ページ"] - 1], f"{block['種類']}:{block['設問ID']}", block["箱"]
        for t in page["texts"]:
            if t.get("question") == block["設問ID"] and y0 <= t["y"] <= y1 and x0 - 1 <= t["x"] <= x1 + 1:
                t["block"] = name
        for p in page["paths"]:
            a0, b0, a1, b1 = p["box"]
            if a0 >= x0 - 1 and a1 <= x1 + 1 and b0 >= y0 - 1 and b1 <= y1 + 1 and not p.keys() & {"marks", "verdict"}:
                p["block"] = name


def _tag_marks(pages: list[dict], placement: dict, positions: dict, issue_of: dict[str, str]) -> None:
    """記号と点数の字、下線。1つの語に指摘が2つ以上あれば、全部の番号を付ける。"""
    boxes: dict[tuple, list[str]] = {}
    for mark in placement["指摘"]:
        issue = issue_of.get(mark["指摘ID"])
        if issue is not None and mark.get("箱"):
            boxes.setdefault((mark["ページ"], *(round(v, 1) for v in mark["箱"])), []).append(issue)
    for (n, x0, y0, x1, y1), issues in boxes.items():
        for t in pages[n - 1]["texts"] if n <= len(pages) else []:
            if x0 - 1 <= t["x"] <= x1 + 1 and y0 - 2 <= t["y"] <= y1 + 3 and "question" not in t and t["size"] >= 9.5:
                t["marks"] = issues
    for entry in positions["指摘"]:
        n, issue = entry["ページ"], issue_of.get(entry["指摘ID"])
        if issue is None or n > len(pages):
            continue
        page = pages[n - 1]
        w, h = page["width"], page["height"]
        for span in entry["区間"]:
            x0, x1 = span["x0"] * w, span["x1"] * w
            low = lambda x: (span["下の罫線"][0] + span["下の罫線"][1] * x / w + span["下線の差"]) * h
            for p in page["paths"]:
                bx0, by0, bx1, by1 = p["box"]
                if abs(p["width"] - 1.2) < 0.05 and bx0 >= x0 - 9 and bx1 <= x1 + 9 and by1 > low(x0) - 9 and by0 < low(x0) + 9:
                    p.setdefault("marks", [])
                    if issue not in p["marks"]:
                        p["marks"].append(issue)


def _frame(page: dict, text: dict) -> list[dict]:
    """ほめ言葉を囲む、はんこの枠。"""
    x0, x1, y = text["x"], text["x"] + text["w"], text["y"]
    return [p for p in page["paths"] if not p.keys() & {"marks", "verdict"} and p["box"][0] <= x0 and x1 <= p["box"][2]
            and p["box"][1] <= y <= p["box"][3] and p["box"][3] - p["box"][1] < 3 * text["size"]]


def _tag_scores(pages: list[dict], placement: dict) -> None:
    by_page: dict[int, list[dict]] = {}
    for score in placement["小計"]:
        by_page.setdefault(score["ページ"], []).append(score)
    for n, scores in by_page.items():
        left = [t for t in pages[n - 1]["texts"] if t["size"] == 14.0] if n <= len(pages) else []
        rows: dict[tuple, list[dict]] = {}
        for t in left:
            rows.setdefault((t["x"], t["y"]), []).append(t)
        order = list(rows.values())
        for score, group in zip(scores, order):
            for t in group:
                if t["text"] == score["字"]:
                    t["subtotal"] = score["設問ID"]
    for mark in placement.get("判定印", []):
        if mark["ページ"] > len(pages):
            continue
        x0, y0, x1, y1 = mark["箱"]
        for p in pages[mark["ページ"] - 1]["paths"]:
            a0, b0, a1, b1 = p["box"]
            if a0 >= x0 - 1.5 and b0 >= y0 - 1.5 and a1 <= x1 + 1.5 and b1 <= y1 + 1.5:
                p["verdict"] = mark["設問ID"]
    where = {x["設問ID"]: x["ページ"] for x in placement["小計"]}
    for question, word in placement.get("ほめ言葉", {}).items():
        n = where.get(question, 0)
        if 0 < n <= len(pages):
            for t in pages[n - 1]["texts"]:
                if t["size"] == 9.5 and t["text"] == word and "verdict" not in t:
                    t["verdict"] = question
                    for p in _frame(pages[n - 1], t):
                        p |= {"verdict": question, "word": True}
                    break
    for page in pages:
        for t in page["texts"]:
            if t["size"] == 9.5 and "verdict" not in t and t["text"] == placement.get("ほめ言葉", {}).get("合計"):
                t["praise"] = True
                for p in _frame(page, t):
                    p["praise"] = True
            elif t["size"] == 16.0 and t["text"] == placement.get("総得点"):
                t["total"] = True
            elif t["size"] == 9.0 and "question" not in t:      # 9pt の残りは講評だけ
                t["overall"] = True


def read_ink(folder: Path, issue_of: dict[str, str]) -> dict:
    """組んだフォルダから、答案のページの赤入れ。続きのページは入れない（画像で出す）。"""
    read = lambda name: json.loads((folder / name).read_text(encoding="utf-8"))
    placement, positions, reading = read("配置.json"), read("位置.json"), read("読み取り.json")
    count = reading["原本"]["ページ数"]
    with pymupdf.open(folder / "返却.pdf") as doc:
        pages = [page_ink(doc[n]) for n in range(min(count, len(doc)))]
    _tag_lines(pages, placement, issue_of)
    _tag_marks(pages, placement, positions, issue_of)
    _tag_scores(pages, placement)
    _tag_blocks(pages, placement)
    for page in pages:
        page["paths"] = [{k: v for k, v in p.items() if k != "box"} for p in page["paths"]]
    return {"pages": pages}
