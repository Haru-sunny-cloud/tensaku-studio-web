"""ブラウザの中（Pyodide）で、今のサーバーをそのまま動かすための差し替え。`app` を読み込む前に `install()` を呼ぶ。

ブラウザの Python には、別のプロセスもスレッドもない。順番に動かす形へ置き換える。
"""
from __future__ import annotations

import asyncio
import contextlib
import io
import re
import subprocess
import sys
import types
import zipfile
from collections import deque
from concurrent.futures import Future
from pathlib import Path
from urllib.parse import parse_qs, unquote


class InOrder:
    """`ThreadPoolExecutor` の代わり。仕事を1つずつ、画面の返事の合間に動かす。"""
    waiting: deque = deque()
    running = False

    def __init__(self, *_, **__):
        pass

    def submit(self, work, *args, **options) -> Future:
        future: Future = Future()
        InOrder.waiting.append((future, work, args, options))
        if not InOrder.running:
            InOrder.running = True
            asyncio.get_event_loop().call_later(0.01, InOrder._next)
        return future

    @staticmethod
    def _next() -> None:
        future, work, args, options = InOrder.waiting.popleft()
        try:
            future.set_result(work(*args, **options))
        except BaseException as e:      # noqa: BLE001  受け取る側（Future）へ渡す
            future.set_exception(e)
        InOrder.running = bool(InOrder.waiting)
        if InOrder.running:
            asyncio.get_event_loop().call_later(0.01, InOrder._next)

    def shutdown(self, *_, **__) -> None:
        pass


def install() -> None:
    import concurrent.futures

    import anyio.to_thread

    async def run_sync(work, *args, **_):
        return work(*args)
    anyio.to_thread.run_sync = run_sync
    concurrent.futures.ThreadPoolExecutor = InOrder
    subprocess.run = _run


def _run(command, *_, **__):
    """続きのページを組む孫プロセスだけを、同じ場所で動かす。ほか（git の版など）は、ない物として扱う。"""
    from app import engine_adapter
    if "--continued" not in command:
        raise FileNotFoundError(command[0])
    out, argv, code = io.StringIO(), sys.argv, 0
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = engine_adapter._continued([str(c) for c in command[command.index("--continued") + 1:]]) or 0
    except SystemExit as e:
        if isinstance(e.code, str):
            out.write(e.code)
        code = e.code if isinstance(e.code, int) else 0 if e.code is None else 1
    finally:
        sys.argv = argv
    return subprocess.CompletedProcess(command, code, out.getvalue(), "")


def attach() -> None:
    """`app` を読み込んだ後に呼ぶ。組版を同じ場所で動かす。"""
    from app import engine_adapter, main, scoring
    from app.settings import ENGINE_DIR
    start: dict[int, tuple] = {}

    def tools() -> list:
        """読み込んだ組版の道具を全部。道具どうしは属性でつながっている。"""
        found, queue = {}, [*scoring._modules.values(), *sys.modules.values()]
        while queue:
            module = queue.pop()
            if id(module) in found or str(ENGINE_DIR) not in str(getattr(module, "__file__", None) or ""):
                continue
            found[id(module)] = module
            queue.extend(v for v in vars(module).values() if isinstance(v, types.ModuleType))
        return list(found.values())

    def run_worker(folder, surname, form, timeout, cancel):
        if folder.name + folder.parents[1].name in made:       # 組版の係が、もう作ってある
            return _unpack(made.pop(folder.name + folder.parents[1].name), folder)
        if not start:
            engine_adapter.warm_up()
            start.update({id(m): (m, dict(vars(m))) for m in tools()})
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                engine_adapter.compose(folder, {"surname": surname, "form": form})
        finally:        # 道具に当てた差し替えを外し、次の答案に持ち越さない
            subprocess.run = _run
            for module, before in start.values():
                vars(module).clear()
                vars(module).update(before)
        return None if (folder / engine_adapter.RESULT_FILE).is_file() else "crashed"
    engine_adapter._run_worker = run_worker
    engine_adapter.warm_engine_start = main.warm_engine_start = lambda: None


# ---------------------------------------------------------------- 組版の係とのやりとり

made: dict[str, bytes | None] = {}


def _unpack(data: bytes | None, folder: Path) -> str | None:
    if data is None:
        return "crashed"
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        z.extractall(folder)
    return None


def compose_job(project: str, settings: str, answer_id: str, pdf: bytes) -> bytes | None:
    """組版の係の側。1件を組み、作業フォルダの中身をまとめて返す。"""
    from app.engine_adapter import RESULT_FILE, build_answer
    from app.models import Project, Settings
    from app.storage import find_answer
    root = Path("/tmp/job")
    root.mkdir(exist_ok=True)
    source = root / "source.pdf"
    source.write_bytes(pdf)
    loaded = Project.model_validate_json(project)
    folder = build_answer(loaded, find_answer(loaded, answer_id), Settings.model_validate_json(settings), source, root / "builds").folder
    if not (folder / RESULT_FILE).is_file():
        return None
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for path in sorted(p for p in folder.rglob("*") if p.is_file()):
            z.write(path, str(path.relative_to(folder)))
    return out.getvalue()


