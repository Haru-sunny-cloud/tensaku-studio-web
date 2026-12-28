"""裏の仕事: 通知（SSE）・枠の検出・本組版・書き出し（契約書 §4.4・§4.6）。

- 組版と書き出しは、合わせて同時に2件まで。同じ答案の組版は並べない（作業フォルダの片づけがぶつかるため）。
- ログには、処理の名前・種類・`code` だけを書く。例外の文には答案の字が入りうるので書かない。
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
import uuid
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field as dc_field
from pathlib import Path

from . import StudioError, failure_place
from .engine_adapter import INK_FILE, build_answer, check_export_request, current_hash, export_answers
from .models import (
    Answer, AnswerUpdatedEvent, Build, BuildState, BuildUpdatedEvent, ExportJob, ExportRequest, ExportUpdatedEvent, Field, Job,
    JobUpdatedEvent, Model, Project, Settings,
)
from .storage import Store, not_found, now

log = logging.getLogger("tensaku")

BUILD_WORKERS = 2
LET_FINISH_AFTER = 3.0      # 書き続けていても、これより長くは紙の赤入れを古いままにしない（走行中の組版を終わらせる）
KEEP_RECORDS = 200
QUEUE_LIMIT = 500
ACTIVE = ("queued", "running")


def log_failure(what: str, error: BaseException) -> None:
    """例外の種類と場所だけを残す。"""
    log.error("%s failed %s", what, failure_place(error))


def crashed(code: str, message: str, error: BaseException | None = None) -> StudioError:
    return StudioError(code, message, "もう一度試してください。続くときは、直前の変更を戻してください。", status=500,
                       detail=failure_place(error) if error else None)


def _remember(records: OrderedDict, key: str, value) -> None:
    records[key] = value
    records.move_to_end(key)
    while len(records) > KEEP_RECORDS:
        records.popitem(last=False)


# ---------------------------------------------------------------- 通知

class EventHub:
    """案件ごとの購読者へ `StudioEvent` を配る。どのスレッドから呼んでもよい。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()      # 終了の合図（シグナル）の中からも `close()` を呼ぶ
        self._listeners: dict[str, list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]]] = {}

    @contextmanager
    def subscribe(self, project_id: str):
        """イベントループの中で呼ぶ。渡される Queue の `None` は「つなぎ直してほしい」の印。"""
        entry = (asyncio.get_running_loop(), asyncio.Queue())
        with self._lock:
            self._listeners.setdefault(project_id, []).append(entry)
        try:
            yield entry[1]
        finally:
            with self._lock:
                left = [e for e in self._listeners.get(project_id, []) if e is not entry]
                if left:
                    self._listeners[project_id] = left
                else:
                    self._listeners.pop(project_id, None)

    def publish(self, project_id: str, event: Model) -> None:
        with self._lock:
            listeners = list(self._listeners.get(project_id, []))
        if not listeners:
            return
        data = event.model_dump_json()
        for loop, queue in listeners:
            self._send(loop, queue, data)

    def close(self, project_id: str | None = None) -> None:
        """案件を消したとき・終了するときに、つながりを切る。"""
        with self._lock:
            listeners = [e for pid, entries in self._listeners.items() if project_id in (None, pid) for e in entries]
        for loop, queue in listeners:
            self._send(loop, queue, None)

    @staticmethod
    def _send(loop: asyncio.AbstractEventLoop, queue: asyncio.Queue, data: str | None) -> None:
        def put() -> None:
            queue.put_nowait(data if queue.qsize() < QUEUE_LIMIT else None)
        try:
            loop.call_soon_threadsafe(put)
        except RuntimeError:
            pass        # 相手のループがもう終わっている


# ---------------------------------------------------------------- 枠の検出・型の適用

