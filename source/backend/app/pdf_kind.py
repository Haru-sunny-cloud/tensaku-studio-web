"""受け取った PDF が、生徒の答案か解答解説かを、中身から見分ける。ファイルの名前は見ない（配られる名前は、毎回ちがう）。

答案は、手書きの用紙を読み取った絵。解答解説は、字の入った PDF。どちらとも言えない物は、決めずにそう返す。
"""
from __future__ import annotations

import re
import unicodedata
from typing import Literal

import pymupdf

from .storage import PDF_LOCK

#: scan は、字の入っていない絵だけの物。ふつうは答案だが、解答解説を読み取った物かもしれない
PdfKind = Literal["answer", "scan", "answer_key", "unsure"]
WHOLE = 0.5                 # 紙のこの割合より大きい絵は、紙ごと読み取った物
FEW = 20                    # これより少ない字は、機械が足した通し番号など
WHO = re.compile(r"氏名|生徒ID|生徒番号|受験番号|学籍番号")
TITLES = re.compile(r"解答解説|解答と解説|解答・解説|模範解答|解答例|訳例|採点基準")
WORDS = re.compile(TITLES.pattern + r"|解説|全訳|配点|解答時間|各\d+点")


def _is_scan(page: pymupdf.Page) -> bool:
    paper = page.rect.get_area()
    return any((pymupdf.Rect(i["bbox"]) & page.rect).get_area() > paper * WHOLE for i in page.get_image_info())


def pdf_kind(data: bytes) -> PdfKind:
    with PDF_LOCK, pymupdf.open(stream=data, filetype="pdf") as doc:
        scan = _is_scan(doc[0])
        pages = ["".join(unicodedata.normalize("NFKC", page.get_text()).split()) for page in doc]
    words = "".join(pages)
    if len(words) < FEW:
        return "scan" if scan else "unsure"
    titled = bool(TITLES.search(words))
    if WHO.search(pages[0]):        # 名前を書く欄のある用紙。後ろに解答例まであれば、どちらとも言えない
        return "unsure" if titled and not scan else "answer"
    if scan:                        # 読み取った絵に、機械が字を付けた物
        return "answer_key" if titled else "scan"
    return "answer_key" if WORDS.search(words) else "unsure"