class Builds:
    """`BuildJobs` の仕事の並び。組む所だけを係に頼み、できた物を受け取ってから、いつもの処理を動かす。"""

    def __init__(self, jobs, ask):
        self.jobs, self.ask, self.lock = jobs, ask, asyncio.Lock()
        self.tasks: set = set()

    def submit(self, work, *args) -> None:
        task = asyncio.ensure_future(self._go(work, args))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def _go(self, work, args) -> None:
        async with self.lock:
            if work.__name__ == "_run_build":
                pid, slot, build, project, answer, settings, cancel = args
                if cancel.is_set():         # 待っている間に、新しい依頼へ替わった
                    return work(*args)
                # 組んでいる間も「待っている」のままだと、次の依頼が来るたびに取り下げられ、書き続ける間は紙が新しくならない
                self.jobs._record(pid, slot, build.model_copy(update={"status": "running"}))
                await self._make(pid, project, answer, settings, cancel)
            else:
                entry, request, settings = args
                for target in request.answers:
                    project, answer = self.jobs._store.get_answer(entry.project_id, target.answer_id)
                    await self._make(entry.project_id, project, answer, settings, entry.cancel)
            work(*args)

    async def _make(self, pid, project, answer, settings, cancel) -> None:
        from app import engine_adapter as e
        from app.storage import find_assignment
        if cancel.is_set():
            return
        try:
            assignment = find_assignment(project, answer.assignment_id)
            if e._missing_frames(assignment, answer):
                return
            digest = e.input_hash(e.engine_documents(assignment, answer), answer, settings)
            folder = self.jobs._store.builds_dir(pid, answer.id) / digest / "答案" / e.engine_answer_id(answer.id)
            if e._is_complete(folder):
                return
            pdf = self.jobs._store.normalized_pdf(pid, answer.id).read_bytes()
        except Exception:       # noqa: BLE001  理由は、いつもの処理がもう一度出す
            return
        made.clear()
        made[folder.name + digest] = await self.ask(project.model_dump_json(), settings.model_dump_json(), answer.id, pdf)

    def shutdown(self, *_, **__) -> None:
        pass


# ---------------------------------------------------------------- 画面からの要求

app = None


class Layouts(Builds):
    """枠の検出の並び。読み取りがそろうまで探し、見つけた結果をいつもの処理へ渡す。"""

    def __init__(self, jobs):
        super().__init__(jobs, None)

    async def _shown(self, pid: str) -> None:
        """答案を受け取った返事を先に出し、画面が知らせを待ち始めるまで待つ。先に探し始めると手がふさがり、答案も進みも出ない。"""
        for _ in range(10):
            await asyncio.sleep(0.2)
            if self.jobs._hub._listeners.get(pid):
                return

    async def _go(self, work, args) -> None:
        import reading
        async with self.lock:
            if work.__name__ == "_run":
                pid, job, find, failed = args
                await self._shown(pid)
                if _rest is not None:       # 先回りの読み取りは、ここで本番に替わる。読み終えた字は控えに残っている
                    _rest.cancel()
                try:
                    store, told = self.jobs._store, 0
                    _, answer = store.get_answer(pid, job.answer_id)

                    def tell(share: float) -> None:
                        nonlocal told
                        if (now := int(share * 100)) > told:
                            told = now
                            self.jobs._publish(pid, job.model_copy(update={"status": "running", "progress": now / 100}))
                    found = await _in_steps(store.normalized_pdf(pid, answer.id), answer.normalized_sha256, answer.page_count,
                                            lambda: find(*store.get_answer(pid, job.answer_id)), tell, analysis=0.15)
                    args = (pid, job, lambda *_: found, failed)
                except Exception:       # noqa: BLE001  理由は、いつもの処理がもう一度出す
                    pass
            work(*args)


READS = re.compile(r"/(read-sheet|check-pdf|snap|snap/adjust|snap/letters|reading|units|clusters)$")       # 何度動かしても、保存した物が変わらない要求


def start(ask, read, sheet) -> None:
    """画面の係の側。いつものサーバーを、通信なしで使える形で始める。"""
    global app, _sheet
    from app import jobs, main
    import reading
    jobs.LET_FINISH_AFTER = -1.0        # 係は途中で止められない。組み始めた物は、いつも紙に出す
    _sheet = sheet
    reading.install(read)
    app = main.app
    studio = app.state.studio
    studio.builds._pool = Builds(studio.builds, ask)
    studio.layouts._pool = Layouts(studio.layouts)
    studio.start()