class LayoutJobs:
    """枠の検出と型の適用。重いので1つずつ順に行う。"""

    def __init__(self, store: Store, hub: EventHub):
        self._store, self._hub = store, hub
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="layout")
        self._lock = threading.Lock()
        self._jobs: OrderedDict[str, tuple[str, Job]] = OrderedDict()
        # まだ始まっていない「枠を写す」仕事 → (元に戻して消えた枠, 変わった枠の番号)
        self._carrying: dict[tuple[str, str], tuple[list[Field], set[str]]] = {}
        self._closing = threading.Event()

    def start(self, project_id: str, answer_id: str, revision: int | None, kind: str,
              work: Callable[[Project, Answer], Callable[[Project, Answer], None]], *, failed_status: str | None = "failed") -> Job:
        """`detecting` にして仕事を積む。`work` は時間のかかる計算をして、結果を答案へ入れる関数を返す。

        `failed_status` が None なら、失敗したときに元の `layout_status` へ戻す。
        """
        before = "pending"

        def mark(_: Project, answer: Answer) -> None:
            nonlocal before
            if answer.layout_status == "detecting":
                raise StudioError("LAYOUT_BUSY", "枠を探しています。", "終わるまで少し待ってください。", status=409, where={"answer_id": answer_id})
            before, answer.layout_status = answer.layout_status, "detecting"

        answer = self._store.update_answer(project_id, answer_id, revision, mark, history=False, by_system=True)
        job = Job(id=str(uuid.uuid4()), kind=kind, answer_id=answer_id, status="queued", progress=0.0, error=None)
        self._publish(project_id, job)
        self._hub.publish(project_id, AnswerUpdatedEvent(type="answer.updated", answer_id=answer_id, revision=answer.revision))
        self._pool.submit(self._run, project_id, job, work, failed_status or before)
        return job

    def _run(self, project_id: str, job: Job, work, failed_status: str) -> None:
        error: StudioError | None = None
        change: Callable[[Project, Answer], None] = lambda _, a: setattr(a, "layout_status", failed_status)
        try:
            if self._closing.is_set():
                return              # 次に起動したとき `recover()` が印を外す
            self._publish(project_id, job := job.model_copy(update={"status": "running"}))
            try:
                self._finish(project_id, job.answer_id, work(*self._store.get_answer(project_id, job.answer_id)), wait=True)
            except StudioError as e:
                error = e
            except Exception as e:
                log_failure(job.kind, e)
                error = crashed("DETECT_FAILED", "枠を見つけられませんでした。")
            if error is not None:
                self._finish(project_id, job.answer_id, change, wait=True)
        except StudioError as e:    # 仕事の間に案件か答案が消された
            error = e
        except Exception as e:
            log_failure(job.kind, e)
            error = crashed("DETECT_FAILED", "枠を見つけられませんでした。")
        self._publish(project_id, job.model_copy(update={
            "status": "failed" if error else "succeeded", "progress": 1.0, "error": error.to_api_error() if error else None}))

    def carry(self, project_id: str, answer_id: str, vanished: list[Field], changed: set[str],
              work: Callable[[list[Field], frozenset[str]], None]) -> None:
        """この答案で直した枠を、ほかの答案へ写す仕事を積む。続けて直したときは、まだ始まっていない1件にまとめる。

        ほかの答案は `detecting` にしない（写す間も採点できる）。失敗しても、直した答案はそのまま残る。
        """
        key = (project_id, answer_id)
        with self._lock:
            waiting = key in self._carrying
            gone, ids = self._carrying.setdefault(key, ([], set()))
            gone.extend(vanished)
            ids.update(changed)
        if not waiting:
            self._pool.submit(self._run_carry, key, work)

    def _run_carry(self, key: tuple[str, str], work: Callable[[list[Field], frozenset[str]], None]) -> None:
        with self._lock:
            vanished, changed = self._carrying.pop(key)
        if self._closing.is_set():
            return
        try:
            work(vanished, frozenset(changed))
        except StudioError as e:        # その間に案件か答案が消された
            log.warning("carry skipped code=%s", e.code)
        except Exception as e:
            log_failure("carry", e)

    def _finish(self, project_id: str, answer_id: str, change: Callable[[Project, Answer], None], *, wait: bool = False) -> None:
        """結果を答案へ入れる。`wait` は、書けない間（空き容量がないなど）待つ。やめると `detecting` のまま残り、編集できなくなる。"""
        while True:
            try:
                with self._store.lock(project_id):
                    _, answer = self._store.get_answer(project_id, answer_id)
                    answer = self._store.update_answer(project_id, answer_id, answer.revision, change, history=False, by_system=True)
                break
            except StudioError as e:
                if not wait or e.code != "STORAGE_FAILED" or self._closing.wait(3):
                    raise
        self._hub.publish(project_id, AnswerUpdatedEvent(type="answer.updated", answer_id=answer_id, revision=answer.revision))

    def _publish(self, project_id: str, job: Job) -> None:
        with self._lock:
            _remember(self._jobs, job.id, (project_id, job))
        self._hub.publish(project_id, JobUpdatedEvent(type="job.updated", job=job))

    def get(self, project_id: str, job_id: str) -> Job:
        with self._lock:
            owner, job = self._jobs.get(job_id, (None, None))
        if job is None or owner != project_id:
            raise not_found("処理")
        return job

    def recover(self) -> None:
        """検出の途中で終了した答案は、`detecting` のままだと編集できない。起動時に `failed` へ直す。"""
        for summary in self._store.list_projects():
            for answer in self._store.load(summary.id).answers:
                if answer.layout_status == "detecting":
                    self._finish(summary.id, answer.id, lambda _, a: setattr(a, "layout_status", "failed"))

    def close(self) -> None:
        self._closing.set()
        self._pool.shutdown(wait=True)


