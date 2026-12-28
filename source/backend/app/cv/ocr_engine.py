"""RapidOCR 3.10.1（PP-OCRv6 small）の「認識だけ」を使う窓口。

- モデルはプロセスに1つ。最初に使うときに読み込み、専用の1スレッドだけが触る
  （RapidOCR は呼び出しの引数を自分の設定に書き込むので、複数スレッドから呼ぶと混ざる）。
- 付属モデルのパスを明示し、自動ダウンロードを起こさない。
- 無効・読み込み失敗・時間切れのときは None を返す。呼び手は筆跡だけで続ける。
- 読んだ文は答案の中身なので、ログにも例外にも出さない。
"""
from __future__ import annotations

import hashlib
import importlib.util
import itertools
import queue
import threading
from collections import OrderedDict
from concurrent.futures import Future
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import cv2
import numpy as np

PREPROCESS_VERSION = "1"
MODEL_NAME = "PP-OCRv6_rec_small"
CANDIDATE_SCORE = 0.75  # これ以上の行だけを文の候補として見せる
RESULT_CACHE = 1200
IDLE_RELEASE_SEC = 600.0

PRIORITY_DRAG, PRIORITY_VISIBLE, PRIORITY_PREFETCH = 0, 1, 2
OcrStatus = Literal["ready", "loading", "disabled", "unavailable"]


@dataclass(frozen=True)
class OcrChar:
    char: str
    x: float  # 切り抜きの幅に対する字の中心（0〜1）
    score: float


@dataclass(frozen=True)
class OcrResult:
    text: str
    score: float
    chars: tuple[OcrChar, ...]  # 空白は含まない


EMPTY = OcrResult("", 0.0, ())


