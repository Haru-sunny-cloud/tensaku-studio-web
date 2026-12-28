"""文字の読み取りを、JavaScript の作業役に頼む。

今のアプリの処理は、読み終わるまでその場で待つ書き方になっている。ブラウザではその場で待てないので、
「まず動かす → 読めていない行を控える → まとめて読む → もう一度動かす」をくり返す。前処理と文への直し方は RapidOCR 3.10.1 と同じ。
"""
from __future__ import annotations

import asyncio
import math
from collections import OrderedDict
from concurrent.futures import Future
from pathlib import Path

import cv2
import numpy as np

from app.cv.ocr_engine import EMPTY, RESULT_CACHE, OcrChar, OcrEngine, OcrResult, image_key

HEIGHT, LEAST = 48, 320
ROUNDS = 8

results: OrderedDict[str, OcrResult] = OrderedDict()
wanted: dict[str, np.ndarray] = {}      # 答えがないと先へ進めない行
later: dict[str, tuple[np.ndarray, Future]] = {}        # 先に読んでおく行
progress: list = []       # 読み取りの進みを見ている間だけ、1行読むたびに呼ぶ物が入る
_ask = None
_letters: list[str] = []


def _prepare(image: np.ndarray) -> tuple[int, float, bytes]:
    if image.ndim == 2:
        image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    h, w = image.shape[:2]
    most = max(LEAST / HEIGHT, w / h)
    width = int(HEIGHT * most)
    own = min(width, math.ceil(HEIGHT * w / h))
    x = np.zeros((3, HEIGHT, width), np.float32)
    x[:, :, :own] = (cv2.resize(image, (own, HEIGHT)).astype("float32").transpose(2, 0, 1) / 255 - 0.5) / 0.5
    return width, w / h / most, x.tobytes()


def _decode(best: list[int], sure: list[float], share: float) -> OcrResult:
    cols = [i for i, b in enumerate(best) if b and (i == 0 or b != best[i - 1])]
    if not cols:
        return EMPTY
    text = "".join(_letters[best[i]] for i in cols)
    span = len(best) * share
    chars = tuple(OcrChar(_letters[best[i]], min(1.0, (i + 0.5) / span), float(sure[i])) for i in cols if not _letters[best[i]].isspace())
    return OcrResult(text.strip(), round(float(np.mean([round(sure[i], 5) for i in cols])), 5), chars)


async def _read(images: dict[str, np.ndarray]) -> None:
    async def one(key: str, image: np.ndarray) -> None:
        width, share, x = _prepare(image)
        out = await _ask(width, x)
        if not out:         # 係が答えられなかった。空と決めつけずに、次に要る時にまた頼む
            return
        results[key] = _decode(list(out[0]), list(out[1]), share)
        while len(results) > RESULT_CACHE:
            results.popitem(last=False)
        for tell in progress:
            tell(key)
    await asyncio.gather(*(one(k, i) for k, i in images.items()))


async def settle(work):
    """読み取りがそろうまで `work` をくり返し、最後の結果を返す。`work` は、何度動かしても困らない物だけ。"""
    for left in range(ROUNDS, -1, -1):
        wanted.clear()
        try:
            done, error = work(), None
            if asyncio.iscoroutine(done):
                done = await done
        except Exception as e:      # noqa: BLE001  読めていないせいかもしれないので、読んでから決める
            done, error = None, e
        if not wanted or not left:
            break
        asked = dict(wanted)
        await _read(asked)
        if not any(key in results for key in asked):        # 係が動いていない。字なしのまま進める
            break
    if error is not None:
        raise error
    return done


async def ahead(work) -> int:
    """`work` に要る行を、手の空いている時に1行ずつ読んでおく。読んだ数を返す。"""
    kept = dict(wanted)
    wanted.clear()
    work()
    lines = dict(wanted)
    wanted.clear()
    wanted.update(kept)
    for key, image in lines.items():
        if key not in results:
            await _read({key: image})
    return len(lines)


async def _read_later() -> None:
    while later:
        key, (image, future) = next(iter(later.items()))
        if key not in results:
            await _read({key: image})
        later.pop(key, None)
        if not future.done():
            future.set_result(results.get(key))
        await asyncio.sleep(0)


_reading = None


def install(ask) -> None:
    global _ask
    _ask = ask
    _letters[:] = ["", *Path("/app/model/letters.txt").read_text(encoding="utf-8").split("\n"), " "]

    def submit(self, image, priority=1) -> Future:
        global _reading
        done: Future = Future()
        if not self._enabled or image.size == 0:
            done.set_result(None)
            return done
        key = image_key(image)
        if key in results:
            done.set_result(results[key])
        elif key in later:
            return later[key][1]
        else:
            later[key] = (image, done)
            if _reading is None or _reading.done():
                _reading = asyncio.ensure_future(_read_later())
        return done

    def recognize(self, image, priority=1, timeout=10.0):
        if not self._enabled or image.size == 0:
            return None
        key = image_key(image)
        if key not in results and (timeout is None or timeout > 0):
            wanted[key] = image
        return results.get(key)

    OcrEngine.submit, OcrEngine.recognize = submit, recognize
    OcrEngine.warm_up = OcrEngine.cancel_pending = lambda self, *_: None
    OcrEngine.clear_results = lambda self: results.clear()
    OcrEngine.status = property(lambda self: "ready" if self._enabled else "disabled")