async def handle(method: str, url: str, headers: list, body: bytes) -> tuple[int, list, bytes]:
    import reading
    call = lambda: _handle(method, url, headers, body)
    path, _, query = url.partition("?")
    sheet = None
    if path.endswith("/read-sheet") and (ticket := parse_qs(query).get("ticket", [""])[0]):
        with contextlib.suppress(Exception):        # 読めない PDF などの理由は、いつもの処理が言う
            sheet = await _read_sheet(ticket, headers, body)
        url = path      # 進みは、もう出し終えた
    reply = await (reading.settle(call) if READS.search(path) else call())
    if sheet:
        global _rest
        if _rest is not None:
            _rest.cancel()
        _rest = asyncio.ensure_future(_read_answers(sheet))
    return reply


async def _in_steps(path: Path, key: str, count: int, work, tell, *, analysis: float):
    """`work`（用紙の読み取りか枠探し）を、1ページ・1行ごとに手を離しながら動かし、終わった分（0〜1）を `tell` へ渡す。

    手を離す間に、画面への返事と知らせが出ていく。進みは、見終わったページと読み終わった行の数。analysis は、線を見る仕事の分。
    """
    import reading
    best, lines, read = 0.0, set(), set()

    def step(share: float) -> None:
        nonlocal best
        best = max(best, share)      # 読む行が後から見つかっても、戻さない
        tell(best)

    def one(name: str) -> None:
        read.add(name)
        if lines:
            step(analysis + (1 - analysis) * len(read & lines) / (len(lines) + 1))

    def look():
        try:
            return work()
        finally:
            lines.update(reading.wanted)
    step(0)
    for n in range(1, count + 1):
        await asyncio.sleep(0)
        app.state.studio.detector.page(path, n, key)
        step(analysis * n / count)
    await asyncio.sleep(0)
    reading.progress.append(one)
    try:
        return await reading.settle(look)
    finally:
        reading.progress.remove(one)


_rest: asyncio.Task | None = None
_sheet = None       # 用紙の読み取りの進みを、画面へ送る口


async def _read_answers(sheet: bytes) -> None:
    """課題を入力している間に、解答欄の字も1行ずつ読んでおく。「添削を始める」の後の枠探しが、待たずに済む。"""
    import tempfile

    from app.storage import sha256
    import reading
    key = sha256(sheet)
    with tempfile.TemporaryDirectory() as folder, contextlib.suppress(Exception):       # 先回りなので、できなくても困らない
        path = Path(folder) / "sheet.pdf"
        path.write_bytes(sheet)
        for _ in range(3):
            await asyncio.sleep(0.3)
            if not await reading.ahead(lambda: app.state.studio.detector.detect(path, doc_key=key)):
                return


async def _read_sheet(ticket: str, headers: list, body: bytes) -> bytes:
    """用紙を先に読んでおき、進みを出す。1ページ・1行ごとに手を離すので、その間に画面へ返事ができる。

    結果は控えに残り、いつもの処理は、それを使って一度で終わる。進みは、見終わったページと読み終わった行の数。
    尋ねられて答えるのでは、線を見る重い仕事の間に答えられず、何も出ない時間ができる。こちらから送る。
    """
    import tempfile

    from app.cv.ocr_engine import OcrEngine
    from app.storage import inspect_pdf, sha256
    from starlette.requests import Request
    import reading
    studio = app.state.studio

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}
    kinds = [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in headers]
    async with Request({"type": "http", "method": "POST", "headers": kinds}, receive).form() as form:
        normalized, count, *_ = inspect_pdf(await form["file"].read())
    key = sha256(normalized)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "sheet.pdf"
        path.write_bytes(normalized)
        await _in_steps(path, key, count, lambda: studio.detector.read_sheet(path, doc_key=key),
                        lambda share: _sheet(ticket, int(share * 100)), analysis=0.4)
    return normalized


async def _handle(method: str, url: str, headers: list, body: bytes) -> tuple[int, list, bytes]:
    path, _, query = url.partition("?")
    sent, status, out, given = [], 500, [], False
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http",
             "path": unquote(path), "raw_path": path.encode(), "query_string": query.encode(), "root_path": "",
             # 届くのは自分のページからの要求だけ。置き場の Origin を付けたままだと、入口の検査が断る（書体の読み込みなど）
             "headers": [(b"host", b"127.0.0.1:8765"), *((k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in headers if k.lower() != "origin")],
             "client": ("127.0.0.1", 1), "server": ("127.0.0.1", 8765)}

    async def receive():
        nonlocal given
        if given:
            await asyncio.Event().wait()
        given = True
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        nonlocal status, sent
        if message["type"] == "http.response.start":
            status, sent = message["status"], [(k.decode("latin-1"), v.decode("latin-1")) for k, v in message["headers"]]
        elif message["type"] == "http.response.body":
            out.append(bytes(message.get("body", b"")))
    await app(scope, receive, send)
    return status, sent, b"".join(out)


async def listen(project_id: str, tell) -> None:
    with app.state.studio.hub.subscribe(project_id) as queue:
        while (data := await queue.get()) is not None:
            tell(data)