class OcrEngine:
    _instance: "OcrEngine | None" = None
    _instance_lock = threading.Lock()

    @classmethod
    def get(cls) -> "OcrEngine":
        """プロセスに1つ。ここではモデルを読み込まない。"""
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def __init__(self, enabled: bool = True, idle_release_sec: float = IDLE_RELEASE_SEC):
        self._enabled = enabled
        self._idle = idle_release_sec
        self._queue: queue.PriorityQueue = queue.PriorityQueue()
        self._order = itertools.count()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._results: OrderedDict[str, OcrResult] = OrderedDict()
        self._pending: dict[str, Future] = {}
        self._engine: Any | None = None
        self._failed = False

    # ---- 設定と状態 ----

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        """設定 ocr_enabled を写す。無効にすると待ちを取り消し、モデルも手放す。"""
        self._enabled = enabled
        if enabled:
            self._failed = False
        else:
            self.cancel_pending()
            self.release()

    @property
    def status(self) -> OcrStatus:
        if not self._enabled:
            return "disabled"
        if self._failed or _bundled_model() is None:
            return "unavailable"
        return "ready" if self._engine is not None else "loading"

    # ---- 認識 ----

    def submit(self, image: np.ndarray, priority: int = PRIORITY_VISIBLE) -> "Future[OcrResult | None]":
        """1行の切り抜き（灰色か BGR）を読む予約をする。無効なら None で終わった Future。"""
        done: Future = Future()
        if not self._enabled or self._failed or image.size == 0:
            done.set_result(None)
            return done
        key = image_key(image)
        with self._lock:
            hit = self._results.get(key)
            if hit is not None:
                self._results.move_to_end(key)
                done.set_result(hit)
                return done
            waiting = self._pending.get(key)
            if waiting is not None and not waiting.cancelled():
                if priority == PRIORITY_DRAG:  # 先読み中の行をなぞったら、先頭にも入れる
                    self._queue.put((priority, next(self._order), key, image, waiting))
                return waiting
            self._pending[key] = done
            self._queue.put((priority, next(self._order), key, image, done))
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, name="ocr", daemon=True)
                self._thread.start()
        return done

    def recognize(self, image: np.ndarray, priority: int = PRIORITY_VISIBLE,
                  timeout: float | None = 10.0) -> OcrResult | None:
        """読んだ結果。timeout 秒で間に合わなければ None（読み取りは裏で続く）。0 なら待たない。"""
        future = self.submit(image, priority)
        if timeout is not None and timeout <= 0:
            return future.result() if future.done() and not future.cancelled() else None
        try:
            return future.result(timeout)
        except Exception:  # 時間切れ・取り消し・失敗は、どれも「読めなかった」と同じ
            return None

    def warm_up(self) -> None:
        """起動直後に裏でモデルを読み込んでおく。終わりを待たない。"""
        self.submit(np.full((48, 320), 255, np.uint8), PRIORITY_PREFETCH)

    def cancel_pending(self) -> None:
        """答案を切り替えたとき、まだ始めていない読み取りを取り消す。"""
        with self._lock:
            for key, future in list(self._pending.items()):
                if future.cancel():
                    del self._pending[key]

    def release(self) -> None:
        """モデルを手放す。次に使うとき読み直す。"""
        self._engine = None

    def clear_results(self) -> None:
        """案件を消すときに、読んだ文もメモリから消す。"""
        with self._lock:
            self._results.clear()

    # ---- 担当スレッド ----

    def _run(self) -> None:
        while True:
            try:
                _, _, key, image, future = self._queue.get(timeout=self._idle)
            except queue.Empty:
                self.release()
                with self._lock:
                    if self._queue.empty():
                        self._thread = None
                        return
                continue
            if future.done() or not future.set_running_or_notify_cancel():
                continue
            result: OcrResult | None = None
            try:
                engine = self._engine or self._load()
                if engine is not None:
                    result = _read(engine, image)
            except Exception:
                result = None
            with self._lock:
                self._pending.pop(key, None)
                if result is not None:
                    self._results[key] = result
                    while len(self._results) > RESULT_CACHE:
                        self._results.popitem(last=False)
            future.set_result(result)

    def _load(self) -> Any | None:
        model = _bundled_model()
        if model is None or not self._enabled:
            self._failed = model is None
            return None
        try:
            from rapidocr import RapidOCR

            engine = RapidOCR(params={
                "Global.log_level": "critical",
                "Global.use_det": False,
                "Global.use_cls": False,
                "Rec.model_path": str(model),
                "EngineConfig.onnxruntime.intra_op_num_threads": 2,
                "EngineConfig.onnxruntime.inter_op_num_threads": 1,
                "EngineConfig.onnxruntime.enable_cpu_mem_arena": False,
            })
        except Exception:
            self._failed = True
            return None
        self._engine = engine
        return engine


def image_key(image: np.ndarray) -> str:
    """画素から作る鍵。枠が少し動いても、切り抜きが同じなら読み直さない。"""
    head = f"{MODEL_NAME}|{PREPROCESS_VERSION}|{image.shape}|".encode()
    return hashlib.sha256(head + np.ascontiguousarray(image).tobytes()).hexdigest()


def _bundled_model() -> Path | None:
    spec = importlib.util.find_spec("rapidocr")
    if spec is None or not spec.submodule_search_locations:
        return None
    path = Path(next(iter(spec.submodule_search_locations))) / "models" / f"{MODEL_NAME}.onnx"
    return path if path.is_file() else None


def _read(engine: Any, image: np.ndarray) -> OcrResult:
    if image.ndim == 2:
        image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    out = engine(image, use_det=False, use_cls=False, use_rec=True, return_word_box=True)
    if not out.txts:
        return EMPTY
    text, score = str(out.txts[0]).strip(), float(out.scores[0])
    info = out.word_results[0] if out.word_results else None
    chars: list[OcrChar] = []
    if info is not None and getattr(info, "line_txt_len", 0):
        for word, cols, confs in zip(info.words, info.word_cols, info.char_confs):
            for c, col, conf in zip(word, cols, confs):
                chars.append(OcrChar(c, min(1.0, (float(col) + 0.5) / info.line_txt_len), float(conf)))
    return OcrResult(text, score, tuple(chars))
