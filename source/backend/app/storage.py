"""`data/workspaces/<案件ID>/` の管理。編集状態の正本は `project.json` だけ。

答案の変更は必ず `update_answer()` を通す。版の照合（409）・履歴・原子的な差し替えをそこでまとめて行う。
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import threading
import uuid
from collections.abc import Callable
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import pymupdf
from pydantic import ValidationError

from . import StudioError
from .models import (
    Answer, AnswerKeyPdf, Assignment, AssignmentInput, AssignmentPatch, Box, ExportRecord, Field, OverallComment, Project, ProjectCreate,
    ProjectSummary, Question, QuestionComment, RubricItem, Section, SheetTemplate, Student, TemplateCreate,
    TemplateField, TemplateUpdate,
)
from .scoring import refit_issues
from .settings import DATA_DIR, PDF_LOCK, atomic_write, private_dir

HISTORY_LIMIT = 50
MAX_PDF_BYTES = 50 * 1024 * 1024
MAX_PDF_PAGES = 40
MAX_KEY_PAGES = 100         # 解答解説は答案より長いことがある
A4 = (595.0, 842.0)
A4_TOLERANCE = 5.0
_ANSWER_ID = re.compile(r"a\d{2,}")

pymupdf.TOOLS.mupdf_display_errors(False)      # MuPDF の文にファイルの中身が混ざることがある


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def not_found(what: str) -> StudioError:
    return StudioError("NOT_FOUND", f"{what}が見つかりません。", "一覧に戻って開き直してください。", status=404)


def _check_uuid(value: str, what: str) -> str:
    """フォルダの名前に使う前に、UUID だけを通す。"""
    try:
        if str(uuid.UUID(value)) == value:
            return value
    except (ValueError, AttributeError, TypeError):
        pass
    raise not_found(what)


def _check_revision(expected: int | None, current: int, answer_id: str | None = None) -> None:
    if expected is None:
        raise StudioError("REVISION_REQUIRED", "版の番号がありません。", "画面を読み込み直してください。", status=428)
    if expected != current:
        raise StudioError("REVISION_CONFLICT", "ほかの画面で先に変更されています。", "最新の内容を読み込んでから、もう一度保存してください。",
                          status=409, where={"answer_id": answer_id} if answer_id else None, current_revision=current)


# ---------------------------------------------------------------- 既定値

def legacy_course(course: str) -> str:
    """課題IDに入れる講座の略。ファイル名にも使うので、記号と `_` を落とす。"""
    return re.sub(r"[^\w]|_", "", course)[:20] or "講座"


def build_assignment(data: AssignmentInput, old: Assignment | None = None) -> Assignment:
    """入力を課題にする。`old` があれば、変わらない所の控え（legacy）を引き継ぐ。"""
    seen: set[str] = set()

    def unique(value: str, what: str) -> str:
        if not value.strip() or value in seen:
            raise StudioError("VALIDATION_ERROR", f"{what}の番号が空か、重なっています。", "番号を直してください。")
        seen.add(value)
        return value

    old_questions = {q.id: q for q in old.questions} if old else {}
    questions = []
    for q in data.questions:
        unique(q.id, "設問")
        if "/" in q.id or "-追" in q.id or "-無" in q.id:
            raise StudioError("VALIDATION_ERROR", "設問の番号に「/」「-追」「-無」は使えません。", "番号を直してください。",
                              where={"question_id": q.id})
        before = old_questions.get(q.id)
        section_legacy = {s.id: s.legacy for s in before.sections} if before else {}
        item_legacy = {i.id: i.legacy for i in before.items} if before else {}
        section_ids = [s.id for s in q.sections]
        if len(set(section_ids)) != len(section_ids) or any(i.section_id not in section_ids for i in q.items if q.sections) \
                or any(i.section_id for i in q.items if not q.sections):
            raise StudioError("VALIDATION_ERROR", "項目の区分が正しくありません。", "区分を選び直してください。", where={"question_id": q.id})
        if q.max_points < 1 or any(i.points < 1 for i in q.items) or any(s.max_points < 1 for s in q.sections) \
                or (q.deduction_cap is not None and not 1 <= q.deduction_cap <= q.max_points):
            raise StudioError("VALIDATION_ERROR", "配点は 1 以上にしてください。", "配点を直してください。", where={"question_id": q.id})
        questions.append(Question(
            id=q.id, title=q.title, max_points=q.max_points, method=q.method, question_type=q.question_type, prompt=q.prompt,
            model_answer=q.model_answer, deduction_cap=q.deduction_cap,
            sections=[Section(id=s.id, name=s.name, max_points=s.max_points, legacy=section_legacy.get(s.id, {})) for s in q.sections],
            items=[RubricItem(id=unique(i.id, "項目"), label=i.label, points=i.points, section_id=i.section_id,
                              legacy=item_legacy.get(i.id, {})) for i in q.items],
            legacy=before.legacy if before else {}))
    sections = {(q.id, s.id) for q in questions for s in q.sections}
    return Assignment(id=old.id if old else str(uuid.uuid4()), legacy_id=f"英語_{legacy_course(data.course)}_{data.round:02d}",
                      subject="英語", course=data.course, round=data.round, max_points=sum(q.max_points for q in questions),
                      template_id=old.template_id if old else None, questions=questions, legacy=old.legacy if old else {},
                      answer_key_pdf=old.answer_key_pdf if old else None,
                      field_section_defaults=[s for s in old.field_section_defaults if (s.question_id, s.section_id) in sections] if old else [])


def _question_input(q: Question) -> dict:
    """保存してある設問を、入力（`QuestionInput`）の形に戻す。"""
    return q.model_dump(exclude={"legacy": True, "sections": {"__all__": {"legacy"}}, "items": {"__all__": {"legacy"}}})


def default_comments(assignment: Assignment, existing: list[QuestionComment] = ()) -> list[QuestionComment]:
    """課題の全設問ぶんの短評を、設問の順に1つずつ。"""
    kept = {c.question_id: c for c in existing}
    return [kept.get(q.id) or QuestionComment(question_id=q.id, title=q.title.strip() or q.id, body="", legacy={})
            for q in assignment.questions]


# ---------------------------------------------------------------- PDF の受け取り

def inspect_pdf(data: bytes, *, answer_sheet: bool = True) -> tuple[bytes, int, float, float]:
    """受け取れる PDF かを調べ、回転をならした写し・ページ数・大きさを返す。

    `answer_sheet=False` は解答解説など、見るだけの PDF。返却PDF に組まないので、用紙の大きさと向きを問わない。
    """
    page_limit = MAX_PDF_PAGES if answer_sheet else MAX_KEY_PAGES
    if len(data) > MAX_PDF_BYTES:
        raise StudioError("PDF_TOO_LARGE", "PDF が大きすぎます（50MB まで）。", "ファイルを分けるか、軽くしてください。")
    invalid = StudioError("PDF_INVALID", "PDF として読めません。", "ファイルを確かめて、もう一度入れてください。")
    if not data.startswith(b"%PDF-"):
        raise invalid
    with PDF_LOCK:
        try:
            doc = pymupdf.open(stream=data, filetype="pdf")
        except Exception:
            raise invalid from None
        with doc:
            if doc.needs_pass or doc.is_encrypted:
                raise StudioError("PDF_ENCRYPTED", "パスワードの付いた PDF は使えません。", "パスワードを外してから入れてください。")
            if doc.page_count < 1:
                raise invalid
            if doc.page_count > page_limit:
                raise StudioError("PDF_TOO_LARGE", f"ページが多すぎます（{page_limit}ページまで）。",
                                  "答案ごとに分けてください。" if answer_sheet else "この課題のページだけにしてください。")
            try:
                sizes = [(p.rect.width, p.rect.height) for p in doc]
                rotated = any(p.rotation for p in doc)
            except Exception:
                raise invalid from None
            if answer_sheet and any(abs(w - A4[0]) > A4_TOLERANCE or abs(h - A4[1]) > A4_TOLERANCE for w, h in sizes):
                raise StudioError("PDF_NOT_A4_PORTRAIT", "A4 縦でないページがあります。", "A4 縦で取り込み直してください。")
            normalized = data
            if rotated:
                for page in doc:
                    if page.rotation:
                        page.remove_rotation()      # 見た目を変えずに回転の印だけを外す
                normalized = doc.tobytes(garbage=3, deflate=True)
            return normalized, len(sizes), sizes[0][0], sizes[0][1]


# ---------------------------------------------------------------- 保管庫

class Store:
    """案件と用紙の型の保管庫。1プロセスで使う前提で、案件ごとに鍵を1つ持つ。"""

    def __init__(self, data_dir: Path | None = None):
        self.data_dir = Path(data_dir) if data_dir else DATA_DIR
        self.workspaces = private_dir(self.data_dir / "workspaces")
        self.templates = private_dir(self.data_dir / "templates")
        self._locks: dict[str, threading.RLock] = {}
        self._guard = threading.Lock()

    @contextmanager
    def lock(self, project_id: str):
        with self._guard:
            lock = self._locks.setdefault(project_id, threading.RLock())
        with lock:
            yield

    # ---- 置き場所

    def project_dir(self, project_id: str) -> Path:
        return self.workspaces / _check_uuid(project_id, "案件")

    def _answer_path(self, project_id: str, folder: str, answer_id: str, suffix: str = "") -> Path:
        if not _ANSWER_ID.fullmatch(answer_id):
            raise not_found("答案")
        return self.project_dir(project_id) / folder / f"{answer_id}{suffix}"

    def source_pdf(self, project_id: str, answer_id: str) -> Path:
        return self._answer_path(project_id, "source", answer_id, ".pdf")

    def normalized_pdf(self, project_id: str, answer_id: str) -> Path:
        return self._answer_path(project_id, "normalized", answer_id, ".pdf")

    def answer_key_pdf(self, project_id: str, assignment_id: str) -> Path:
        """課題の解答解説 PDF（回転をならした写し）。"""
        return self.project_dir(project_id) / "answer_keys" / f"{_check_uuid(assignment_id, '課題')}.pdf"

    def builds_dir(self, project_id: str, answer_id: str) -> Path:
        return self._answer_path(project_id, "builds", answer_id)

    def cache_dir(self, project_id: str) -> Path:
        return self.project_dir(project_id) / "cache"

    def exports_dir(self, project_id: str) -> Path:
        return self.project_dir(project_id) / "exports"

    # ---- 読み書き

    def load(self, project_id: str) -> Project:
        try:
            raw = (self.project_dir(project_id) / "project.json").read_bytes()
        except FileNotFoundError:
            raise not_found("案件") from None
        try:
            return Project.model_validate_json(raw)
        except ValidationError:
            # 検証の文には答案の中身が入るので、つなげて投げない
            raise StudioError("PROJECT_BROKEN", "案件のファイルを読めません。", "バックアップから project.json を戻してください。", status=500) from None

    def _write(self, project: Project) -> None:
        atomic_write(self.project_dir(project.id) / "project.json", project.model_dump_json(indent=1).encode())

    def list_projects(self) -> list[ProjectSummary]:
        found = []
        for path in self.workspaces.glob("*/project.json"):
            try:
                p = self.load(path.parent.name)
            except StudioError:
                continue        # 1つ壊れていても、ほかの案件は開けるようにする
            found.append(ProjectSummary(id=p.id, name=p.name, created_at=p.created_at, updated_at=p.updated_at,
                                        answer_count=len(p.answers),
                                        exported_count=(exported := sum(a.status == "exported" for a in p.answers)),
                                        completed=p.completed if p.completed is not None else 0 < len(p.answers) <= exported))
        return sorted(found, key=lambda s: s.updated_at, reverse=True)

    def create(self, data: ProjectCreate) -> Project:
        t = now()
        project = Project(schema_version=1, id=str(uuid.uuid4()), name=data.name.strip() or "新しい案件", revision=1,
                          created_at=t, updated_at=t, assignments=[build_assignment(a) for a in data.assignments], answers=[])
        return self.add_project(project, {})

    def add_project(self, project: Project, pdfs: dict[str, tuple[bytes, bytes]]) -> Project:
        """出来上がった案件を置く（新規作成と取り込み）。`pdfs` は 答案ID → (原本, ならした写し)。"""
        with self.lock(project.id):
            folder = self.project_dir(project.id)
            if folder.exists():
                raise StudioError("INTERNAL_ERROR", "同じ番号の案件があります。", "もう一度試してください。", status=500)
            try:
                for answer_id, (source, normalized) in pdfs.items():
                    atomic_write(self.source_pdf(project.id, answer_id), source)
                    atomic_write(self.normalized_pdf(project.id, answer_id), normalized)
                self._write(project)        # project.json が最後。途中で落ちても、読める案件は残らない
            except BaseException:
                shutil.rmtree(folder, ignore_errors=True)
                raise
            return project

    def update_project(self, project_id: str, expected_revision: int | None, change: Callable[[Project], None]) -> Project:
        """案件の名前・課題を変える。答案の中身は `update_answer()` で変える。"""
        with self.lock(project_id):
            project = self.load(project_id)
            _check_revision(expected_revision, project.revision)
            change(project)
            project.revision += 1
            project.updated_at = now()
            self._write(project)
            return project

    def rename(self, project_id: str, expected_revision: int | None, name: str) -> Project:
        if not name.strip():
            raise StudioError("VALIDATION_ERROR", "案件の名前が空です。", "名前を入れてください。")
        return self.update_project(project_id, expected_revision, lambda p: setattr(p, "name", name.strip()))

    def set_completed(self, project_id: str, completed: bool) -> Project:
        """一覧の置き場だけを変える。採点の中身には触らないので、更新の時刻は変えず、版の照合もしない。"""
        with self.lock(project_id):
            project = self.load(project_id)
            project.completed = completed
            self._write(project)
            return project

    def delete(self, project_id: str) -> None:
        with self.lock(project_id):
            folder = self.project_dir(project_id)
            if not folder.exists():
                raise not_found("案件")
            shutil.rmtree(folder)

    # ---- 課題

    def add_assignment(self, project_id: str, expected_revision: int | None, data: AssignmentInput) -> Project:
        return self.update_project(project_id, expected_revision, lambda p: p.assignments.append(build_assignment(data)))

    def replace_assignment(self, project_id: str, expected_revision: int | None, assignment_id: str, data: AssignmentInput) -> Project:
        def change(project: Project) -> None:
            old = find_assignment(project, assignment_id)
            new = build_assignment(data, old)
            answers = [a for a in project.answers if a.assignment_id == assignment_id]
            method = {q.id: q.method for q in new.questions}
            for a in answers:
                graded = {i.question_id for i in a.issues} | {q.id for q in old.questions for i in q.items for j in a.judgements if j.item_id == i.id}
                changed = next((q.id for q in old.questions if q.id in graded and method.get(q.id, q.method) != q.method), None)
                if changed is not None:
                    raise StudioError("ITEM_IN_USE", "採点を始めた設問の採点方式は変えられません。", "その設問の指摘と判定を先に消してください。",
                                      status=409, where={"answer_id": a.id, "question_id": changed})
                refit_issues(old, new, a)
            questions = {q.id for q in new.questions}
            items = {i.id for q in new.questions for i in q.items}
            owned = {(q.id, i.id) for q in new.questions for i in q.items}
            sections = {(q.id, s.id) for q in new.questions for s in q.sections}
            for a in answers:
                if any(i.question_id not in questions or (i.item_id and (i.question_id, i.item_id) not in owned)
                       or (i.section_id and (i.question_id, i.section_id) not in sections) for i in a.issues) \
                        or any(j.item_id not in items for j in a.judgements) \
                        or any(f.question_id and f.question_id not in questions and not f.deleted for f in a.fields):
                    raise StudioError("ITEM_IN_USE", "答案で使っている設問か項目は消せません。", "その答案の指摘・判定・枠を先に直してください。",
                                      status=409, where={"answer_id": a.id})
            for a in answers:
                a.comments = default_comments(new, a.comments)
                a.revision += 1
                a.updated_at = now()
                if a.status == "exported":
                    a.status = "editing"
            project.assignments[project.assignments.index(old)] = new
        return self.update_project(project_id, expected_revision, change)

    def patch_assignment(self, project_id: str, expected_revision: int | None, assignment_id: str, patch: AssignmentPatch) -> Project:
        """送られた項目だけを変える。"""
        with self.lock(project_id):
            old = find_assignment(self.load(project_id), assignment_id)
            now_ = {"course": old.course, "round": old.round, "questions": [_question_input(q) for q in old.questions]}
            data = AssignmentInput.model_validate(now_ | patch.model_dump(exclude_unset=True))
            return self.replace_assignment(project_id, expected_revision, assignment_id, data)

    def set_answer_key(self, project_id: str, expected_revision: int | None, assignment_id: str, name: str, data: bytes) -> Project:
        """解答解説 PDF を課題に付ける。もうあれば差し替える。"""
        content, pages, _, _ = inspect_pdf(data, answer_sheet=False)
        with self.lock(project_id):
            find_assignment(self.load(project_id), assignment_id)
            path = self.answer_key_pdf(project_id, assignment_id)
            before = path.read_bytes() if path.is_file() else None

            def change(project: Project) -> None:
                find_assignment(project, assignment_id).answer_key_pdf = AnswerKeyPdf(filename=f"{source_stem(name)}.pdf", page_count=pages)
                atomic_write(path, content)
            try:
                return self.update_project(project_id, expected_revision, change)
            except BaseException:       # 保存できなければ、前の PDF に戻す
                if before is not None:
                    atomic_write(path, before)
                else:
                    path.unlink(missing_ok=True)
                raise

    def remove_answer_key(self, project_id: str, expected_revision: int | None, assignment_id: str) -> Project:
        with self.lock(project_id):
            project = self.update_project(project_id, expected_revision,
                                          lambda p: setattr(find_assignment(p, assignment_id), "answer_key_pdf", None))
            self.answer_key_pdf(project_id, assignment_id).unlink(missing_ok=True)
            return project

    # ---- 答案

    def add_answers(self, project_id: str, assignment_id: str, files: list[tuple[str, bytes]]) -> list[Answer]:
        """PDF を受け取る。1つでもだめなら、全部を受け取らない。"""
        if not files:
            raise StudioError("VALIDATION_ERROR", "PDF がありません。", "PDF を選んでください。")
        checked = [(name, data, *inspect_pdf(data)) for name, data in files]
        with self.lock(project_id):
            project = self.load(project_id)
            assignment = find_assignment(project, assignment_id)
            first = self._reserve_ids(project, len(checked))
            added, written = [], []
            try:
                for n, (name, data, normalized, pages, width, height) in enumerate(checked, first):
                    answer = Answer(
                        id=f"a{n:02d}", revision=1, assignment_id=assignment.id, source_name=source_stem(name), source_sha256=sha256(data),
                        normalized_sha256=sha256(normalized), page_count=pages, page_width_pt=width, page_height_pt=height,
                        student=Student(name="", course=""), student_message="", writing_style="短め", status="not_started",
                        layout_status="pending", fields=[], issues=[], judgements=[], comments=default_comments(assignment),
                        overall=OverallComment(reply="", strengths="", mistakes="", improvement="", next=""),
                        exported=None, updated_at=now(), legacy={})
                    for path, content in ((self.source_pdf(project_id, answer.id), data),
                                          (self.normalized_pdf(project_id, answer.id), normalized)):
                        written.append(path)
                        atomic_write(path, content)
                    added.append(answer)
                project.answers += added
                project.updated_at = now()
                self._write(project)
            except BaseException:
                for path in written:
                    path.unlink(missing_ok=True)
                raise
            return added

    def _reserve_ids(self, project: Project, count: int) -> int:
        """答案の番号を取る。答案を消した後も使い回さないよう、次の番号を別に覚える。"""
        path = self.project_dir(project.id) / "next_answer.json"
        try:
            following = int(json.loads(path.read_text()))
        except (FileNotFoundError, ValueError, TypeError):
            following = 1
        first = max([following, *(int(a.id[1:]) + 1 for a in project.answers)])
        atomic_write(path, str(first + count).encode())
        return first

    def get_answer(self, project_id: str, answer_id: str) -> tuple[Project, Answer]:
        project = self.load(project_id)
        return project, find_answer(project, answer_id)

    def update_answer(self, project_id: str, answer_id: str, expected_revision: int | None,
                      change: Callable[[Project, Answer], None], *, history: bool = True, by_system: bool = False) -> Answer:
        """答案を変える。`change` が投げれば何も保存しない。

        `history=False` は元に戻す対象にしない変更、`by_system=True` は枠の検出などの裏の仕事（検出中でも通し、`editing` にもしない）。
        """
        with self.lock(project_id):
            project, answer = self.get_answer(project_id, answer_id)
            _check_revision(expected_revision, answer.revision, answer_id)
            if not by_system:
                _refuse_while_detecting(answer)
            before = answer.model_dump_json()
            change(project, answer)
            if history:
                self._remember(project_id, answer_id, expected_revision, before)
            self._commit(project, answer, by_system)
            return answer

    def _commit(self, project: Project, answer: Answer, by_system: bool = False) -> None:
        answer.revision += 1
        answer.updated_at = project.updated_at = now()
        if answer.status == "exported" or (answer.status == "not_started" and not by_system):
            answer.status = "editing"
        self._write(project)

    def delete_answer(self, project_id: str, answer_id: str, expected_revision: int | None) -> None:
        with self.lock(project_id):
            project, answer = self.get_answer(project_id, answer_id)
            _check_revision(expected_revision, answer.revision, answer_id)
            self._reserve_ids(project, 0)
            project.answers.remove(answer)
            project.updated_at = now()
            self._write(project)
            self.source_pdf(project_id, answer_id).unlink(missing_ok=True)
            self.normalized_pdf(project_id, answer_id).unlink(missing_ok=True)
            for folder in ("builds", "history", "cache"):
                shutil.rmtree(self._answer_path(project_id, folder, answer_id), ignore_errors=True)

    def mark_exported(self, project_id: str, revisions: dict[str, int]) -> None:
        """書き出した答案に印を付ける。版は上げない。書き出しの間に編集された答案は `editing` のまま残す。"""
        with self.lock(project_id):
            project = self.load(project_id)
            for a in project.answers:
                if a.id in revisions:
                    a.exported = ExportRecord(revision=revisions[a.id], at=now())
                    if a.revision == revisions[a.id]:
                        a.status = "exported"
            project.updated_at = now()
            self._write(project)

    # ---- 元に戻す

    def _history(self, project_id: str, answer_id: str) -> tuple[Path, dict[str, list[int]]]:
        folder = self._answer_path(project_id, "history", answer_id)
        try:
            return folder, json.loads((folder / "stack.json").read_text())
        except (FileNotFoundError, ValueError):
            return folder, {"undo": [], "redo": []}

    def _save_history(self, folder: Path, stack: dict[str, list[int]]) -> None:
        stack["undo"], stack["redo"] = stack["undo"][-HISTORY_LIMIT:], stack["redo"][-HISTORY_LIMIT:]
        atomic_write(folder / "stack.json", json.dumps(stack).encode())
        keep = {f"{r}.json" for r in stack["undo"] + stack["redo"]} | {"stack.json"}
        for path in folder.glob("*.json"):
            if path.name not in keep:
                path.unlink(missing_ok=True)

    def _remember(self, project_id: str, answer_id: str, revision: int, before: str) -> None:
        folder, stack = self._history(project_id, answer_id)
        atomic_write(folder / f"{revision}.json", before.encode())
        stack["undo"].append(revision)
        stack["redo"] = []
        self._save_history(folder, stack)

    def undo_state(self, project_id: str, answer_id: str) -> tuple[bool, bool]:
        """（元に戻せるか, やり直せるか）"""
        _, stack = self._history(project_id, answer_id)
        return bool(stack["undo"]), bool(stack["redo"])

    def undo(self, project_id: str, answer_id: str, expected_revision: int | None) -> Answer:
        return self._step(project_id, answer_id, expected_revision, "undo", "redo")

    def redo(self, project_id: str, answer_id: str, expected_revision: int | None) -> Answer:
        return self._step(project_id, answer_id, expected_revision, "redo", "undo")

    def _step(self, project_id: str, answer_id: str, expected_revision: int | None, take: str, give: str) -> Answer:
        with self.lock(project_id):
            project, answer = self.get_answer(project_id, answer_id)
            _check_revision(expected_revision, answer.revision, answer_id)
            _refuse_while_detecting(answer)
            folder, stack = self._history(project_id, answer_id)
            if not stack[take]:
                raise StudioError("NOTHING_TO_UNDO", "戻せる変更がありません。" if take == "undo" else "やり直せる変更がありません。",
                                  status=409, where={"answer_id": answer_id})
            saved = Answer.model_validate_json((folder / f"{stack[take].pop()}.json").read_bytes())
            atomic_write(folder / f"{answer.revision}.json", answer.model_dump_json().encode())
            stack[give].append(answer.revision)
            for name in ("student", "student_message", "writing_style", "issues", "judgements", "comments", "overall", "nudges"):
                setattr(answer, name, getattr(saved, name))
            answer.fields = _restore_fields(answer.fields, saved.fields)
            settle_layout_status(answer)
            self._commit(project, answer)
            self._save_history(folder, stack)
            return answer

    # ---- 用紙の型

    def _template_path(self, template_id: str) -> Path:
        return self.templates / f"{_check_uuid(template_id, '用紙の型')}.json"

    def list_templates(self) -> list[SheetTemplate]:
        found = []
        for path in self.templates.glob("*.json"):
            try:
                found.append(self.get_template(path.stem))
            except StudioError:
                continue
        return sorted(found, key=lambda t: t.updated_at, reverse=True)

    def get_template(self, template_id: str) -> SheetTemplate:
        try:
            return SheetTemplate.model_validate_json(self._template_path(template_id).read_bytes())
        except FileNotFoundError:
            raise not_found("用紙の型") from None
        except ValidationError:
            raise StudioError("TEMPLATE_BROKEN", "用紙の型を読めません。", "型を作り直してください。", status=500) from None

    def save_template(self, template: SheetTemplate) -> SheetTemplate:
        atomic_write(self._template_path(template.id), template.model_dump_json(indent=1).encode())
        return template

    def create_template(self, data: TemplateCreate, page_boxes: list[list[Box]] | None = None,
                        page_skew_deg: list[float] | None = None) -> SheetTemplate:
        """確定済みの答案の枠を型にする。`page_boxes`（型を探す目印の箱）と傾きは、画像処理の側が測って渡す。"""
        _, answer = self.get_answer(data.project_id, data.answer_id)
        _require_confirmed(answer)
        if not data.name.strip():
            raise StudioError("VALIDATION_ERROR", "型の名前が空です。", "名前を入れてください。")
        return self.save_template(SheetTemplate(
            schema_version=1, id=str(uuid.uuid4()), name=data.name.strip(), version=1, page_count=answer.page_count,
            made_from_sha256=answer.normalized_sha256, page_boxes=page_boxes or [[] for _ in range(answer.page_count)],
            page_skew_deg=page_skew_deg or [0.0] * answer.page_count,
            fields=[_template_field(f) for f in answer.fields if not f.deleted], updated_at=now()))

    def update_template(self, template_id: str, data: TemplateUpdate) -> SheetTemplate:
        """選んだ枠だけを型へ写す。まだ確定していない答案へ当て直すのは、画像処理の側の仕事。"""
        with self._guard:
            template = self.get_template(template_id)
            _, answer = self.get_answer(data.project_id, data.answer_id)
            _require_confirmed(answer)
            chosen = {f.id: f for f in answer.fields if f.id in set(data.field_ids)}
            if len(chosen) != len(set(data.field_ids)) or answer.page_count != template.page_count:
                raise StudioError("VALIDATION_ERROR", "型に写せない枠があります。", "枠を選び直してください。", where={"answer_id": answer.id})
            fields = {f.id: f for f in template.fields}
            for field_id, field in chosen.items():
                if field.deleted:
                    fields.pop(field_id, None)
                else:
                    fields[field_id] = _template_field(field)
            return self.save_template(template.model_copy(update={
                "version": template.version + 1, "fields": list(fields.values()), "updated_at": now()}))

    def delete_template(self, template_id: str) -> None:
        try:
            self._template_path(template_id).unlink()
        except FileNotFoundError:
            raise not_found("用紙の型") from None


# ---------------------------------------------------------------- 補助

def find_assignment(project: Project, assignment_id: str) -> Assignment:
    for a in project.assignments:
        if a.id == assignment_id:
            return a
    raise not_found("課題")


def find_answer(project: Project, answer_id: str) -> Answer:
    for a in project.answers:
        if a.id == answer_id:
            return a
    raise not_found("答案")


def _refuse_while_detecting(answer: Answer) -> None:
    if answer.layout_status == "detecting":
        raise StudioError("LAYOUT_BUSY", "枠を探しています。", "終わるまで少し待ってください。", status=409, where={"answer_id": answer.id})


def settle_layout_status(answer: Answer) -> None:
    """枠を直した後の `layout_status`。全部の枠を確かめてあれば `confirmed`。"""
    active = [f for f in answer.fields if not f.deleted]
    if active:
        answer.layout_status = "confirmed" if all(f.confirmed for f in active) else "review"


def source_stem(name: str) -> str:
    """元のファイル名から、フォルダと拡張子を除く。書き出しの名前に使う。"""
    base = re.split(r"[/\\]", name)[-1]
    base = re.sub(r"[\x00-\x1f:]", "", base)
    return re.sub(r"\.pdf$", "", base, flags=re.IGNORECASE).strip() or "答案"


def _require_confirmed(answer: Answer) -> None:
    if answer.layout_status != "confirmed":
        raise StudioError("LAYOUT_UNCONFIRMED", "枠がまだ確定していません。", "枠を確かめてから、型にしてください。",
                          status=409, where={"answer_id": answer.id})


def _template_field(field: Field) -> TemplateField:
    """型に答案の字を入れない。"""
    return TemplateField(id=field.id, question_id=field.question_id, role=field.role, page=field.page, box=field.box,
                         snap_box=field.auto.snap_ref if field.auto else None,
                         rows=[r.model_copy(update={"text": None}) for r in field.rows])


def _restore_fields(current: list[Field], saved: list[Field]) -> list[Field]:
    """人の修正だけを前に戻す。自動検出の結果（`auto`）は今の物を残す。"""
    now_by_id = {f.id: f for f in current}
    out = []
    for f in saved:
        latest = now_by_id.pop(f.id, None)
        if latest is not None and latest.auto != f.auto:
            if f.edit is None and latest.edit is None:
                f = latest                                  # 検出をやり直しただけの枠
            else:
                f = f.model_copy(update={"auto": latest.auto})
                if f.edit is None and latest.auto is not None:
                    f.box = latest.auto.box
        out.append(f)
    # 後から検出で増えた枠は残す。人が足した枠は、足す前に戻すので消す
    return out + [f for f in now_by_id.values() if f.edit is None or f.auto is not None]