# ---------------------------------------------------------------- 本組版・書き出し

@dataclass
class _Slot:
    """1答案の組版の状態。"""
    since: float                                        # 最後の成功（まだなければ最初の依頼）の時刻
    busy: threading.Lock = dc_field(default_factory=threading.Lock)      # 作業フォルダを使っている間
    current: Build | None = None
    last_success: Build | None = None
    cancel: threading.Event = dc_field(default_factory=threading.Event)  # current を止める
    running: list[threading.Event] = dc_field(default_factory=list)      # 積んだ・走っている全部の組版（終わらせる古い物も含む）
    builds: OrderedDict[str, Build] = dc_field(default_factory=OrderedDict)
    pdfs: OrderedDict[str, Path] = dc_field(default_factory=OrderedDict)


@dataclass
class _Export:
    project_id: str
    answer_ids: set[str]
    job: ExportJob
    path: Path | None = None
    cancel: threading.Event = dc_field(default_factory=threading.Event)


class BuildJobs:
    def __init__(self, store: Store, hub: EventHub, settings: Callable[[], Settings]):
        self._store, self._hub, self._settings = store, hub, settings
        self._pool = ThreadPoolExecutor(max_workers=BUILD_WORKERS, thread_name_prefix="build")
        self._lock = threading.RLock()
        self._slots: dict[tuple[str, str], _Slot] = {}
        self._exports: OrderedDict[str, _Export] = OrderedDict()

    # ---- 本組版

    def request(self, project_id: str, answer_id: str) -> Build:
        """今の内容の組版を頼む。同じ内容の成功があれば、それを返す（`status` が `succeeded`）。"""
        project, answer = self._store.get_answer(project_id, answer_id)
        settings = self._settings()
        digest = current_hash(project, answer, settings)
        with self._lock:
            slot = self._slots.setdefault((project_id, answer_id), _Slot(since=time.monotonic()))
            done, active = slot.last_success, slot.current
            if done is not None and done.input_hash == digest and slot.pdfs[done.id].is_file():
                self._supersede(project_id, slot, stop=True)
                slot.current = done
                return done
            if active is not None and active.status in ACTIVE and active.input_hash == digest:
                return active
            self._supersede(project_id, slot, stop=time.monotonic() - slot.since <= LET_FINISH_AFTER)
            build = Build(id=str(uuid.uuid4()), answer_id=answer_id, answer_revision=answer.revision, input_hash=digest,
                          return_form=settings.return_form, status="queued", degraded=False, page_count=None, needs_transcription=[],
                          checks=[], marks={}, mark_boxes=[], error=None, created_at=now(), finished_at=None)
            slot.cancel = threading.Event()
            slot.running.append(slot.cancel)
            self._record(project_id, slot, build)
            slot.current = build
            self._pool.submit(self._run_build, project_id, slot, build, project, answer, settings, slot.cancel)
        return build

    def _supersede(self, project_id: str, slot: _Slot, *, stop: bool) -> None:
        """新しい依頼が来たので、前の依頼を取り下げる。走行中の物は `stop` のときだけ止める。"""
        old = slot.current
        if old is not None and (old.status == "queued" or (old.status == "running" and stop)):
            slot.cancel.set()
            self._record(project_id, slot, old.model_copy(update={"status": "superseded", "finished_at": now()}))

    def _record(self, project_id: str, slot: _Slot, build: Build, pdf: Path | None = None) -> None:
        with self._lock:
            _remember(slot.builds, build.id, build)
            if slot.current is not None and slot.current.id == build.id:
                slot.current = build
            if pdf is not None:
                _remember(slot.pdfs, build.id, pdf)
                slot.last_success, slot.since = build, time.monotonic()
        self._hub.publish(project_id, BuildUpdatedEvent(type="build.updated", build=build))

    def _run_build(self, project_id: str, slot: _Slot, build: Build, project: Project, answer: Answer, settings: Settings,
                   cancel: threading.Event) -> None:
        if not _acquire(slot.busy, cancel):
            with self._lock:
                slot.running.remove(cancel)
            return
        try:
            with self._lock:        # 取り下げと行き違わないよう、同じ鍵の中で「走行中」にする
                if cancel.is_set():
                    return
                self._record(project_id, slot, build := build.model_copy(update={"status": "running"}))
            pdf = None
            try:
                output = build_answer(project, answer, settings, self._store.normalized_pdf(project_id, answer.id),
                                      self._store.builds_dir(project_id, answer.id), build_id=build.id, cancel=cancel)
                done, pdf = output.build.model_copy(update={"created_at": build.created_at}), output.pdf
            except StudioError as e:
                done = _failed(build, e)
            except Exception as e:
                if not cancel.is_set():         # 答案を消している途中の失敗は、数えない
                    log_failure("build", e)
                done = _failed(build, crashed("BUILD_CRASHED", "組版が途中で終わりました。入力は残っています。", e))
            with self._lock:
                if not cancel.is_set():         # 取り下げた物は、もう `superseded` と知らせてある
                    self._record(project_id, slot, done, pdf)
        finally:
            with self._lock:
                slot.running.remove(cancel)
            slot.busy.release()

    def _slot(self, project_id: str, answer_id: str) -> _Slot | None:
        with self._lock:
            return self._slots.get((project_id, answer_id))

    def state(self, project_id: str, answer_id: str) -> BuildState:
        project, answer = self._store.get_answer(project_id, answer_id)
        slot = self._slot(project_id, answer_id)
        if slot is None:
            return BuildState(current=None, last_success=None, up_to_date=False)
        with self._lock:
            current, done = slot.current, slot.last_success
        try:
            fresh = done is not None and current_hash(project, answer, self._settings()) == done.input_hash
        except StudioError:         # 今の内容では組めない
            fresh = False
        return BuildState(current=current, last_success=done, up_to_date=fresh)

    def get(self, project_id: str, answer_id: str, build_id: str) -> Build:
        slot = self._slot(project_id, answer_id)
        build = slot.builds.get(build_id) if slot else None
        if build is None:
            raise not_found("組版")
        return build

    def pdf(self, project_id: str, answer_id: str, build_id: str) -> Path:
        if self.get(project_id, answer_id, build_id).status != "succeeded":
            raise StudioError("BUILD_NOT_READY", "返却PDF はまだできていません。", "組版が終わるまで待ってください。", status=409,
                              where={"answer_id": answer_id})
        path = self._slot(project_id, answer_id).pdfs.get(build_id)
        if path is None or not path.is_file():
            raise not_found("返却PDF")     # 古い版は片づけてある
        return path

    def ink(self, project_id: str, answer_id: str, build_id: str) -> Path:
        """答案に重ねる赤入れ（`ink.read_ink`）。返却PDF と同じフォルダにある。"""
        path = self.pdf(project_id, answer_id, build_id).parent / INK_FILE
        if not path.is_file():
            raise not_found("赤入れ")
        return path

    # ---- 書き出し

    def export(self, project_id: str, request: ExportRequest) -> ExportJob:
        check_export_request(self._store.load(project_id), request)     # 版が古い依頼は、ここで断る
        job = ExportJob(id=str(uuid.uuid4()), status="queued", format=request.format, progress=0.0, file_name=None, checks=[], error=None)
        entry = _Export(project_id, {t.answer_id for t in request.answers}, job)
        with self._lock:
            _remember(self._exports, job.id, entry)
        self._pool.submit(self._run_export, entry, request, self._settings())
        return job

    def _run_export(self, entry: _Export, request: ExportRequest, settings: Settings) -> None:
        def report(job: ExportJob, path: Path | None = None) -> None:
            with self._lock:
                entry.job, entry.path = job, path
            self._hub.publish(entry.project_id, ExportUpdatedEvent(type="export.updated", export=job))

        with self._lock:
            slots = [self._slots.setdefault((entry.project_id, a), _Slot(since=time.monotonic())) for a in sorted(entry.answer_ids)]
        held = []
        try:
            for slot in slots:      # いつも同じ順に取るので、書き出しどうしで待ち合わない
                if not _acquire(slot.busy, entry.cancel):
                    raise StudioError("NOT_FOUND", "書き出す答案が消されました。", "答案を選び直してください。", status=404)
                held.append(slot)
            report(entry.job.model_copy(update={"status": "running"}))
            report(*export_answers(self._store, entry.project_id, request, settings, export_id=entry.job.id, cancel=entry.cancel,
                                   on_progress=report))
        except StudioError as e:
            report(entry.job.model_copy(update={"status": "failed", "error": e.to_api_error()}))
        except Exception as e:
            log_failure("export", e)
            error = crashed("INTERNAL_ERROR", "書き出しが途中で終わりました。入力は残っています。", e).to_api_error()
            report(entry.job.model_copy(update={"status": "failed", "error": error}))
        finally:
            for slot in held:
                slot.busy.release()

    def _export(self, project_id: str, export_id: str) -> _Export:
        with self._lock:
            entry = self._exports.get(export_id)
        if entry is None or entry.project_id != project_id:
            raise not_found("書き出し")
        return entry

    def get_export(self, project_id: str, export_id: str) -> ExportJob:
        return self._export(project_id, export_id).job

    def export_file(self, project_id: str, export_id: str) -> Path:
        entry = self._export(project_id, export_id)
        if entry.job.status != "succeeded":
            raise StudioError("EXPORT_NOT_READY", "書き出しはまだ終わっていません。", "終わるまで待ってください。", status=409)
        if entry.path is None or not entry.path.is_file():
            raise not_found("書き出したファイル")
        return entry.path

    # ---- 消去・終了

    @contextmanager
    def stopped(self, project_id: str, answer_ids: list[str]):
        """答案を消す間、その答案の組版と書き出しを止めておく。正しく消せたら、状態も捨てる。"""
        wanted = set(answer_ids)
        with self._lock:
            for entry in self._exports.values():
                if entry.project_id == project_id and entry.answer_ids & wanted:
                    entry.cancel.set()
            slots = {a: self._slots.setdefault((project_id, a), _Slot(since=time.monotonic())) for a in sorted(wanted)}
            for slot in slots.values():
                self._supersede(project_id, slot, stop=True)
                for cancel in slot.running:
                    cancel.set()
        held = []
        try:
            for slot in slots.values():
                slot.busy.acquire()
                held.append(slot)
            yield
            with self._lock:
                for a in slots:
                    self._slots.pop((project_id, a), None)
        finally:
            for slot in held:
                slot.busy.release()

    def close(self) -> None:
        with self._lock:
            for slot in self._slots.values():
                for cancel in slot.running:
                    cancel.set()
            for entry in self._exports.values():
                entry.cancel.set()
        self._pool.shutdown(wait=True, cancel_futures=True)


def _acquire(lock: threading.Lock, cancel: threading.Event) -> bool:
    """鍵を待つ。待つ間に取り下げられたら、取らずに False。"""
    while not cancel.is_set():
        if lock.acquire(timeout=0.2):
            if not cancel.is_set():
                return True
            lock.release()
    return False


def _failed(build: Build, error: StudioError) -> Build:
    return build.model_copy(update={"status": "failed", "error": error.to_api_error(), "finished_at": now()})
