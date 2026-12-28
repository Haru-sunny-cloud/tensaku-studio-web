"""解答欄の枠の外まで書いた字が、行ごとにどこまで続くか。手書きの切り抜きの左右を決めるのに、画面と返却PDFの両方で使う。

枠の中の字から外へ、墨をたどる。字の間より広い隙間・縦の枠線・ほかの欄（設問番号・得点欄・隣の解答欄）の手前で止まる。
"""
from __future__ import annotations

from collections.abc import Sequence

import numpy as np

FAR = 1.5           # 枠の外を見る幅（行の高さの倍数）
SPACE = 0.2         # これより広い隙間の先は、続きの字とみない（行の高さの倍数）
DARK = 150
INNER = 0.12        # 罫線を数えないよう、行の内側だけを見る
APART = 0.0015      # ほかの欄との間に残す幅（紙の幅に対する割合）
EDGE = 2            # ほかの欄の上下に残す画素（枠線の太さ）
CLEAR = 0.4         # ほかの欄を避けた残りがこれより低ければ、そこで止まる（行の高さの倍数）


def row_extents(gray: np.ndarray, box: Sequence[float], rows: Sequence[tuple[Sequence[float], Sequence[float]]],
                others: Sequence[Sequence[float]]) -> list[tuple[float, float]]:
    """行ごとの、切り抜く左右（紙に対する割合）。枠からはみ出した字がなければ、枠のまま。

    rows は (上の線, 下の線) で、線は (切片, 傾き)。others は同じページのほかの欄の枠。
    """
    H, W = gray.shape
    x0, y0, x1, y1 = box
    beside = [[(o[0] - APART) * W, o[1] * H - EDGE, (o[2] + APART) * W, o[3] * H + EDGE] for o in others if min(o[3], y1) - max(o[1], y0) > 0]
    middle = (x0 + x1) / 2
    out = []
    for top, bottom in rows:
        h = (bottom[0] + bottom[1] * middle - top[0] - top[1] * middle) * H

        def end(edge: float, step: int) -> float:
            """edge の内側の字から step の向きへたどった、墨の終わり。"""
            start = round(edge * W)
            cols = np.arange(start - step * round(SPACE * h), start + step * round(FAR * h), step)
            space, at, last = 0, None, start
            for c in cols[(cols >= 0) & (cols < W)]:
                a = (top[0] + top[1] * c / W) * H + INNER * h
                b = (bottom[0] + bottom[1] * c / W) * H - INNER * h
                outside = (c - start) * step > 0
                for left, up, right, down in beside if outside else []:     # 得点欄の角の上を通る字は、角より上だけを見る
                    if left <= c <= right:
                        a, b = (a, min(b, up)) if up - a > b - down else (max(a, down), b)
                if b - a < CLEAR * h:
                    break
                last = c
                ink = int((gray[max(0, round(a)):max(0, round(b)), c] < DARK).sum())
                if outside and ink > 0.85 * (b - a):        # 縦の枠線
                    break
                if ink > 1:       # 1画素だけの点線は、字ではない
                    at, space = c, 0
                else:
                    space += 1
                    if outside and (at is None or space > SPACE * h):
                        break
            if at is None or (at - start) * step <= 0:
                return edge
            past = at + step * (1 + 0.04 * h)       # 止まった所（ほかの欄の手前）は越えない
            return max(past, last if last < at else at, 0) / W if step < 0 else min(past, last if last > at else at, W) / W
        out.append((end(x0, -1), end(x1, 1)) if h > 4 else (x0, x1))
    return out
