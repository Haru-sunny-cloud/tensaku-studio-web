"""PDF ページの描画と、量に上限のあるキャッシュ。PyMuPDF に触れるのはこのモジュールだけ。

- 表示用: PNG（既定 150dpi）
- 解析用: 200dpi の灰色配列（uint8・読み取り専用）
"""
from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Callable, Hashable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pymupdf

from ..settings import PDF_LOCK as _PDF_LOCK

RENDER_VERSION = "1"
DISPLAY_DPI = 150
ANALYSIS_DPI = 200
MIN_DPI, MAX_DPI = 36, 300
MAX_PIXELS = 40_000_000  # 1ページの上限。巨大な用紙でメモリを使い切らないため

GRAY_CACHE_BYTES = 64 * 1024 * 1024  # 200dpi の A4 で約16ページ
PNG_CACHE_BYTES = 24 * 1024 * 1024
RSS_SOFT_LIMIT = 700 * 1024 * 1024
RSS_HARD_LIMIT = 900 * 1024 * 1024

# PyMuPDF は複数スレッドからの同時利用が安全でない。受け取り・組版の側と同じ、プロセス全体で1つの錠（_PDF_LOCK）を使う。


class PageRenderError(Exception):
    """描画できない。文にファイル名や中身を入れない。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class PdfInfo:
    page_count: int
    page_sizes_pt: tuple[tuple[float, float], ...]


class ByteLRU:
    """合計バイト数に上限のある LRU。複数スレッドから使ってよい。"""

    def __init__(self, max_bytes: int, size_of: Callable[[Any], int]):
        self.max_bytes = max_bytes
        self._size_of = size_of
        self._items: OrderedDict[Hashable, tuple[Any, int]] = OrderedDict()
        self._bytes = 0
        self._lock = threading.Lock()

    def get(self, key: Hashable) -> Any | None:
        with self._lock:
            hit = self._items.get(key)
            if hit is None:
                return None
            self._items.move_to_end(key)
            return hit[0]

    def put(self, key: Hashable, value: Any) -> None:
        size = self._size_of(value)
        with self._lock:
            old = self._items.pop(key, None)
            if old is not None:
                self._bytes -= old[1]
            if size > self.max_bytes:
                return
            self._items[key] = (value, size)
            self._bytes += size
            self._shrink(self.max_bytes)

    def trim(self, ratio: float = 0.5) -> None:
        """古い物から捨てて、今の量の ratio 倍以下にする。"""
        with self._lock:
            self._shrink(int(self._bytes * ratio))

    def drop(self, match: Callable[[Hashable], bool]) -> None:
        with self._lock:
            for key in [k for k in self._items if match(k)]:
                self._bytes -= self._items.pop(key)[1]

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            self._bytes = 0

    def _shrink(self, limit: int) -> None:
        while self._items and self._bytes > limit:
            _, (_, size) = self._items.popitem(last=False)
            self._bytes -= size

    @property
    def total_bytes(self) -> int:
        return self._bytes

    def __len__(self) -> int:
        return len(self._items)


def rss_bytes() -> int | None:
    """常駐メモリ。psutil がなければ None。"""
    try:
        import psutil
    except ImportError:
        return None
    return int(psutil.Process().memory_info().rss)


class PageCache:
    """ページ画像の窓口。pdf はパス。doc_key（原本の SHA-256 など）を渡すとそれを鍵に使う。"""

    def __init__(self, gray_bytes: int = GRAY_CACHE_BYTES, png_bytes: int = PNG_CACHE_BYTES):
        self._gray = ByteLRU(gray_bytes, lambda a: int(a.nbytes))
        self._png = ByteLRU(png_bytes, len)
        self._info = ByteLRU(256, lambda _: 1)

    # ---- 公開 ----

    def document_key(self, pdf: str | Path, doc_key: str | None = None) -> str:
        """中身が変われば変わる鍵。"""
        if doc_key:
            return doc_key
        path = Path(pdf)
        try:
            st = path.stat()
        except OSError:
            raise PageRenderError("PDF_NOT_FOUND", "PDF が見つかりません") from None
        return f"{path.resolve()}|{st.st_mtime_ns}|{st.st_size}"

    def info(self, pdf: str | Path, doc_key: str | None = None) -> PdfInfo:
        key = self.document_key(pdf, doc_key)
        hit = self._info.get(key)
        if hit is not None:
            return hit
        with _PDF_LOCK, _open(pdf) as doc:
            info = PdfInfo(len(doc), tuple((p.rect.width, p.rect.height) for p in doc))
        self._info.put(key, info)
        return info

    def gray(self, pdf: str | Path, page: int, dpi: int = ANALYSIS_DPI, doc_key: str | None = None) -> np.ndarray:
        """解析用の灰色配列（高さ×幅、uint8、読み取り専用）。"""
        key = (self.document_key(pdf, doc_key), page, dpi, RENDER_VERSION)
        hit = self._gray.get(key)
        if hit is not None:
            return hit
        with _PDF_LOCK:
            hit = self._gray.get(key)  # 待つ間に別のスレッドが描いたかもしれない
            if hit is not None:
                return hit
            pix = _render(pdf, page, dpi, pymupdf.csGRAY)
            arr = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, : pix.width].copy()
        arr.flags.writeable = False
        self._gray.put(key, arr)
        return arr

    def png(self, pdf: str | Path, page: int, dpi: int = DISPLAY_DPI, doc_key: str | None = None) -> bytes:
        """表示用の PNG。色のない原本は灰色で書き出して小さくする。"""
        key = (self.document_key(pdf, doc_key), page, dpi, RENDER_VERSION)
        hit = self._png.get(key)
        if hit is not None:
            return hit
        with _PDF_LOCK:
            hit = self._png.get(key)
            if hit is not None:
                return hit
            pix = _render(pdf, page, dpi, pymupdf.csRGB)
            if _is_gray(pix):
                pix = pymupdf.Pixmap(pymupdf.csGRAY, pix)
            data = pix.tobytes("png")
        self._png.put(key, data)
        return data

    def forget(self, pdf: str | Path, doc_key: str | None = None) -> None:
        """案件や答案を消すときに、その PDF の画像をメモリから消す。"""
        prefix = doc_key or f"{Path(pdf).resolve()}|"

        def mine(key: Hashable) -> bool:
            name = key[0] if isinstance(key, tuple) else key
            return name == prefix if doc_key else str(name).startswith(prefix)

        for store in (self._gray, self._png, self._info):
            store.drop(mine)

    def clear(self) -> None:
        for store in (self._gray, self._png, self._info):
            store.clear()

    def trim_for_memory(self, soft_limit: int = RSS_SOFT_LIMIT) -> bool:
        """常駐量が上限を超えていれば半分捨てる。定期的に呼ぶ。捨てたら True。"""
        rss = rss_bytes()
        if rss is None or rss <= soft_limit:
            return False
        self._gray.trim(0.5)
        self._png.trim(0.5)
        return True

    @property
    def memory_bytes(self) -> int:
        return self._gray.total_bytes + self._png.total_bytes


def _open(pdf: str | Path) -> pymupdf.Document:
    try:
        doc = pymupdf.open(str(pdf), filetype="pdf")
    except Exception:
        # 元の例外の文にはパス（＝元のファイル名）が入るので、つながない
        raise PageRenderError("PDF_UNREADABLE", "PDF を開けません") from None
    if doc.needs_pass:
        doc.close()
        raise PageRenderError("PDF_ENCRYPTED", "PDF にパスワードがかかっています")
    return doc


def _render(pdf: str | Path, page: int, dpi: int, colorspace: Any) -> pymupdf.Pixmap:
    if not MIN_DPI <= dpi <= MAX_DPI:
        raise PageRenderError("INVALID_DPI", f"dpi は {MIN_DPI}〜{MAX_DPI} にしてください")
    with _open(pdf) as doc:
        if not 1 <= page <= len(doc):
            raise PageRenderError("PAGE_NOT_FOUND", "そのページはありません")
        p = doc[page - 1]
        if p.rect.width * p.rect.height * (dpi / 72) ** 2 > MAX_PIXELS:
            raise PageRenderError("PAGE_TOO_LARGE", "ページが大きすぎます")
        return p.get_pixmap(dpi=dpi, colorspace=colorspace, alpha=False)


def _is_gray(pix: pymupdf.Pixmap) -> bool:
    a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, : pix.width * 3]
    r, g, b = a[:, 0::3], a[:, 1::3], a[:, 2::3]
    return bool(np.array_equal(r, g) and np.array_equal(g, b))


_default: PageCache | None = None
_default_lock = threading.Lock()


def get_page_cache() -> PageCache:
    """プロセスに1つの PageCache。"""
    global _default
    with _default_lock:
        if _default is None:
            _default = PageCache()
        return _default
