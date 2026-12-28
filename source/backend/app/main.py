"""Tensaku Studio の API と画面の配信（契約書 §4）。

起動: `cd backend && ../.venv/bin/python -m app.main`（127.0.0.1:8765 だけで待つ）

- 時間のかかる計算（描画・得点・スナップ）は同期の関数に置き、FastAPI のスレッドで動かす。
- ログには、処理の名前・`code`・例外の種類だけを書く。URL・本文・例外の文は書かない。
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import tempfile
import threading
import unicodedata
import uuid
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

import anyio.to_thread
from fastapi import APIRouter, Depends, FastAPI, File, Form, Header, Query, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from starlette.exceptions import HTTPException

from . import StudioError, layout_edit, sample_importer, scoring
from .cv import layout_detect
from .cv.ocr_engine import OcrEngine
from .cv.page_cache import PageCache, PageRenderError, get_page_cache
from .cv.snap import SnapEngine
from .engine_adapter import edit_checks, file_names, measure_overall, preview_name, warm_engine_start
from .jobs import BuildJobs, EventHub, LayoutJobs, crashed, log, log_failure
from .key_places import key_places
from .models import (
    Answer, AnswerEnvelope, AnswerPatch, AnswerUpdatedEvent, ApplyTemplateRequest, AssignmentInput, AssignmentPatch, Build, BuildState,
    CommentsPut, CorrectPut, DetectRequest, ExportJob, ExportRequest, Field, FieldDiscard, Health, IssueCreate, IssuePatch, Job, JudgementsPut, KeyPlace, LayoutConfirm,
    LayoutPatch, Model, Nudge, OverallComment, OverallMeasure, PageUnits, Project, ProjectCreate, ProjectSummary, QuestionComment, ReadLine,
    SampleImportRequest, SampleInfo, Score, Settings, SheetTemplate, SnapAdjustRequest, SnapCreateRequest, SnapCreateResponse, SnapLettersRequest, SnapRequest, SnapResponse, Target,
    TemplateCreate, TemplateUpdate, TranscriptInput,
)
from .pdf_kind import PdfKind, pdf_kind
from .settings import DATA_DIR, ENGINE_DIR, ROOT, load_settings, save_settings
from .storage import MAX_PDF_BYTES, Store, find_answer, find_assignment, inspect_pdf, not_found, sha256

API = "/api/v1"
HOST, PORT = "127.0.0.1", int(os.environ.get("TENSAKU_PORT") or 8765)     # 変えるのは検証のときだけ
HOSTS = frozenset({f"127.0.0.1:{PORT}", f"localhost:{PORT}"})
DEV_ORIGINS = ("http://127.0.0.1:5173", "http://localhost:5173")
ORIGINS = frozenset({*DEV_ORIGINS, *(f"http://{h}" for h in HOSTS)})
CLIENT_HEADER = ("x-tensaku-client", "studio")
PRIVATE = {"Cache-Control": "private, no-store"}
PAGE_DPI = (72, 144, 200)
SSE_KEEPALIVE = 15.0
MEMORY_CHECK = 30.0
FONTS_DIR = ENGINE_DIR / "legacy_tools" / "assets" / "fonts"
CHECK_MARK = ENGINE_DIR / "legacy_tools" / "assets" / "判定印_14.svg"


# ---------------------------------------------------------------- 使い回す部品

class KeyDrafts:
    """課題を作っている間だけ見せる解答解説。案件には入れず、一時フォルダに少しだけ置いて、終わる時に消す。"""

    KEEP = 4

    def __init__(self):
        self._folder = tempfile.TemporaryDirectory(prefix="tensaku-key-")
        self._pages: dict[str, int] = {}
        self._lock = threading.Lock()

    def _path(self, key: str) -> Path:
        return Path(self._folder.name) / f"{key}.pdf"

    def add(self, data: bytes) -> tuple[str, int]:
        content, pages, _, _ = inspect_pdf(data, answer_sheet=False)
        key = uuid.uuid4().hex
        with self._lock:
            self._path(key).write_bytes(content)
            self._pages[key] = pages
            while len(self._pages) > self.KEEP:
                old = next(iter(self._pages))
                del self._pages[old]
                self._path(old).unlink(missing_ok=True)
        return key, pages

    def pdf(self, key: str) -> Path:
        with self._lock:        # 渡した鍵だけを受け取るので、ほかのファイルは読めない
            if key not in self._pages:
                raise not_found("解答解説")
            return self._path(key)

    def close(self) -> None:
        self._folder.cleanup()


class Studio:
    """プロセスに1つずつ置く部品。キャッシュ・OCR・スナップ・検出は、全部の要求で同じ物を使う。"""

    def __init__(self, data_dir: Path, samples_dir: Path | None, dist_dir: Path):
        self.data_dir, self.samples_dir, self.dist_dir = data_dir, samples_dir, dist_dir
        self.store = Store(data_dir)
        self.cache: PageCache = get_page_cache()
        self.ocr = OcrEngine.get()
        self.snapper = SnapEngine(self.cache, self.ocr)
        self.detector = layout_detect.LayoutDetector(self.cache, self.ocr)
        self.hub = EventHub()
        self.layouts = LayoutJobs(self.store, self.hub)
        self.builds = BuildJobs(self.store, self.hub, self.settings)
        self.key_drafts = KeyDrafts()
        self.sheet_reads: dict[str, tuple[int, int]] = {}        # 用紙の読み取りの進み（終わった数, 全部の数）

    def settings(self) -> Settings:
        return load_settings(self.data_dir)

    def sync_ocr(self, enabled: bool) -> None:
        """設定の OCR の入切を、使い回している OCR へ写す。"""
        if enabled != self.ocr.enabled:
            self.ocr.set_enabled(enabled)
        if enabled:
            self.ocr.warm_up()

    def pdf(self, pid: str, answer: Answer) -> Path:
        return self.store.normalized_pdf(pid, answer.id)

    # ---- 答案を返す・変える

    def envelope(self, pid: str, aid: str) -> AnswerEnvelope:
        project, answer = self.store.get_answer(pid, aid)
        assignment = find_assignment(project, answer.assignment_id)
        try:
            score = scoring.score_answer(assignment, answer)
        except StudioError:         # 理由は `checks` に入る
            score = None
        undo, redo = self.store.next_steps(pid, aid)
        return AnswerEnvelope(answer=answer, score=score, checks=edit_checks(assignment, answer, self.settings()),
                              can_undo=undo is not None, can_redo=redo is not None, undo_revision=undo, redo_revision=redo)

    def change(self, pid: str, aid: str, revision: int | None, change: Callable[[Project, Answer], None]) -> AnswerEnvelope:
        return self.changed(pid, self.store.update_answer(pid, aid, revision, change))

    def changed(self, pid: str, answer: Answer) -> AnswerEnvelope:
        self.tell(pid, answer)
        return self.envelope(pid, answer.id)

    def assignment_changed(self, project: Project, asid: str) -> Project:
        """課題を直すと、その課題の答案の点も変わる。"""
        for answer in project.answers:
            if answer.assignment_id == asid:
                self.tell(project.id, answer)
        return project

    def tell(self, pid: str, answer: Answer) -> None:
        self.hub.publish(pid, AnswerUpdatedEvent(type="answer.updated", answer_id=answer.id, revision=answer.revision))

    def forget(self) -> None:
        """答案か案件を消したとき、画像と読んだ文をメモリからも消す（返却PDF の画像も含めて全部）。"""
        self.cache.clear()
        self.snapper.forget()
        self.ocr.clear_results()

    # ---- 下線の高さ

    def complete_target(self, pid: str, answer: Answer, target: Target) -> Target:
        """保存する前の `Target`。高さが null の区間は、筆跡から自動の高さを求める。左右の端は動かさない。"""
        if target.type == "field":
            return target.model_copy(update={"spans": [], "mark": "bracket"})
        where = {"answer_id": answer.id, "field_id": target.field_id}
        field = next((f for f in scoring.answer_fields(answer) if f.id == target.field_id), None)
        if field is None:
            raise StudioError("VALIDATION_ERROR", "指摘の場所が解答欄ではありません。", "場所を選び直してください。", where=where)
        spans = target.spans
        lines = [s.line for s in spans]
        if not lines or lines != list(range(lines[0], lines[0] + len(lines))) or not 0 <= lines[0] <= lines[-1] < len(field.rows) \
                or any(not 0 <= s.x0 < s.x1 <= 1 for s in spans):
            raise StudioError("VALIDATION_ERROR", "下線の範囲が正しくありません。", "範囲を選び直してください。", where=where)
        update: list[dict] = [{} for _ in spans]
        if any(s.underline_offset is None for s in spans):
            measured = self.snapper.adjust(
                self.pdf(pid, answer), field.id, [{"line": s.line, "x0": s.x0, "x1": s.x1} for s in spans], _dump(answer.fields),
                snap_to_ink=False, use_ocr=False, doc_key=answer.normalized_sha256)["target"]["spans"]
            update = [{"underline_offset": m["underline_offset"]} if s.underline_offset is None else {} for s, m in zip(spans, measured)]
        for s, u in zip(spans, update):
            if s.chars is not None and not 0 <= s.chars[0] < s.chars[1] <= len(scoring.row_text(field, s.line)):
                u["chars"] = None       # 転記が変わった後の、古い字の番号
        return target.model_copy(update={"spans": [s.model_copy(update=u) for s, u in zip(spans, update)]})

    def number_letters(self, pid: str, answer: Answer) -> None:
        """答案の文が打ってある行の下線に、何字目から何字目までかを入れる。別紙に文で刷る時の下線になる。"""
        fields = _dump(answer.fields)
        for issue in answer.issues:
            spans = issue.target.spans
            field = next((f for f in fields if f["id"] == issue.target.field_id), None)
            if field is None or all(s.chars is not None or not 0 <= s.line < len(field["rows"]) or not field["rows"][s.line]["text"] for s in spans):
                continue
            found = self.snapper.chars_of(self.pdf(pid, answer), field, [s.model_dump() for s in spans], fields, doc_key=answer.normalized_sha256)
            issue.target = issue.target.model_copy(update={"spans": [
                s.model_copy(update={"chars": tuple(c)}) if s.chars is None and c is not None else s for s, c in zip(spans, found)]})

    # ---- 枠の検出と型

    def detect(self, pid: str, aid: str, revision: int | None, template: str, discard_edits: bool) -> Job:
        def work(project: Project, answer: Answer):
            pdf, key = self.pdf(pid, answer), answer.normalized_sha256
            found = self._match_template(pdf, answer) if template == "auto" else None
            if found is None:
                ids = [q.id for q in find_assignment(project, answer.assignment_id).questions]
                found = self.detector.detect(pdf, question_ids=ids, doc_key=key)["fields"]
            merge = self._merge(found, discard_edits)
            source = self._layout_source(project, answer) if template == "auto" else None
            moved = self._aligned(pid, source, answer) if source else None
            if moved is None:
                return merge

            def change(project: Project, answer: Answer) -> None:       # 先に直した答案の枠を、後から足した答案にも写す
                merge(project, answer)
                self._carry_into(project, answer, source, moved, [])
            return change
        return self.layouts.start(pid, aid, revision, "detect", work)

    @staticmethod
    def _layout_source(project: Project, answer: Answer) -> Answer | None:
        """同じ課題で、人が枠を直した答案。確定した物を先に、直した時の新しい順に選ぶ。"""
        found = [a for a in project.answers if a.id != answer.id and a.assignment_id == answer.assignment_id
                 and a.page_count == answer.page_count and a.layout_status != "detecting" and layout_edit.touched(a)]
        return max(found, key=lambda a: (a.layout_status == "confirmed", max(f.edit.at for f in a.fields if f.edit)), default=None)

    def _aligned(self, pid: str, source: Answer, answer: Answer) -> list[dict] | None:
        """`source` の枠を、`answer` の用紙のずれに合わせて写した物。用紙が違えば None。"""
        fields = layout_edit.carried_fields(source)
        if not fields:
            return []
        pages = self.detector.pages(self.pdf(pid, source), source.normalized_sha256)
        template = layout_detect.make_template("", _dump(fields), [p.boxes for p in pages], [p.skew_deg for p in pages],
                                               source.normalized_sha256)
        result = self._apply(template, self.pdf(pid, answer), answer)
        return result["fields"] if result["matched"] else None

    @staticmethod
    def _carry_into(project: Project, answer: Answer, source: Answer, moved: list[dict], vanished: list[Field],
                    changed: frozenset[str] = frozenset()) -> bool:
        gone = [f for f in source.fields if f.deleted and f.edit is not None] + vanished
        return layout_edit.carry_fields(find_assignment(project, answer.assignment_id), answer, layout_edit.carried_fields(source), moved, gone,
                                        changed)

    def _carry(self, pid: str, aid: str, vanished: list[Field], changed: frozenset[str]) -> None:
        """直した枠を、同じ課題で、まだ人が枠を直していない答案へ写す。書き出し済みの答案と、用紙の合わない答案は動かさない。

        vanished: 元に戻して消えた枠。 changed: 今回の変更で位置か設問が変わった枠の番号。
        """
        project, source = self.store.get_answer(pid, aid)
        if source.layout_status == "detecting" or not (layout_edit.touched(source) or vanished):
            return

        def wanted(a: Answer) -> bool:
            return a.id != aid and a.assignment_id == source.assignment_id and a.page_count == source.page_count \
                and a.layout_status != "detecting" and a.status != "exported" and not layout_edit.touched(a) \
                and (bool(a.fields) or source.layout_status == "confirmed")
        for other in filter(wanted, project.answers):
            moved = self._aligned(pid, source, other)
            if moved is None:
                continue
            with self.store.lock(pid):
                project, now_ = self.store.get_answer(pid, other.id)
                if not wanted(now_) or not self._carry_into(project, now_.model_copy(deep=True), source, moved, vanished, changed):
                    continue
                saved = self.store.update_answer(pid, other.id, now_.revision, lambda p, a: self._carry_into(p, a, source, moved, vanished, changed),
                                                 history=False, by_system=True)
            self.tell(pid, saved)

    def change_layout(self, pid: str, aid: str, save: Callable[[], Answer]) -> AnswerEnvelope:
        """枠が変わりうる変更。変わっていれば、ほかの答案へ写す仕事を積む。"""
        mark = lambda a: [(f.id, f.box, f.role, f.question_id, f.deleted, f.confirmed) for f in a.fields]
        with self.store.lock(pid):
            _, before = self.store.get_answer(pid, aid)
            answer = save()
            project = self.store.load(pid)
        if mark(before) != mark(answer) and any(a.id != aid and a.assignment_id == answer.assignment_id for a in project.answers):
            left = {f.id for f in answer.fields}
            vanished = [f for f in before.fields if f.edit is not None and not f.deleted and f.id not in left]
            place = lambda a: {f.id: (f.page, f.box, f.role, f.question_id) for f in a.fields if not f.deleted}
            changed = {i for i, _ in place(answer).items() - place(before).items()}
            self.layouts.carry(pid, aid, vanished, changed, lambda gone, ids: self._carry(pid, aid, gone, ids))
        return self.changed(pid, answer)

    def _match_template(self, pdf: Path, answer: Answer) -> list[dict] | None:
        """この用紙に合う型があれば、写した枠。"""
        templates = [t.model_dump() for t in self.store.list_templates() if t.page_count == answer.page_count]
        if not templates:
            return None
        boxes = [p.boxes for p in self.detector.pages(pdf, answer.normalized_sha256)]
        for candidate in layout_detect.rank_templates(templates, boxes):
            result = self._apply(candidate, pdf, answer)
            if result["matched"]:
                return result["fields"]
        return None

    def _apply(self, template: dict, pdf: Path, answer: Answer) -> dict:
        return layout_detect.apply_template(template, pdf, cache=self.cache, ocr=self.ocr, doc_key=answer.normalized_sha256)

    @staticmethod
    def _merge(found: list[dict], discard_edits: bool):
        return lambda project, answer: layout_edit.merge_detected(
            find_assignment(project, answer.assignment_id), answer, found, discard_edits)

    def apply_template(self, pid: str, aid: str, revision: int | None, template: SheetTemplate) -> Job:
        def work(_: Project, answer: Answer):
            result = self._apply(template.model_dump(), self.pdf(pid, answer), answer)
            if not result["matched"]:
                raise StudioError("TEMPLATE_NOT_MATCHED", "この型は、この答案の用紙と合いません。", "別の型を選ぶか、枠を検出してください。",
                                  where={"answer_id": aid})
            return self._merge(result["fields"], False)
        return self.layouts.start(pid, aid, revision, "apply_template", work, failed_status=None)

    def create_template(self, data: TemplateCreate) -> SheetTemplate:
        _, answer = self.store.get_answer(data.project_id, data.answer_id)
        pages = self.detector.pages(self.pdf(data.project_id, answer), answer.normalized_sha256)
        boxes, skew = [p.boxes for p in pages], [p.skew_deg for p in pages]
        template = self.store.create_template(data, boxes, skew)
        # 人が置いた枠にも、合わせる目印（いちばん近い印刷の箱）を付ける
        made = layout_detect.make_template(template.name, _dump(answer.fields), boxes, skew, answer.normalized_sha256, template.id)
        return self.store.save_template(SheetTemplate.model_validate(made))

    def update_template(self, tid: str, data: TemplateUpdate) -> SheetTemplate:
        before = self.store.get_template(tid)
        project, answer = self.store.get_answer(data.project_id, data.answer_id)
        pages = self.detector.pages(self.pdf(data.project_id, answer), answer.normalized_sha256)
        size = (answer.page_width_pt, answer.page_height_pt)
        moves = [layout_detect.align_boxes(boxes, p.boxes, size)[0] for boxes, p in zip(before.page_boxes, pages)]
        updated = self.store.update_template(tid, data)     # 確定済みか・枠があるか・ページ数を確かめ、版を上げる
        edited = _dump(f for f in answer.fields if f.id in set(data.field_ids))
        # 答案のずれを戻してから、型の座標で保存する
        moved = layout_detect.update_template(before.model_dump(), edited, [[m.ax, m.bx, m.ay, m.by] for m in moves])
        template = self.store.save_template(SheetTemplate.model_validate({**moved, "version": updated.version}))
        if data.apply_to_unconfirmed:
            for other in project.answers:
                if other.id != answer.id and other.assignment_id == answer.assignment_id \
                        and other.page_count == template.page_count and other.layout_status not in ("confirmed", "detecting"):
                    try:
                        self.apply_template(project.id, other.id, other.revision, template)
                    except StudioError as e:        # その間に編集された答案は飛ばす
                        log.warning("template skipped code=%s", e.code)
        return template

    # ---- 起動・終了

    def start(self) -> None:
        try:
            self.sync_ocr(self.settings().ocr_enabled)
        except StudioError as e:        # 設定が壊れていても起動する（設定の画面で直せる）
            log.error("settings failed code=%s", e.code)
        self.layouts.recover()
        warm_engine_start()

    def close(self) -> None:
        self.hub.close()
        self.builds.close()
        self.layouts.close()
        self.key_drafts.close()


def _dump(models) -> list[dict]:
    return [m.model_dump() for m in models]


# ---------------------------------------------------------------- 要求の共通の部品

async def get_studio(request: Request) -> Studio:
    return request.app.state.studio


async def read_revision(if_match: Annotated[str | None, Header()] = None) -> int | None:
    """`If-Match: "12"`。ない・読めないときは None（保存の側が 428 を返す）。"""
    found = re.fullmatch(r'(?:W/)?"?([0-9]{1,9})"?', (if_match or "").strip())
    return int(found.group(1)) if found else None


S = Annotated[Studio, Depends(get_studio)]
Revision = Annotated[int | None, Depends(read_revision)]


class RenameRequest(Model):
    name: str


class CompletedRequest(Model):
    completed: bool


def _refuse_nulls(patch: Model) -> None:
    if any(getattr(patch, name) is None for name in patch.model_fields_set):
        raise StudioError("VALIDATION_ERROR", "空にできない項目です。", "値を入れてください。")


def page_image(studio: Studio, pdf: Path, page: int, dpi: int, doc_key: str | None = None) -> Response:
    if dpi not in PAGE_DPI:
        raise StudioError("INVALID_DPI", "画像の細かさは 72・144・200 から選んでください。", "画面を読み込み直してください。")
    return Response(studio.cache.png(pdf, page, dpi, doc_key), media_type="image/png")


router = APIRouter(prefix=API)
ANSWER = "/projects/{pid}/answers/{aid}"


# ---------------------------------------------------------------- 全体

@router.get("/health")
def health(studio: S) -> Health:
    problems = []
    try:
        for name in ("得点を出す", "続きのページを組む", "答案のページを組む"):
            scoring.engine_module(name)
        engine_ok = bool(_assets())
    except Exception as e:
        log_failure("engine", e)
        engine_ok = False
    if not engine_ok:
        problems.append("組版の道具を読み込めません。engine フォルダを確かめてください。")
    if studio.ocr.status == "unavailable":
        problems.append("文字の読み取りを使えません。筆跡だけで下線を合わせます。")
    try:
        studio.settings()
    except StudioError as e:
        problems.append(f"{e.message}{e.fix}")
    return Health(status="degraded" if problems else "ok", engine_ok=engine_ok, ocr=studio.ocr.status, problems=problems,
                  unreadable=studio.store.unreadable)


@router.get("/settings")
def get_settings(studio: S) -> Settings:
    return studio.settings()


@router.put("/settings")
def put_settings(studio: S, body: Settings) -> Settings:
    saved = save_settings(body, studio.data_dir)
    studio.sync_ocr(saved.ocr_enabled)
    return saved


def _assets() -> dict[str, Path]:
    """配ってよい部品。ここにある名前だけを返すので、URL からほかのファイルは指せない。"""
    found = {unicodedata.normalize("NFC", p.name): p for p in FONTS_DIR.glob("*.ttf") if p.is_file()}
    return found | {"check-mark.svg": CHECK_MARK}


@router.get("/assets/{filename}")
def get_asset(filename: str) -> Response:
    path = _assets().get(unicodedata.normalize("NFC", filename))
    if path is None or not path.is_file():
        raise not_found("部品")
    return FileResponse(path, media_type="font/ttf" if path.suffix == ".ttf" else "image/svg+xml",
                        headers={"Cache-Control": "public, max-age=86400"})


# ---------------------------------------------------------------- 案件・課題・サンプル

@router.get("/projects")
def list_projects(studio: S) -> list[ProjectSummary]:
    return studio.store.list_projects()


@router.post("/projects", status_code=201)
def create_project(studio: S, body: ProjectCreate) -> Project:
    return studio.store.create(body)


@router.get("/projects/{pid}")
def get_project(studio: S, pid: str) -> Project:
    return studio.store.load(pid)


@router.patch("/projects/{pid}")
def rename_project(studio: S, pid: str, revision: Revision, body: RenameRequest) -> Project:
    return studio.store.rename(pid, revision, body.name)


@router.put("/projects/{pid}/completed")
def set_completed(studio: S, pid: str, body: CompletedRequest) -> Project:
    return studio.store.set_completed(pid, body.completed)


@router.delete("/projects/{pid}", status_code=204)
def delete_project(studio: S, pid: str, confirm: bool = False) -> Response:
    if not confirm:
        raise StudioError("VALIDATION_ERROR", "消す確認がありません。", "確認の画面から、もう一度消してください。")
    answers = studio.store.load(pid).answers
    with studio.builds.stopped(pid, [a.id for a in answers]):
        studio.store.delete(pid)
    studio.forget()
    studio.hub.close(pid)
    return Response(status_code=204)


@router.post("/projects/{pid}/assignments", status_code=201)
def add_assignment(studio: S, pid: str, revision: Revision, body: AssignmentInput) -> Project:
    return studio.store.add_assignment(pid, revision, body)


@router.put("/projects/{pid}/assignments/{asid}")
def replace_assignment(studio: S, pid: str, asid: str, revision: Revision, body: AssignmentInput) -> Project:
    return studio.assignment_changed(studio.store.replace_assignment(pid, revision, asid, body), asid)


@router.patch("/projects/{pid}/assignments/{asid}")
def patch_assignment(studio: S, pid: str, asid: str, revision: Revision, body: AssignmentPatch) -> Project:
    _refuse_nulls(body)
    return studio.assignment_changed(studio.store.patch_assignment(pid, revision, asid, body), asid)


@router.post("/projects/{pid}/assignments/{asid}/answer-key-pdf")
def upload_answer_key(studio: S, pid: str, asid: str, revision: Revision, file: Annotated[UploadFile, File()]) -> Project:
    return studio.store.set_answer_key(pid, revision, asid, file.filename or "", file.file.read(MAX_PDF_BYTES + 1))


@router.delete("/projects/{pid}/assignments/{asid}/answer-key-pdf")
def delete_answer_key(studio: S, pid: str, asid: str, revision: Revision) -> Project:
    project = studio.store.remove_answer_key(pid, revision, asid)
    studio.cache.clear()
    return project


@router.get("/projects/{pid}/assignments/{asid}/answer-key-pages/{n}")
def get_answer_key_page(studio: S, pid: str, asid: str, n: int, dpi: int = 144) -> Response:
    if find_assignment(studio.store.load(pid), asid).answer_key_pdf is None:
        raise not_found("解答解説")
    return page_image(studio, studio.store.answer_key_pdf(pid, asid), n, dpi)


@router.get("/projects/{pid}/assignments/{asid}/answer-key-places")
def get_answer_key_places(studio: S, pid: str, asid: str) -> dict[str, KeyPlace]:
    """設問ごとの、解答解説での場所。分からない設問は入れない。"""
    assignment = find_assignment(studio.store.load(pid), asid)
    if assignment.answer_key_pdf is None:
        raise not_found("解答解説")
    try:
        return key_places(studio.store.answer_key_pdf(pid, asid), [q.id for q in assignment.questions])
    except (RuntimeError, ValueError):      # 目安なので、読めない PDF でも画面は止めない
        return {}


@router.post("/read-sheet")
def read_sheet(studio: S, file: Annotated[UploadFile, File()], ticket: str = "") -> dict[str, Any]:
    """課題を作る前に、答案の用紙から講座名・設問番号・配点を読む。何も保存しない。ticket は、進みを尋ねる時の合い札。"""
    normalized = inspect_pdf(file.file.read(MAX_PDF_BYTES + 1))[0]
    if not studio.ocr.enabled:
        return {"title": "", "questions": []}
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / f"{uuid.uuid4().hex}.pdf"
        path.write_bytes(normalized)
        key = sha256(normalized)        # 答案を足した後の枠探しで、描いたページと見た線をそのまま使う
        if not ticket:
            return studio.detector.read_sheet(path, doc_key=key)
        try:
            return studio.detector.read_sheet(path, lambda done, total: studio.sheet_reads.__setitem__(ticket, (done, total)), key)
        finally:
            studio.sheet_reads.pop(ticket, None)


@router.get("/read-sheet/progress")
def read_sheet_progress(studio: S, ticket: str) -> dict[str, Any]:
    """読み取りの本当の進み。まだ始まっていない・終わった時は null。"""
    done, total = studio.sheet_reads.get(ticket, (None, None))
    return {"done": done, "total": total}


@router.post("/check-pdf")
def check_pdf(file: Annotated[UploadFile, File()], answer_sheet: bool = True) -> dict[str, PdfKind]:
    """受け取れる PDF かを、課題を作る前に確かめる。だめなら、答案を受け取る時と同じ理由で断る。答案か解答解説かも返す。何も保存しない。"""
    data = file.file.read(MAX_PDF_BYTES + 1)
    inspect_pdf(data, answer_sheet=answer_sheet)
    return {"kind": pdf_kind(data)}


@router.post("/answer-key-drafts", status_code=201)
def add_key_draft(studio: S, file: Annotated[UploadFile, File()]) -> dict[str, Any]:
    """課題を作る画面で、解答解説を横に出すために預かる。案件には入らない。"""
    key, pages = studio.key_drafts.add(file.file.read(MAX_PDF_BYTES + 1))
    return {"id": key, "page_count": pages}


@router.get("/answer-key-drafts/{key}/pages/{n}")
def get_key_draft_page(studio: S, key: str, n: int, dpi: int = 144) -> Response:
    return page_image(studio, studio.key_drafts.pdf(key), n, dpi)


@router.get("/answer-key-drafts/{key}/places")
def get_key_draft_places(studio: S, key: str, q: Annotated[list[str], Query()]) -> dict[str, KeyPlace]:
    try:
        return key_places(studio.key_drafts.pdf(key), q)
    except (RuntimeError, ValueError):
        return {}


@router.get("/samples")
def list_samples(studio: S) -> list[SampleInfo]:
    return sample_importer.list_samples(studio.samples_dir)


@router.post("/samples/{sample_id}/import", status_code=201)
def import_sample(studio: S, sample_id: str, body: SampleImportRequest) -> Project:
    return sample_importer.import_sample(studio.store, sample_id, body.writing_style, studio.samples_dir)


# ---------------------------------------------------------------- 答案

@router.post("/projects/{pid}/answers", status_code=201)
def upload_answers(studio: S, pid: str, assignment_id: Annotated[str, Form()], files: Annotated[list[UploadFile], File()]) -> list[Answer]:
    # 上限より1バイトだけ多く読めば、大きすぎることは分かる
    added = studio.store.add_answers(pid, assignment_id, [(f.filename or "", f.file.read(MAX_PDF_BYTES + 1)) for f in files])
    for answer in added:
        studio.detect(pid, answer.id, answer.revision, "auto", False)
    project = studio.store.load(pid)
    return [find_answer(project, a.id) for a in added]


@router.get(ANSWER)
def get_answer(studio: S, pid: str, aid: str) -> AnswerEnvelope:
    return studio.envelope(pid, aid)


@router.patch(ANSWER)
def patch_answer(studio: S, pid: str, aid: str, revision: Revision, body: AnswerPatch) -> AnswerEnvelope:
    _refuse_nulls(body)

    def change(_: Project, answer: Answer) -> None:
        for name in body.model_fields_set:
            setattr(answer, name, getattr(body, name))
    return studio.change(pid, aid, revision, change)


@router.delete(ANSWER, status_code=204)
def delete_answer(studio: S, pid: str, aid: str, revision: Revision) -> Response:
    studio.store.get_answer(pid, aid)
    with studio.builds.stopped(pid, [aid]):
        studio.store.delete_answer(pid, aid, revision)
    studio.forget()
    return Response(status_code=204)


@router.post(ANSWER + "/undo")
def undo(studio: S, pid: str, aid: str, revision: Revision) -> AnswerEnvelope:
    return studio.change_layout(pid, aid, lambda: studio.store.undo(pid, aid, revision))


@router.post(ANSWER + "/redo")
def redo(studio: S, pid: str, aid: str, revision: Revision) -> AnswerEnvelope:
    return studio.change_layout(pid, aid, lambda: studio.store.redo(pid, aid, revision))


@router.get(ANSWER + "/pages/{n}.png")
def get_page(studio: S, pid: str, aid: str, n: int, dpi: int = 144) -> Response:
    _, answer = studio.store.get_answer(pid, aid)
    return page_image(studio, studio.pdf(pid, answer), n, dpi, answer.normalized_sha256)


# ---------------------------------------------------------------- 枠・行・用紙の型

@router.post(ANSWER + "/layout/detect", status_code=202)
def detect_layout(studio: S, pid: str, aid: str, revision: Revision, body: DetectRequest) -> Job:
    return studio.detect(pid, aid, revision, body.template, body.discard_edits)


@router.patch(ANSWER + "/layout")
def patch_layout(studio: S, pid: str, aid: str, revision: Revision, body: LayoutPatch) -> AnswerEnvelope:
    def change(project: Project, answer: Answer) -> None:
        pages = layout_edit.Pages(studio.cache, studio.pdf(pid, answer), answer)
        layout_edit.apply_edits(find_assignment(project, answer.assignment_id), answer, body.edits, pages)
    return studio.change_layout(pid, aid, lambda: studio.store.update_answer(pid, aid, revision, change))


@router.post(ANSWER + "/layout/confirm")
def confirm_layout(studio: S, pid: str, aid: str, revision: Revision, body: LayoutConfirm) -> AnswerEnvelope:
    return studio.change_layout(pid, aid, lambda: studio.store.update_answer(pid, aid, revision, lambda project, answer: layout_edit.confirm(
        find_assignment(project, answer.assignment_id), answer, body.field_ids, studio.settings())))


@router.post(ANSWER + "/layout/discard-field")
def discard_field(studio: S, pid: str, aid: str, revision: Revision, body: FieldDiscard) -> AnswerEnvelope:
    """枠の外をなぞって足した枠を、指摘を書かずにやめた。ほかの答案へ写した枠も、指摘が付いていなければ一緒に消える。"""
    return studio.change_layout(pid, aid, lambda: studio.store.update_answer(
        pid, aid, revision, lambda _, answer: layout_edit.discard_created(answer, body.field_id)))


@router.put(ANSWER + "/transcript")
def put_transcript(studio: S, pid: str, aid: str, revision: Revision, body: TranscriptInput) -> AnswerEnvelope:
    def change(_: Project, answer: Answer) -> None:
        layout_edit.put_transcript(answer, body)
        studio.number_letters(pid, answer)
    return studio.change(pid, aid, revision, change)


@router.post(ANSWER + "/layout/apply-template", status_code=202)
def apply_template(studio: S, pid: str, aid: str, revision: Revision, body: ApplyTemplateRequest) -> Job:
    return studio.apply_template(pid, aid, revision, studio.store.get_template(body.template_id))


@router.get("/projects/{pid}/jobs/{job_id}")
def get_job(studio: S, pid: str, job_id: str) -> Job:
    return studio.layouts.get(pid, job_id)


@router.get("/templates")
def list_templates(studio: S) -> list[SheetTemplate]:
    return studio.store.list_templates()


@router.post("/templates", status_code=201)
def create_template(studio: S, body: TemplateCreate) -> SheetTemplate:
    return studio.create_template(body)


@router.post("/templates/{tid}/update")
def update_template(studio: S, tid: str, body: TemplateUpdate) -> SheetTemplate:
    return studio.update_template(tid, body)


@router.delete("/templates/{tid}", status_code=204)
def delete_template(studio: S, tid: str) -> Response:
    studio.store.delete_template(tid)
    return Response(status_code=204)


# ---------------------------------------------------------------- スナップ・指摘・採点・文

@router.get(ANSWER + "/units")
def get_units(studio: S, pid: str, aid: str, page: Annotated[int, Query()]) -> PageUnits:
    _, answer = studio.store.get_answer(pid, aid)
    return studio.snapper.page_units(studio.pdf(pid, answer), page, _dump(answer.fields), doc_key=answer.normalized_sha256)


@router.get(ANSWER + "/reading")
def read_question(studio: S, pid: str, aid: str, question_id: str) -> list[ReadLine]:
    """その設問の手書きを英文として読んだ下書き。保存はしない。"""
    _, answer = studio.store.get_answer(pid, aid)
    fields = _dump(answer.fields)
    return [ReadLine(**line) for f in fields
            if f["question_id"] == question_id and f["role"] == "answer" and not f["deleted"]
            for line in studio.snapper.read_field(studio.pdf(pid, answer), f, fields, doc_key=answer.normalized_sha256)]


@router.post(ANSWER + "/snap")
def snap(studio: S, pid: str, aid: str, body: SnapRequest) -> SnapResponse:
    _, answer = studio.store.get_answer(pid, aid)
    return studio.snapper.snap(studio.pdf(pid, answer), body.page, body.rect, _dump(answer.fields), start=body.start, end=body.end,
                               unit=body.unit, field_id=body.field_id, issues=_dump(answer.issues), doc_key=answer.normalized_sha256)


@router.post(ANSWER + "/snap/create-field", status_code=201)
def snap_create_field(studio: S, pid: str, aid: str, revision: Revision, body: SnapCreateRequest) -> SnapCreateResponse:
    """枠の外をなぞったとき。その設問の解答欄をその場で足して、続けてスナップする。"""
    made: list[str] = []

    def change(project: Project, answer: Answer) -> None:
        pages = layout_edit.Pages(studio.cache, studio.pdf(pid, answer), answer)
        made.append(layout_edit.create_around(find_assignment(project, answer.assignment_id), answer, body, pages).id)
    envelope = studio.change_layout(pid, aid, lambda: studio.store.update_answer(pid, aid, revision, change))
    answer, [field_id] = envelope.answer, made
    found = studio.snapper.snap(studio.pdf(pid, answer), body.page, body.rect, _dump(answer.fields), start=body.start, end=body.end,
                                unit=body.unit, field_id=field_id, issues=_dump(answer.issues), doc_key=answer.normalized_sha256)
    return SnapCreateResponse(envelope=envelope, field_id=field_id, snap=found)


@router.post(ANSWER + "/snap/adjust")
def snap_adjust(studio: S, pid: str, aid: str, body: SnapAdjustRequest) -> SnapResponse:
    _, answer = studio.store.get_answer(pid, aid)
    field = next((f for f in scoring.answer_fields(answer) if f.id == body.field_id), None)
    if not body.spans or (field is not None and any(not 0 <= s.line < len(field.rows) for s in body.spans)):
        raise StudioError("VALIDATION_ERROR", "下線の範囲が正しくありません。", "範囲を選び直してください。", where={"answer_id": aid})
    return studio.snapper.adjust(studio.pdf(pid, answer), body.field_id, _dump(body.spans), _dump(answer.fields),
                                 snap_to_ink=body.snap_to_ink, issues=_dump(answer.issues), doc_key=answer.normalized_sha256)


@router.post(ANSWER + "/snap/letters")
def snap_letters(studio: S, pid: str, aid: str, body: SnapLettersRequest) -> Target:
    """続きのページの打った文をなぞって、指摘の下線を決め直す。"""
    _, answer = studio.store.get_answer(pid, aid)
    before = scoring.find_issue(answer, body.issue_id).target
    field = next((f for f in scoring.answer_fields(answer) if f.id == body.field_id), None)
    if field is None or not body.spans or any(
            not (0 <= s.line < len(field.rows) and 0 <= s.chars[0] < s.chars[1] <= len(field.rows[s.line].text or "")) for s in body.spans):
        raise StudioError("VALIDATION_ERROR", "下線の範囲が正しくありません。", "範囲を選び直してください。", where={"answer_id": aid, "issue_id": body.issue_id})
    old = _dump(before.spans) if before.field_id == field.id else []
    spans = studio.snapper.under_letters(studio.pdf(pid, answer), _dump([field])[0], _dump(body.spans), old, _dump(answer.fields),
                                         doc_key=answer.normalized_sha256)
    return Target(field_id=field.id, type="spans", mark="underline", spans=spans, text="", text_source=None)


@router.post(ANSWER + "/issues", status_code=201)
def create_issue(studio: S, pid: str, aid: str, revision: Revision, body: IssueCreate, response: Response) -> AnswerEnvelope:
    try:
        uuid.UUID(body.id)
    except ValueError:
        raise StudioError("VALIDATION_ERROR", "指摘の番号が正しくありません。", "画面を読み込み直してください。") from None

    def change(project: Project, answer: Answer) -> None:
        target = studio.complete_target(pid, answer, body.target)
        assignment = find_assignment(project, answer.assignment_id)
        issue = scoring.add_issue(assignment, answer, body.model_copy(update={"target": target}))
        if body.section_id is not None:
            scoring.remember_section(assignment, answer, issue)
        studio.number_letters(pid, answer)

    with studio.store.lock(pid):        # 二重に押しても、2つ目は「作成済み」になる
        _, answer = studio.store.get_answer(pid, aid)
        if any(i.id == body.id for i in answer.issues):
            response.status_code = 200
            return studio.envelope(pid, aid)
        return studio.change(pid, aid, revision, change)


@router.patch(ANSWER + "/issues/{iid}")
def patch_issue(studio: S, pid: str, aid: str, iid: str, revision: Revision, body: IssuePatch) -> AnswerEnvelope:
    def change(project: Project, answer: Answer) -> None:
        scoring.find_issue(answer, iid)
        patch = body
        if body.target is not None:
            patch = body.model_copy(update={"target": studio.complete_target(pid, answer, body.target)})
        assignment = find_assignment(project, answer.assignment_id)
        issue = scoring.patch_issue(assignment, answer, iid, patch)
        if body.section_id is not None and "item_id" not in body.model_fields_set:      # 項目を外したときの区分は、画面が仮に入れた物
            scoring.remember_section(assignment, answer, issue)
        if body.target is not None:
            studio.number_letters(pid, answer)
    return studio.change(pid, aid, revision, change)


@router.delete(ANSWER + "/issues/{iid}")
def delete_issue(studio: S, pid: str, aid: str, iid: str, revision: Revision) -> AnswerEnvelope:
    return studio.change(pid, aid, revision, lambda _, answer: scoring.remove_issue(answer, iid))


@router.put(ANSWER + "/judgements")
def put_judgements(studio: S, pid: str, aid: str, revision: Revision, body: JudgementsPut) -> AnswerEnvelope:
    return studio.change(pid, aid, revision, lambda project, answer: scoring.put_judgements(
        find_assignment(project, answer.assignment_id), answer, body.judgements))


@router.put(ANSWER + "/correct")
def put_correct(studio: S, pid: str, aid: str, revision: Revision, body: CorrectPut) -> AnswerEnvelope:
    """減点の設問の「正しい」（○）。"""
    if body.carried:
        return studio.changed(pid, studio.store.carry_correct(pid, aid, body.question_ids))
    return studio.change(pid, aid, revision, lambda project, answer: scoring.put_correct(
        find_assignment(project, answer.assignment_id), answer, body.question_ids, body.on))


@router.put(ANSWER + "/comments")
def put_comments(studio: S, pid: str, aid: str, revision: Revision, body: CommentsPut) -> AnswerEnvelope:
    def change(_: Project, answer: Answer) -> None:
        sent = {c.question_id: c for c in body.comments}
        if not sent.keys() <= {c.question_id for c in answer.comments}:
            raise StudioError("VALIDATION_ERROR", "設問が見つかりません。", "設問を選び直してください。", where={"answer_id": aid})
        if any(not c.title.strip() for c in body.comments):
            raise StudioError("VALIDATION_ERROR", "短評の題が空です。", "題を入れてください。", where={"answer_id": aid})
        answer.comments = [QuestionComment(**sent[c.question_id].model_dump(), legacy=c.legacy) if c.question_id in sent else c
                           for c in answer.comments]
    return studio.change(pid, aid, revision, change)


@router.put(ANSWER + "/overall")
def put_overall(studio: S, pid: str, aid: str, revision: Revision, body: OverallComment) -> AnswerEnvelope:
    return studio.change(pid, aid, revision, lambda _, answer: setattr(answer, "overall", body))


@router.put(ANSWER + "/nudge")
def put_nudge(studio: S, pid: str, aid: str, revision: Revision, body: Nudge) -> AnswerEnvelope:
    """紙の上でつかんで動かした赤入れの場所。ずれが 0 なら、道具が決めた場所へ戻す。"""
    def change(project: Project, answer: Answer) -> None:
        known = {i.id for i in answer.issues} if body.kind == "mark" else {q.id for q in find_assignment(project, answer.assignment_id).questions}
        if body.id not in known:
            raise StudioError("VALIDATION_ERROR", "動かした赤入れが見つかりません。", "画面を読み込み直してください。", where={"answer_id": aid})
        if max(abs(body.dx), abs(body.dy)) > max(answer.page_width_pt, answer.page_height_pt):
            raise StudioError("VALIDATION_ERROR", "紙の外へは動かせません。", "紙の中へ動かしてください。", where={"answer_id": aid})
        answer.nudges = [n for n in answer.nudges if (n.kind, n.id) != (body.kind, body.id)] + ([body] if body.dx or body.dy else [])
    return studio.change(pid, aid, revision, change)


@router.post(ANSWER + "/overall/measure")
def overall_measure(studio: S, pid: str, aid: str, body: OverallComment) -> OverallMeasure:
    _, answer = studio.store.get_answer(pid, aid)
    return measure_overall(answer, body, studio.settings().return_form)


@router.get(ANSWER + "/score")
def get_score(studio: S, pid: str, aid: str) -> Score:
    project, answer = studio.store.get_answer(pid, aid)
    return scoring.score_answer(find_assignment(project, answer.assignment_id), answer)


# ---------------------------------------------------------------- 本組版・書き出し・通知

@router.post(ANSWER + "/builds", status_code=202)
def request_build(studio: S, pid: str, aid: str, response: Response) -> Build:
    build = studio.builds.request(pid, aid)
    if build.status == "succeeded":
        response.status_code = 200
    return build


@router.get(ANSWER + "/builds/latest")
def latest_build(studio: S, pid: str, aid: str) -> BuildState:
    return studio.builds.state(pid, aid)


@router.get(ANSWER + "/builds/{bid}")
def get_build(studio: S, pid: str, aid: str, bid: str) -> Build:
    return studio.builds.get(pid, aid, bid)


@router.get(ANSWER + "/builds/{bid}/return.pdf")
def get_return_pdf(studio: S, pid: str, aid: str, bid: str) -> Response:
    path = studio.builds.pdf(pid, aid, bid)
    project, _ = studio.store.get_answer(pid, aid)
    return FileResponse(path, media_type="application/pdf", filename=preview_name(file_names(project)[aid]), content_disposition_type="inline")


@router.get(ANSWER + "/builds/{bid}/ink")
def get_build_ink(studio: S, pid: str, aid: str, bid: str) -> Response:
    """答案の紙に重ねる赤入れ。画面は、返却PDF を開かなくても仕上がりをそのまま見せる。"""
    return FileResponse(studio.builds.ink(pid, aid, bid), media_type="application/json")


@router.get(ANSWER + "/builds/{bid}/pages/{n}.png")
def get_build_page(studio: S, pid: str, aid: str, bid: str, n: int, dpi: int = 144) -> Response:
    return page_image(studio, studio.builds.pdf(pid, aid, bid), n, dpi)


@router.post("/projects/{pid}/exports", status_code=202)
def create_export(studio: S, pid: str, body: ExportRequest) -> ExportJob:
    return studio.builds.export(pid, body)


@router.get("/projects/{pid}/exports/{eid}")
def get_export(studio: S, pid: str, eid: str) -> ExportJob:
    return studio.builds.get_export(pid, eid)


@router.get("/projects/{pid}/exports/{eid}/download")
def download_export(studio: S, pid: str, eid: str) -> Response:
    path = studio.builds.export_file(pid, eid)
    return FileResponse(path, filename=path.name, media_type="application/zip" if path.suffix == ".zip" else "application/pdf")


@router.get("/projects/{pid}/events")
async def events(studio: S, pid: str) -> StreamingResponse:
    await anyio.to_thread.run_sync(studio.store.load, pid)      # ない案件は 404

    async def stream():
        with studio.hub.subscribe(pid) as queue:
            yield ": connected\n\n"
            while True:
                try:
                    data = await asyncio.wait_for(queue.get(), SSE_KEEPALIVE)
                except TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                if data is None:
                    return
                yield f"data: {data}\n\n"
    return StreamingResponse(stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})


@router.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
def unknown_api(path: str) -> Response:
    raise not_found("API")


# ---------------------------------------------------------------- 画面（frontend/dist）

pages_router = APIRouter()


@pages_router.get("/{path:path}", include_in_schema=False)
def serve_page(studio: S, path: str) -> Response:
    """`frontend/dist` のファイル。ない道は画面（index.html）へ任せる。"""
    root = studio.dist_dir.resolve()
    index = root / "index.html"
    if path == "api" or path.startswith("api/") or not index.is_file():
        raise not_found("ページ")
    try:
        target = (root / path).resolve()
        if target.is_relative_to(root) and target.is_file():
            # assets/ の名前には中身の印が入っているので、長く覚えさせてよい
            fixed = path.startswith("assets/")
            return FileResponse(target, headers={"Cache-Control": "public, max-age=31536000, immutable" if fixed else "no-cache"})
    except (OSError, ValueError):       # 長すぎる名前・NUL の入った名前
        raise not_found("ページ") from None
    if path.startswith("assets/"):
        raise not_found("部品")           # 古い画面が、なくなった部品を HTML として読まないように
    return FileResponse(index, headers={"Cache-Control": "no-cache"})


# ---------------------------------------------------------------- 誤りと入口の検査

def error_response(error: StudioError) -> JSONResponse:
    return JSONResponse(error.to_api_error().model_dump(), status_code=error.status, headers=PRIVATE)


async def on_studio_error(_: Request, error: StudioError) -> JSONResponse:
    if error.status >= 500:
        log.error("request failed code=%s", error.code)
    return error_response(error)


async def on_validation_error(_: Request, __: RequestValidationError) -> JSONResponse:
    # 検証の文には送られた中身が入るので、返さない
    return error_response(StudioError("VALIDATION_ERROR", "送られた内容の形が正しくありません。", "画面を読み込み直して、もう一度試してください。"))


async def on_http_error(_: Request, error: HTTPException) -> JSONResponse:
    if error.status_code == 404:
        return error_response(not_found("ページ"))
    return error_response(StudioError(f"HTTP_{error.status_code}", "操作を受け付けられませんでした。", "画面を読み込み直してください。",
                                      status=error.status_code))


async def on_render_error(_: Request, error: PageRenderError) -> JSONResponse:
    status = {"PAGE_NOT_FOUND": 404, "PDF_NOT_FOUND": 404, "INVALID_DPI": 422}.get(error.code, 500)
    code = "NOT_FOUND" if status == 404 else error.code
    return error_response(StudioError(code, f"{error}。", "画面を読み込み直してください。", status=status))


class Gate:
    """入口の検査（`Host`・`Origin`・専用ヘッダー）と、残すヘッダー。想定外の例外は、文を残さず 500 にする。"""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]}
        name, value = CLIENT_HEADER
        if headers.get("host") not in HOSTS or headers.get("origin", next(iter(ORIGINS))) not in ORIGINS \
                or (scope["method"] not in ("GET", "HEAD", "OPTIONS") and headers.get(name) != value):
            refusal = StudioError("FORBIDDEN_ORIGIN", "この画面からは操作できません。", f"http://{HOST}:{PORT} を開き直してください。", status=403)
            await error_response(refusal)(scope, receive, send)
            return
        started = False

        async def send_checked(message: dict[str, Any]) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                sent = message.setdefault("headers", [])
                if not any(k.lower() == b"cache-control" for k, _ in sent):
                    sent.append((b"cache-control", PRIVATE["Cache-Control"].encode()))
                sent.append((b"x-content-type-options", b"nosniff"))
            await send(message)

        try:
            await self.app(scope, receive, send_checked)
        except Exception as e:
            log_failure("request", e)
            if not started:
                await error_response(crashed("INTERNAL_ERROR", "サーバーで問題が起きました。"))(scope, receive, send)


# ---------------------------------------------------------------- アプリ

def create_app(data_dir: Path | None = None, samples_dir: Path | None = None, dist_dir: Path | None = None) -> FastAPI:
    studio = Studio(data_dir or DATA_DIR, samples_dir, dist_dir or ROOT / "frontend" / "dist")

    async def watch_memory() -> None:
        while True:
            await asyncio.sleep(MEMORY_CHECK)
            await anyio.to_thread.run_sync(studio.cache.trim_for_memory)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        logging.getLogger("uvicorn.access").disabled = True     # URL を残さない
        await anyio.to_thread.run_sync(studio.start)
        watcher = asyncio.create_task(watch_memory())
        try:
            yield
        finally:
            watcher.cancel()
            await anyio.to_thread.run_sync(studio.close)

    # 説明の画面（/docs）は外の CDN から部品を読むので出さない
    # telemetry は、環境変数だけで例外の文や入力値を外へ送れてしまうので、全部切る
    app = FastAPI(title="Tensaku Studio", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None,
                  telemetry={"tracing": False, "metrics": False, "logs": False, "operation_spans": False, "auto_configure": False})
    app.state.studio = studio
    app.include_router(router)
    app.include_router(pages_router)
    app.add_exception_handler(StudioError, on_studio_error)
    app.add_exception_handler(RequestValidationError, on_validation_error)
    app.add_exception_handler(HTTPException, on_http_error)
    app.add_exception_handler(PageRenderError, on_render_error)
    app.add_middleware(Gate)
    app.add_middleware(CORSMiddleware, allow_origins=DEV_ORIGINS, allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                       allow_headers=["Content-Type", "If-Match", "X-Tensaku-Client"], expose_headers=["Content-Disposition"])
    return app


app = create_app()


def main() -> None:
    import uvicorn

    class Server(uvicorn.Server):
        def handle_exit(self, sig, frame) -> None:
            app.state.studio.hub.close()        # 開いたままの SSE を先に閉じる。残っていると終われない
            super().handle_exit(sig, frame)

    Server(uvicorn.Config(app, host=HOST, port=PORT, access_log=False, timeout_graceful_shutdown=5)).run()


if __name__ == "__main__":
    main()
