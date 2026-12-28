"""解答解説の PDF から、設問ごとの場所（ページと高さ）を拾う。初めて開く設問で、見たい所を先に出すため。

左端にある大問の番号を見出しとし、その下の「(1) 配点：…」「問1 配点：…」（採点基準）と「【解答】」（解答の節）を探す。
文字の入っていない PDF や、作りの違う PDF では何も返さない（画面は今いる所のまま動かさない）。
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

import pymupdf

from .models import KeyPlace

MAIN_LEFT = 0.09        # 大問の番号の左端（紙の幅に対する割合）。小問・本文はこれより右
SAME_ROW = 4.0          # pt。番号と、その横の見出しを同じ行とみなす差
SEEN_TOGETHER = 0.35    # 大問の頭を上に出した時に、いっしょに見える高さ（紙の高さに対する割合）
_MAIN = re.compile(r"(\d{1,2})(?=\s|$)")
_SUB = re.compile(r"(?:問\s*(\d{1,2})|\((\d{1,2})\))\s*配点:")
_LISTED = re.compile(r"(?:問\s*(\d{1,2})|\((\d{1,2})\))(?!\d)")
_MODEL = re.compile(r"(解答|正解|模範解答|訳)例|正解[::]|^区分\s*\d+\)|」\s*:\s*\d+\s*点")       # 正解の文を区分に分けて載せた物も
_ID = re.compile(r"(?:問(\d{1,2})|\((\d{1,2})\)|(\d{1,2}))")


def _lines(pdf: str | Path) -> list[tuple[int, float, float, str]]:
    """(ページ, 高さの割合, 左端の割合, 文)。上から順、同じ行は左から。"""
    out = []
    with pymupdf.open(pdf) as doc:
        for n, page in enumerate(doc, 1):
            rows = []
            for block in page.get_text("dict")["blocks"]:
                for line in block.get("lines", []):
                    text = unicodedata.normalize("NFKC", "".join(s["text"] for s in line["spans"])).strip()
                    if text:
                        rows.append((line["bbox"][1], line["bbox"][0], text))
            rows.sort()
            top = None
            groups: list[list] = []
            for y, x, text in rows:
                if top is None or y - top > SAME_ROW:
                    groups.append([])
                    top = y
                groups[-1].append((x, y, text))
            for row in groups:
                out += [(n, y / page.rect.height, x / page.rect.width, text) for x, y, text in sorted(row)]
    return out


def _parse(question_id: str) -> tuple[str | None, str | None]:
    """"2-(3)"・"5-問1"・"4"・"問2" → (大問, 小問)。"""
    head, _, tail = question_id.partition("-")
    first, second = _ID.match(head), _ID.match(tail)
    if first and first.group(3):
        return first.group(3), next((g for g in second.groups() if g), None) if second else None
    return None, next((g for g in first.groups() if g), None) if first else None


def key_places(pdf: str | Path, question_ids: list[str]) -> dict[str, KeyPlace]:
    rubric: dict[tuple[str | None, str], tuple[int, float]] = {}
    answers: dict[tuple[str | None, str | None], tuple[int, float]] = {}
    basis: dict[tuple[str | None, str | None], tuple[int, float]] = {}
    main = heading = entry = None
    judging = False         # 「【採点基準】」の節に入った
    listing = False         # 「【解答】」から「【解説】」まで
    for page, y, x, text in _lines(pdf):
        if x < MAIN_LEFT and (m := _MAIN.match(text)):
            main, heading, entry, listing = m.group(1), (page, y), None, False
        if judging and heading and text.startswith("配点:"):
            basis.setdefault((main, None), heading)
        if m := _SUB.match(text):
            entry = ((main, m.group(1) or m.group(2)), (page, y))
            if judging:
                basis.setdefault(*entry)
        elif entry and _MODEL.search(text):         # 正解の文まで載っている採点基準だけを使う
            rubric.setdefault(*entry)
        if text.startswith("【"):
            judging = judging or "採点基準】" in text
            listing = text.startswith("【解答")
            if listing:
                answers.setdefault((main, None), heading or (page, y))
        elif listing and (m := _LISTED.match(text)):
            top = answers[(main, None)]
            near = top[0] == page and y - top[1] < SEEN_TOGETHER      # 大問の頭から見えるなら、動かさない
            answers.setdefault((main, m.group(1) or m.group(2)), top if near else (page, y))
    plain = not any(m for m, _ in (*rubric, *answers, *basis))      # 大問の番号がない（問1・問2…だけの）解答解説
    out = {}
    for q in question_ids:
        main, sub = _parse(q)
        if plain:
            main, sub = None, sub or main
        at = (rubric.get((main, sub)) if sub else None) or answers.get((main, sub)) or answers.get((main, None))
        if at:
            why = basis.get((main, sub)) or basis.get((main, None))
            out[q] = KeyPlace(page=at[0], y=round(at[1], 4), basis=KeyPlace(page=why[0], y=round(why[1], 4)) if why else None)
    return out
