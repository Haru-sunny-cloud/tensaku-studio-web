"""組版の道具を読み込んだまま待つプロセス。頼まれるたびに自分の写し（fork）を作り、その中で1件だけ組む。

道具は大域変数を書き換えるので、1件ごとに別のプロセスで動かす。毎回いちから起動すると、読み込みだけで4秒ほどかかる。
写しなら読み込みは終わっていて、書き換えも、落ちたときの影響も、次の1件へ残らない。

- 親とのやり取りは標準入出力の1行ずつの JSON。姓も答案の場所もここを通り、プロセスの引数の一覧には出ない。
- fork のない環境（Windows）と、このプロセスが使えないときは、`engine_adapter` が今までどおり1件ずつ起動する。
"""
from __future__ import annotations

import atexit
import importlib.machinery
import json
import os
import signal
import subprocess
import sys
import threading
import uuid
from pathlib import Path

HAS_FORK = hasattr(os, "fork")


# ---------------------------------------------------------------- 待つ側（別プロセス）

def _remember_code() -> None:
    """道具は同じファイルを何度も読み込み直す。翻訳した結果を覚え、中身だけを毎回動かす。"""
    known: dict[str, object] = {}
    slow = importlib.machinery.SourceFileLoader.get_code

    def get_code(self, name):
        path = self.get_filename(name)
        if path not in known:
            known[path] = slow(self, name)
        return known[path]
    importlib.machinery.SourceFileLoader.get_code = get_code


def _serve() -> int:
    replies = os.fdopen(os.dup(1), "wb", buffering=0)
    silent = os.open(os.devnull, os.O_RDWR)
    os.dup2(silent, 1)
    os.dup2(silent, 2)
    _remember_code()
    from . import engine_adapter
    engine_adapter.warm_up()
    jobs: dict[int, str] = {}
    early: set[int] = set()

    def reply(**message) -> None:
        replies.write(json.dumps(message).encode() + b"\n")

    def reap(*_) -> None:
        while True:
            try:
                pid, _status = os.waitpid(-1, os.WNOHANG)
            except ChildProcessError:
                return
            if pid == 0:
                return
            if pid in jobs:
                reply(job=jobs.pop(pid), done=True)
            else:
                early.add(pid)      # 番号を控える前に終わった写し
    signal.signal(signal.SIGCHLD, reap)
    reply(ready=True)
    while line := sys.stdin.buffer.readline():
        order = json.loads(line)
        pid = os.fork()
        if pid == 0:
            code = 1
            try:
                signal.signal(signal.SIGCHLD, signal.SIG_DFL)
                os.setsid()
                os.dup2(silent, 0)
                replies.close()
                code = engine_adapter.compose(Path(order["folder"]), order["options"])
            except BaseException:
                pass        # 結果のファイルがないことで、親が「途中で終わった」と分かる
            finally:
                os._exit(code)
        signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGCHLD})
        reply(job=order["job"], pid=pid)
        if pid in early:
            early.discard(pid)
            reply(job=order["job"], done=True)
        else:
            jobs[pid] = order["job"]
        signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGCHLD})
    return 0


# ---------------------------------------------------------------- 頼む側

class Job:
    def __init__(self) -> None:
        self.pid: int | None = None
        self.started, self.ended = threading.Event(), threading.Event()
        self.lost = False           # 待つプロセスのほうが先に終わった

    def kill(self) -> None:
        """写しを、孫プロセスごと止める。"""
        self.started.wait(5)
        if self.pid is not None and not self.ended.is_set():
            try:
                os.killpg(self.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                try:
                    os.kill(self.pid, signal.SIGKILL)       # まだ自分の組を作る前
                except ProcessLookupError:
                    pass
            self.ended.wait(5)


class WarmEngine:
    def __init__(self, command: list[str], env: dict[str, str]):
        self._command, self._env = command, env
        self._lock = threading.Lock()
        self._process: subprocess.Popen | None = None
        self._jobs: dict[str, Job] = {}
        self._failures = 0

    def start(self) -> bool:
        """温めておく。使えないなら False。"""
        with self._lock:
            return self._ensure()

    def _ensure(self) -> bool:
        if not HAS_FORK or self._failures >= 3:
            return False
        if self._process is not None and self._process.poll() is None:
            return True
        try:
            process = subprocess.Popen(self._command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                       env=self._env, start_new_session=True)
        except OSError:
            self._failures += 1
            return False
        self._process = process
        threading.Thread(target=self._listen, args=(process,), name="warm-engine", daemon=True).start()
        return True

    def _listen(self, process: subprocess.Popen) -> None:

        ready = False
        for line in process.stdout:
            message = json.loads(line)
            if message.get("ready"):
                ready, self._failures = True, 0
                continue
            job = self._jobs.get(message["job"])
            if job is None:
                continue
            if "pid" in message:
                job.pid = message["pid"]
                job.started.set()
            if message.get("done"):
                self._jobs.pop(message["job"], None)
                job.ended.set()
        process.wait()
        with self._lock:
            if not ready:
                self._failures += 1
            for key, job in list(self._jobs.items()):
                if job.owner is process:
                    self._jobs.pop(key)
                    job.lost = True
                    job.started.set()
                    job.ended.set()

    def submit(self, folder: Path, options: dict) -> Job | None:
        """1件を頼む。頼めなければ None。"""
        with self._lock:
            if not self._ensure():
                return None
            key, job = str(uuid.uuid4()), Job()
            job.owner = self._process
            self._jobs[key] = job
            try:
                self._process.stdin.write(json.dumps({"job": key, "folder": str(folder), "options": options}).encode() + b"\n")
                self._process.stdin.flush()
            except OSError:
                self._jobs.pop(key, None)
                return None
            return job

    def close(self) -> None:
        with self._lock:
            process, self._process = self._process, None
        if process is not None:
            try:
                process.stdin.close()
                process.wait(2)
            except (OSError, subprocess.TimeoutExpired):
                process.kill()


_shared: WarmEngine | None = None
_shared_lock = threading.Lock()


def shared(env: dict[str, str]) -> WarmEngine:
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = WarmEngine([sys.executable, "-B", "-W", "ignore", "-m", __name__], env)
            atexit.register(_shared.close)
        return _shared


if __name__ == "__main__":
    sys.exit(_serve())
