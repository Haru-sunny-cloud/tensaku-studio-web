"""`samples/` の既存案件を `data/workspaces/` へ写し、`project.json` にする（契約書 §3.6）。

`samples/` は読むだけ。PDF は中身を読んで書き直すので、リンクはできない。Studio に欄のない項目は `legacy` に残し、
`writing_style: "従来"` で組むときにエンジンへ戻す。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from dataclasses import dataclass
from pathlib import Path

from . import StudioError
from .models import (
    Answer, Assignment, Field, Issue, IssueText, ItemJudgement, OverallComment, Project, Question, QuestionComment,
    RubricItem, Row, SampleInfo, Section, Span, Student, Target, WritingStyle,
)
from .engine_adapter import OVERALL_KEYS, SHEET_ROLES, UNREADABLE_TEXT
from .scoring import join_prompt, settled_questions
from .settings import SAMPLES_DIR
from .storage import Store, default_comments, inspect_pdf, now, sha256, source_stem

MAX_DEPTH = 5
ANSWER_FILES = ("読み取り", "行の位置", "採点", "得点", "赤入れ", "位置")
ROLE_OF = {label: role for role, label in SHEET_ROLES.items()}
_ANSWER_DIR = re.compile(r"答案(\d{2,})")


@dataclass(frozen=True)
class SampleCase:
    id: str
    folder: Path
    answers: tuple[Path, ...]       # 6つの JSON と PDF がそろった答案フォルダ


# ---------------------------------------------------------------- 候補を探す

def _read(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise StudioError("SAMPLE_INVALID", "サンプルのファイルを読めません。", "samples フォルダを確かめてください。") from None


def _pdf_of(case: Path, answer: Path) -> Path:
    return case / "受領" / f"{answer.name}.pdf"


def find_cases(samples_dir: Path | None = None) -> list[SampleCase]:
    """`案件.json`・`課題/`・`答案/`・`受領/` がそろうフォルダ。リンクの先へは行かない。"""
    root = samples_dir or SAMPLES_DIR
    found = []
    for current, folders, files in os.walk(root, followlinks=False):
        path = Path(current)
        if len(path.relative_to(root).parts) >= MAX_DEPTH:
            folders.clear()
        if "案件.json" not in files or not {"課題", "答案", "受領"} <= set(folders):
            continue
        answers = tuple(a for a in sorted((path / "答案").iterdir())
                        if _ANSWER_DIR.fullmatch(a.name) and all((a / f"{n}.json").is_file() for n in ANSWER_FILES)
                        and _pdf_of(path, a).is_file())
        if answers:
            relative = path.relative_to(root).as_posix()
            found.append(SampleCase("s" + hashlib.sha1(relative.encode()).hexdigest()[:12], path, answers))
    return sorted(found, key=lambda c: (len(c.folder.relative_to(root).parts), c.folder.as_posix()))


def list_samples(samples_dir: Path | None = None) -> list[SampleInfo]:
    """フォルダの名前は返さない。"""
    out = []
    for n, case in enumerate(find_cases(samples_dir), 1):
        readings = [_read(a / "読み取り.json") for a in case.answers]
        out.append(SampleInfo(id=case.id, label=f"サンプル{n}（{len(case.answers)}答案）",
                              assignment_count=len({r["課題ID"] for r in readings}), answer_count=len(case.answers),
                              page_count=sum(r["原本"]["ページ数"] for r in readings)))
    return out


# ---------------------------------------------------------------- 課題

def _without(source: dict, *keys: str) -> dict:
    return {k: v for k, v in source.items() if k not in keys}


def _assignment(criteria: dict, question_types: dict[str, str]) -> Assignment:
    if criteria["教科"] != "英語":
        raise StudioError("SAMPLE_INVALID", "英語でない課題は取り込めません。", "英語のサンプルを選んでください。")
    questions = []
    for s in criteria["設問"]:
        questions.append(Question(
            id=s["設問ID"], title="", max_points=s["満点"], method=s["方式"], question_type=question_types.get(s["設問ID"], "和訳"),
            prompt=join_prompt(s.get("問題")), model_answer=s.get("模範解答", ""), deduction_cap=s.get("減点の上限"),
            sections=[Section(id=k["区分ID"], name=k["名"], max_points=k["満点"], legacy=_without(k, "区分ID", "名", "満点"))
                      for k in s.get("区分", [])],
            items=[RubricItem(id=k["項目ID"], label=k["内容"], points=k["点"], section_id=k.get("区分"),
                              legacy=_without(k, "項目ID", "内容", "点", "区分")) for k in s["項目"]],
            legacy={"基準": _without(s, "設問ID", "満点", "方式", "模範解答", "減点の上限", "区分", "項目")}))
    return Assignment(id=str(uuid.uuid4()), legacy_id=criteria["課題ID"], subject="英語", course=criteria["講座"], round=criteria["回"],
                      max_points=criteria["満点"], template_id=None, questions=questions,
                      legacy=_without(criteria, "課題ID", "教科", "講座", "回", "満点", "設問"))


# ---------------------------------------------------------------- 答案

def _script(rows: list[str]) -> str:
    text = "".join(rows)
    japanese = bool(re.search(r"[\u3040-\u30ff\u3400-\u9fff]", text))
    english = bool(re.search(r"[A-Za-z]", text))
    return "mixed" if japanese == english else "ja" if japanese else "en"


def _fields(reading: dict, positions: dict) -> list[Field]:
    common = {"origin": "manual", "confirmed": True, "deleted": False, "auto": None, "edit": None}
    out = []
    for e in reading["欄"]:
        placed = positions["欄"].get(e["欄ID"], {})
        texts = e["行"]
        rows = [Row(top=r["上"], bottom=r["下"], text=texts[n] if n < len(texts) else None if texts else "")
                for n, r in enumerate(placed.get("行", []))]
        if len(texts) > len(rows):
            raise StudioError("SAMPLE_INVALID", "サンプルの行の位置が足りません。", "別のサンプルを選んでください。")
        out.append(Field(id=e["欄ID"], question_id=e["設問ID"], role="answer", page=e["ページ"], box=e["枠"], content=e["種類"],
                         script=_script(texts), rows=rows, rows_origin="rule" if rows else None,
                         legacy={"読み取り": _without(e, "欄ID", "設問ID", "ページ", "枠", "向き", "種類", "行"),
                                 "行の位置": _without(placed, "行")}, **common))
    used = {f.id for f in out}
    for u in reading["用紙の欄"]:
        role = ROLE_OF.get(u["種類"], "note")
        base = f"{u['設問ID']}/{role}" if u.get("設問ID") else role
        field_id, n = base, 1
        while field_id in used:
            n += 1
            field_id = f"{base}-{n}"
        used.add(field_id)
        out.append(Field(id=field_id, question_id=u.get("設問ID"), role=role, page=u["ページ"], box=u["枠"], content=None, script=None,
                         rows=[], rows_origin=None,
                         legacy={"読み取り": _without(u, "ページ", "枠", "設問ID", *(["種類"] if u["種類"] in ROLE_OF else []))}, **common))
    return out


def _target(correction: dict, position: dict, field: Field) -> Target:
    subject = correction["対象"]
    lowered = position.get("下げた")
    spans = []
    if position["区間"]:
        spans = [Span(line=k["行"], x0=k["x0"], x1=k["x1"], underline_offset=k["下線の差"], chars=k["字"], manual=True)
                 for k in position["区間"]]
    elif lowered:       # 下線の代わりに行のかぎ括弧にした指摘。横の範囲は欄の幅とする
        first, last = lowered["行"]
        for line in range(first, last + 1):
            size = len(field.rows[line].text or "")
            start = subject["始め"][1] if line == subject["始め"][0] else 0
            end = subject["終わり"][1] if line == subject["終わり"][0] else size
            spans.append(Span(line=line, x0=field.box[0], x1=field.box[2], underline_offset=0.0, chars=(start, end), manual=True))
    text = subject.get("文字列", "")
    return Target(field_id=field.id, type="spans" if spans else "field", mark="underline" if position["区間"] else "bracket",
                  spans=spans, text=text, text_source="transcript" if text else None)


def _kind(correction: dict) -> str:
    if correction.get("うっかり"):
        return "うっかり"
    if UNREADABLE_TEXT.rstrip("。") in (correction.get("答案の上") or ""):
        return "判読できない"
    if correction["類型"] in ("減点なし", "別解で正解") or correction["結果"] in ("減点なし", "得た"):
        return "減点なし"
    # つづりなどの1文だけの指摘には、印のない物がある
    only_one = not correction.get("正しい考え") and not correction.get("理由")
    return "うっかり" if only_one and correction["類型"] != "白紙" else "通常"


def _deduction(question: Question, item: RubricItem, judged: dict, blank_question: bool) -> int:
    result = judged["結果"]
    if judged.get("引用なし") == "空欄":
        if blank_question:
            return question.max_points
        return next((s.max_points for s in question.sections if s.id == item.section_id), item.points)
    if result == "裁量":
        return judged["点"] if question.method == "減点" else item.points - judged["点"]
    return item.points if result in ("減点", "得ていない") else 0


def _issues(assignment: Assignment, fields: list[Field], grading: dict, corrections: dict, positions: dict) -> list[Issue]:
    by_field = {f.id: f for f in fields}
    questions = {q.id: q for q in assignment.questions}
    judged = {j["項目ID"]: j for j in grading["判定"]}
    extras = {x["追加ID"]: x for x in grading.get("追加の減点", [])}
    placed = {p["指摘ID"]: p for p in positions["指摘"]}
    out = []
    for c in corrections["指摘"]:
        q, position = questions[c["設問ID"]], placed[c["指摘ID"]]
        item = next((i for i in q.items if i.id == c["項目ID"]), None)
        extra = None if item else extras[c["項目ID"]]
        if item:
            raw = judged[item.id]
            blank = all(judged[i.id].get("引用なし") == "空欄" for i in q.items)
            deduction, section = _deduction(q, item, raw, blank), item.section_id
        else:
            raw, deduction, section = extra, extra["点"], extra.get("区分")
        issue = Issue(
            id=str(uuid.uuid4()), question_id=q.id, item_id=item.id if item else None, extra_id=None if item else extra["追加ID"],
            section_id=section, kind=_kind(c), category=c["類型"], question_type=c["型"], deduction=deduction,
            target=_target(c, position, by_field[position["欄ID"]]),
            text=IssueText(error_kind=c.get("誤り") or "", corrected="", on_answer=c.get("答案の上") or "", on_answer_auto=False,
                           rule=(c.get("正しい考え") or {}).get("大前提") or "", why=c.get("理由") or ""),
            needs_position_check=False, legacy={})
        # 「元」は、後で直されたかを見分けるための取り込んだ時の値（scoring.unchanged）
        issue.legacy = {"赤入れ": c, "採点": raw, "位置": {k: position[k] for k in ("字数の後ろ",) if k in position},
                        "元": issue.model_dump(mode="json", include={"kind", "deduction", "section_id", "target", "text"})}
        out.append(issue)
    return out


def _answer(assignment: Assignment, folder: Path, source_name: str, files: dict[str, dict], pdf: bytes,
            style: WritingStyle) -> tuple[Answer, bytes]:
    reading, grading, corrections = files["読み取り"], files["採点"], files["赤入れ"]
    digest = sha256(pdf)
    if digest != reading["原本"]["SHA256"]:
        raise StudioError("SAMPLE_INVALID", "サンプルの PDF が記録と違います。", "別のサンプルを選んでください。")
    normalized, pages, width, height = inspect_pdf(pdf)
    fields = _fields(reading, files["行の位置"])
    issues = _issues(assignment, fields, grading, corrections, files["位置"])
    used = {i.item_id for i in issues}
    judgements = [ItemJudgement(item_id=j["項目ID"], result=j["結果"], points=j.get("点"), blank=j.get("引用なし") == "空欄",
                                legacy={"採点": j}) for j in grading["判定"] if j["項目ID"] not in used]
    comments = [QuestionComment(question_id=c["設問ID"], title=c["題"], body=c.get("本文") or "", legacy={"短評": c})
                for c in corrections["短評"]]
    overall = {name: corrections["講評"].get(key) or "" for name, key in OVERALL_KEYS}
    person = reading.get("記名") or {}
    answer = Answer(
        id="a" + _ANSWER_DIR.fullmatch(folder.name).group(1), revision=1, assignment_id=assignment.id, source_name=source_name,
        source_sha256=digest, normalized_sha256=sha256(normalized), page_count=pages, page_width_pt=width, page_height_pt=height,
        student=Student(name=person.get("氏名") or "", course=person.get("講座") or ""),
        student_message=reading.get("あなたからの一言") or "", writing_style=style, status="editing", layout_status="confirmed",
        fields=fields, issues=issues, judgements=judgements, comments=default_comments(assignment, comments),
        overall=OverallComment(**overall), exported=None, updated_at=now(),
        legacy={"読み取り": _without(reading, "答案ID", "課題ID", "原本", "欄", "用紙の欄", "あなたからの一言", "記名"),
                "行の位置": _without(files["行の位置"], "欄", "原本のSHA256"), "採点": {"道具": grading["道具"]}})
    answer.correct = settled_questions(assignment, answer)
    return answer, normalized


# ---------------------------------------------------------------- 取り込み

def import_sample(store: Store, sample_id: str, writing_style: WritingStyle = "短め", samples_dir: Path | None = None) -> Project:
    """サンプルを写して、新しい案件にする（押すたびに別の案件）。"""
    cases = find_cases(samples_dir)
    number, case = next(((n, c) for n, c in enumerate(cases, 1) if c.id == sample_id), (0, None))
    if case is None:
        raise StudioError("NOT_FOUND", "サンプルが見つかりません。", "一覧から選び直してください。", status=404)
    names = {f["答案ID"]: source_stem(f["元"]) for f in _read(case.folder / "案件.json")["ファイル"] if f.get("答案ID")}
    loaded = [(folder, {n: _read(folder / f"{n}.json") for n in ANSWER_FILES}) for folder in case.answers]
    try:
        types: dict[str, dict[str, str]] = {}
        for _, files in loaded:
            of_course = types.setdefault(files["読み取り"]["課題ID"], {})
            for c in files["赤入れ"]["短評"]:
                of_course.setdefault(c["設問ID"], c["型"])
        assignments = {}
        for legacy_id, question_types in types.items():
            if "/" in legacy_id or legacy_id.startswith("."):
                raise StudioError("SAMPLE_INVALID", "課題の番号が正しくありません。", "別のサンプルを選んでください。")
            assignments[legacy_id] = _assignment(_read(case.folder / "課題" / legacy_id / "基準.json"), question_types)
        answers, pdfs = [], {}
        for folder, files in loaded:
            pdf = _pdf_of(case.folder, folder).read_bytes()
            answer, normalized = _answer(assignments[files["読み取り"]["課題ID"]], folder, names.get(folder.name, folder.name),
                                         files, pdf, writing_style)
            answers.append(answer)
            pdfs[answer.id] = (pdf, normalized)
    except (KeyError, IndexError, TypeError, ValueError):
        # pydantic の検証の文にも答案の中身が入るので、つなげて投げない
        raise StudioError("SAMPLE_INVALID", "サンプルの形が正しくありません。", "別のサンプルを選んでください。") from None
    t = now()
    return store.add_project(Project(schema_version=1, id=str(uuid.uuid4()), name=f"サンプル{number}", revision=1, created_at=t,
                                     updated_at=t, assignments=list(assignments.values()), answers=answers), pdfs)
