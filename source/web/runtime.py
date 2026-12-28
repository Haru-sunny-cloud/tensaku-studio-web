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
from urllib.parse import unquote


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
                pid, _, _, project, answer, settings, cancel = args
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

    async def _go(self, work, args) -> None:
        import reading
        async with self.lock:
            if work.__name__ == "_run":
                pid, job, find, failed = args
                try:
                    found = await reading.settle(lambda: find(*self.jobs._store.get_answer(pid, job.answer_id)))
                    args = (pid, job, lambda *_: found, failed)
                except Exception:       # noqa: BLE001  理由は、いつもの処理がもう一度出す
                    pass
            work(*args)


READS = re.compile(r"/(read-sheet|snap|snap/adjust|reading|units|clusters)$")       # 何度動かしても、保存した物が変わらない要求


def start(ask, read) -> None:
    """画面の係の側。いつものサーバーを、通信なしで使える形で始める。"""
    global app
    from app import main
    import reading
    reading.install(read)
    app = main.app
    studio = app.state.studio
    studio.builds._pool = Builds(studio.builds, ask)
    studio.layouts._pool = Layouts(studio.layouts)
    studio.start()


async def handle(method: str, url: str, headers: list, body: bytes) -> tuple[int, list, bytes]:
    import reading
    call = lambda: _handle(method, url, headers, body)
    return await (reading.settle(call) if READS.search(url.partition("?")[0]) else call())


async def _handle(method: str, url: str, headers: list, body: bytes) -> tuple[int, list, bytes]:
    path, _, query = url.partition("?")
    sent, status, out, given = [], 500, [], False
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http",
             "path": unquote(path), "raw_path": path.encode(), "query_string": query.encode(), "root_path": "",
             "headers": [(b"host", b"127.0.0.1:8765"), *((k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in headers)],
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
