"""`project.json` の1答案を既存エンジンの7つの JSON に直し、別プロセスで返却PDF に組む（契約書 §3）。

- 変換（`engine_documents`）は純粋な関数。同じ入力からは同じバイト列が出る。
- 組版は大域変数を書き換え `SystemExit` も投げるので、必ず子プロセス（このファイルの `--worker`）で動かす。
- 子プロセスの出力とエンジンの文には答案の字が入りうる。ログには出さず、`Check.message` だけに入れる。
"""
from __future__ import annotations

import __future__
import difflib
import functools
import hashlib
import inspect
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import unicodedata
import uuid
import zipfile
from collections import Counter
from dataclasses import dataclass, field as dc_field
from pathlib import Path

import pymupdf

from . import StudioError, failure_place, warm_engine
from . import answer_picture
from .fast_engine import speed_up
from .ink import read_ink
from .models import (
    Answer, Assignment, Build, Check, ExportJob, ExportRequest, Field, FocusKey, Issue, MarkBox, NextPageAnswer, NextPageRun, NextPageTotal, OverallComment, OverallMeasure,
    Project, Question, QuestionComment, Settings, Span, Where,
)
from .scoring import (
    ENGINE_VERSION, UNREAD, UNREAD_LENGTH, Resolved, answer_fields, assign_marks, fields_from_top, build_criteria, build_grading, build_targets, compose_on_answer, engine_answer_id,
    engine_module, engine_score, excess_points, point_mismatches, printed_category, resolve, score_answer, unchanged,
    unmarked_questions,
)
from .settings import ENGINE_DIR, PDF_LOCK, atomic_write, private_dir
from .storage import Store, find_answer, find_assignment, now, sha256

BUILD_TIMEOUT = 300.0      # 10ページを超える長い答案は、2分以上かかることがある
KEEP_BUILDS = 3
DETAIL_LIMIT = 4000
RESULT_FILE = "組版の結果.json"
UNREADABLE_TEXT = "判読できない字は採点しません。"
DEFAULT_UNDERLINE_OFFSET = -0.004
OUTPUT_FILES = ("返却.pdf", "配置.json", "段.json", "続き.json")
INK_FILE = "赤入れの絵.json"
MARKS_FILE = "記号.json"
PRAISE_FILE = "はなまる.json"
NUDGE_FILE = "動かす.json"
FULL_MARK = "正しく書けています。"     # 満点の設問にまとめて入れる決まり文。ほめた一言とはみなさない（画面の fullMarks.ts と同じ字）
CONTINUED = "続きのページを組む"
# 検出した枠は、番号の字や線の内側ぎりぎり。印が隣の字に触れず、講評が欄いっぱいに入るよう、組む時だけ少し広げる
SHEET_MARGIN = {"number": (-0.0042, -0.0036, 0.0024, 0.0019), "overall": (-0.0030, -0.0028, 0.0045, 0.0032)}
ADAPTER_VERSION = b"16"        # Studio 側の組み方（`_adapt` など）を変えたら上げる。前に組んだ返却PDF を使い回さない

SHEET_ROLES = {"score": "得点欄", "total": "総得点欄", "grader": "添削者欄", "overall": "講評欄", "message": "一言欄",
               "number": "小問番号", "name": "記名欄", "note": "注意書き"}
OVERALL_KEYS = (("reply", "一言への応答"), ("strengths", "よくできた点"), ("mistakes", "誤りやすい点"),
                ("improvement", "改善方法"), ("next", "次回へ"))
OVERALL_FOCUS = {"reply": "overall.reply", "strengths": "overall.good", "mistakes": "overall.weak",
                 "improvement": "overall.improve", "next": "overall.next"}
TEXT_KEYS = (("on_answer", "答案の上"), ("error_kind", "誤り"), ("why", "理由"))


# ---------------------------------------------------------------- 刷る字

@functools.lru_cache(maxsize=1)
def _print_table() -> dict[int, str]:
    return str.maketrans(engine_module("続きのページを組む").刷る字の表)


def printable(value):
    """字体にない「～」「－」「―」を、エンジンの `刷る字の表` で同じ形の字に替える。1字対1字なので字の位置は変わらない。

    エンジンが自分で替えるのは問題と答案の字だけなので、人が書いた文はここで替える。`project.json` の文は変えない。
    """
    if isinstance(value, str):
        return value.translate(_print_table())
    if isinstance(value, list):
        return [printable(v) for v in value]
    if isinstance(value, dict):
        return {k: printable(v) for k, v in value.items()}
    return value


def _printable_except(entry: dict, *keys: str) -> dict:
    """番号や答案の写しの項目（`keys`）は、ほかの JSON と同じ値のまま残す。"""
    return {k: v if k in keys else printable(v) for k, v in entry.items()}


# ---------------------------------------------------------------- 7つの JSON

def dump(document: dict) -> bytes:
    return (json.dumps(document, ensure_ascii=False, indent=1, allow_nan=False) + "\n").encode()


def sheet_box(field: Field) -> list[float]:
    margin = SHEET_MARGIN.get(field.role) if field.origin == "auto" else None
    return [min(1.0, max(0.0, v + m)) for v, m in zip(field.box, margin)] if margin else list(field.box)


def build_reading(assignment: Assignment, answer: Answer) -> dict:
    """`読み取り.json`"""
    fields, sheet = [], []
    # 別紙の「あなたの答案」は、この順に刷られる。横に並ぶ欄は、上端がわずかに違っても左から
    ranks = {f.id: n for n, f in enumerate(fields_from_top(answer))}

    # エンジンは、設問ごとに最初の小問番号の横へ印を描く。弱い候補を確かな番号より後にする
    def order(f: Field) -> tuple[bool, int]:
        return f.role == "number" and f.auto is not None and "weak_candidate" in f.auto.reasons, ranks.get(f.id, -1)
    for f in sorted(answer.fields, key=order):
        if f.deleted:
            continue
        if f.role == "answer":
            blank = f.content == "空欄"
            fields.append({"欄ID": f.id, "設問ID": f.question_id, "ページ": f.page, "枠": list(f.box), "向き": "横",
                           "種類": f.content or "文", "行": [] if blank else [_row(r.text) for r in f.rows],
                           **f.legacy.get("読み取り", {})})
        else:
            entry = {"種類": SHEET_ROLES[f.role], "ページ": f.page, "枠": sheet_box(f)}
            if f.question_id is not None:
                entry["設問ID"] = f.question_id
            sheet.append(entry | f.legacy.get("読み取り", {}))
    name = engine_answer_id(answer.id)
    reading = {"答案ID": name, "課題ID": assignment.legacy_id, "道具": ENGINE_VERSION,
            "原本": {"ファイル": f"受領/{name}.pdf", "SHA256": answer.normalized_sha256, "ページ数": answer.page_count},
            "欄": fields, "用紙の欄": sheet, "あなたからの一言": answer.student_message,
            "記名": {"氏名": answer.student.name, "講座": answer.student.course}, **answer.legacy.get("読み取り", {})}
    name_field = reading["記名"]        # 刷るのは氏名だけ（講座名は `基準.json` から刷る）
    return reading | {"記名": {**name_field, "氏名": printable(name_field.get("氏名"))}}


def _row(text: str | None) -> str:
    return UNREAD * UNREAD_LENGTH if text is None else text


def build_rows(answer: Answer) -> dict:
    """`行の位置.json`。線の値は丸めない（`位置.json` と同じ値でないとエンジンが止まる）。"""
    rows = {f.id: {**f.legacy.get("行の位置", {}), "行": [{"上": list(r.top), "下": list(r.bottom)} for r in f.rows]}
            for f in answer_fields(answer) if f.rows}
    return {"説明": ENGINE_VERSION, "原本のSHA256": answer.normalized_sha256, **answer.legacy.get("行の位置", {}), "欄": rows}


def printed_text(issue: Issue) -> dict[str, str]:
    """刷る文。種類によって使わない欄は空にする（`project.json` の文は消さない）。"""
    t = issue.text
    on_answer = compose_on_answer(t.error_kind, t.corrected) if t.on_answer_auto else t.on_answer
    if issue.kind == "判読できない":
        return {"on_answer": UNREADABLE_TEXT, "rule": "", "why": ""}
    if issue.kind == "うっかり":
        return {"on_answer": on_answer, "rule": "", "why": ""}
    return {"on_answer": on_answer, "rule": t.rule, "why": t.why}


def first_sentence(text: str) -> str:
    """紙に全部は入らない時に、答案の上へ残す1文（「…の誤りです。」）。全文は続きのページに刷る。"""
    depth = 0
    for n, c in enumerate(text):
        depth += (c in "「（“") - (c in "」）”")
        if c == "。" and depth <= 0:
            return text[:n + 1]
    return text


def _short_issue(issue: Issue) -> dict:
    """指摘の文（契約書 §3.3 の表）。"""
    text = printed_text(issue)
    kind = issue.text.error_kind.strip()
    out = {"答案の上": text["on_answer"],
           "誤り": kind if kind and kind.rstrip("。") in text["on_answer"] else first_sentence(text["on_answer"]),
           "正しい考え": {"大前提": text["rule"]} if text["rule"].strip() else None,
           "理由": text["why"] if text["why"].strip() else None}
    if issue.kind == "うっかり" or (issue.kind == "通常" and not text["rule"].strip() and not text["why"].strip()):
        out["うっかり"] = True      # 1文だけの指摘。道具には、この形だと言わないと「理由がない」で止まる
    if issue.kind == "減点なし":
        out["誤り"] = None        # 答案の上は空でも "" のまま（null だとエンジンが「刷られていない」と見る）
    return out


def _restored_issue(issue: Issue) -> dict:
    """取り込んだ指摘の長い項目を戻す（`従来` だけ）。直した文は、直したほうを採る。"""
    raw = issue.legacy.get("赤入れ")
    if raw is None or not unchanged(issue, "kind"):
        return _short_issue(issue)
    out = {k: v for k, v in raw.items() if k not in ("指摘ID", "設問ID", "項目ID", "結果", "対象", "類型", "型")}
    before = issue.legacy["元"]["text"]
    text = issue.text.model_dump()
    text["on_answer"] = printed_text(issue)["on_answer"]
    for name, key in TEXT_KEYS:
        if text[name] != before[name]:
            out[key] = text[name] or None
    if text["rule"] != before["rule"]:
        out["正しい考え"] = {**(out.get("正しい考え") or {}), "大前提": text["rule"]} if text["rule"].strip() else None
    return out


def printed_title(question: Question, comment: QuestionComment) -> str:
    """刷る短評の題。題は画面で直せないので、空か、刷れない字があるときは設問の名前にする（`project.json` の題は変えない）。"""
    return next((t for t in (comment.title, question.title.strip()) if t.strip() and not _missing_glyphs(t)), question.id)


def build_corrections(assignment: Assignment, answer: Answer, resolved: Resolved, targets: dict[str, dict],
                      reading_sha: str, grading_sha: str) -> dict:
    """`赤入れ.json`"""
    old_style = answer.writing_style == "従来"
    fields = {f.id: f for f in answer.fields}
    issues = []
    for issue in answer.issues:
        outcome = resolved.outcomes[issue.id]
        if fields[issue.target.field_id].content == "空欄":
            # 設問の一部だけ白紙のとき。エンジンの表には「空欄×得ていない」しかなく、「空欄×減点」は止まる。
            # 結果は印の描き方だけを決め、刷る点は 得点.json から来るので、点は変わらない。
            outcome = "得ていない"
        issues.append({"指摘ID": resolved.mark_ids[issue.id], "設問ID": issue.question_id, "項目ID": resolved.item_ids[issue.id],
                       "結果": outcome, "対象": targets[issue.id], "類型": printed_category(issue, resolved), "型": issue.question_type,
                       **(_restored_issue(issue) if old_style else _short_issue(issue))})
    questions = {q.id: q for q in assignment.questions}
    comments = []
    for c in answer.comments:
        q = questions[c.question_id]
        title = printed_title(q, c)
        entry = {"設問ID": q.id, "型": q.question_type, "題": title, "本文": c.body if c.body.strip() else None, "満点": None}
        raw = c.legacy.get("短評")
        if old_style and raw is not None:
            entry = {**raw, "設問ID": q.id, "題": title}
            if (raw.get("本文") or "") != c.body:
                entry["本文"] = c.body or None
        comments.append(entry)
    shown = overall_that_fits(answer)
    overall = {key: getattr(shown, name) for name, key in OVERALL_KEYS if getattr(shown, name).strip()}
    issues = [_printable_except(i, "指摘ID", "設問ID", "項目ID", "結果", "対象", "類型", "型") for i in issues]
    comments = [_printable_except(c, "設問ID", "型") for c in comments]
    unread = engine_module("読めない字").刷る形      # 「[?]」などの印。まとめた形は自分で直すが、今の形は直さずに、刷れていないと止める
    comments = [{**c, "本文": unread(c["本文"])[0]} if c.get("本文") else c for c in comments]
    overall = printable(overall)
    return {"答案ID": engine_answer_id(answer.id), "道具": ENGINE_VERSION, "入力": {"読み取り": reading_sha, "採点": grading_sha},
            **({} if old_style else {"書き方": "短め"}), "指摘": issues, "短評": comments, "講評": overall}


def build_positions(answer: Answer, resolved: Resolved, targets: dict[str, dict], reading_sha: str, corrections_sha: str) -> dict:
    """`位置.json`"""
    fields = {f.id: f for f in answer.fields}
    entries = []
    for issue in answer.issues:
        field, target = fields[issue.target.field_id], issue.target
        entry: dict = {"指摘ID": resolved.mark_ids[issue.id], "欄ID": field.id, "ページ": field.page, "区間": []}
        if target.type == "field" or not target.spans:
            entry["欄全体"] = list(field.box)
        elif target.mark == "bracket":
            entry["下げた"] = {"理由": "人が選択", "行": [target.spans[0].line, target.spans[-1].line]}
        else:
            first, last = targets[issue.id]["始め"], targets[issue.id]["終わり"]
            for n, s in enumerate(target.spans):
                row = field.rows[s.line]
                size = len(_row(row.text))
                chars = [first[1] if n == 0 else 0, last[1] if n == len(target.spans) - 1 else size]
                offset = DEFAULT_UNDERLINE_OFFSET if s.underline_offset is None else s.underline_offset
                entry["区間"].append({"行": s.line, "字": list(s.chars) if s.chars else chars, "x0": s.x0, "x1": s.x1,
                                    "下の罫線": list(row.bottom), "上の罫線": list(row.top), "下線の差": offset})
        if unchanged(issue, "target"):
            entry |= issue.legacy.get("位置", {})
        entries.append(entry)
    return {"説明": ENGINE_VERSION, "原本のSHA256": answer.normalized_sha256,
            "入力": {"読み取り": reading_sha, "赤入れ": corrections_sha}, "指摘": entries}


def engine_documents(assignment: Assignment, answer: Answer) -> dict[str, bytes]:
    """作業フォルダからの相対パス → 中身。後のファイルが前のファイルの SHA を持つので、この順に作る。"""
    if not assignment.questions:
        raise StudioError("NO_QUESTIONS", "設問がまだありません。", "「設問と配点を直す」で設問を足してください。", status=409)
    resolved = resolve(assignment, answer)
    shown = lines_that_fit(answer)
    targets = build_targets(shown)
    folder = f"答案/{engine_answer_id(answer.id)}"
    criteria = build_criteria(assignment, resolved)
    criteria["講座"] = printable(criteria["講座"])       # 続きのページの見出しに刷る
    criteria_bytes = dump(criteria)
    reading_bytes = dump(build_reading(assignment, answer))
    rows_bytes = dump(build_rows(answer))
    grading = build_grading(assignment, answer, resolved, targets, sha256(reading_bytes), sha256(criteria_bytes))
    grading_bytes = dump(grading)
    score_bytes = dump(engine_score(assignment, answer, resolved, criteria, grading, sha256(criteria_bytes), sha256(grading_bytes)))
    corrections_bytes = dump(build_corrections(assignment, answer, resolved, targets, sha256(reading_bytes), sha256(grading_bytes)))
    positions_bytes = dump(build_positions(shown, resolved, targets, sha256(reading_bytes), sha256(corrections_bytes)))
    return {
        "版.json": dump({"版": "新しい版"}),
        f"課題/{assignment.legacy_id}/基準.json": criteria_bytes,
        f"{folder}/読み取り.json": reading_bytes,
        f"{folder}/行の位置.json": rows_bytes,
        f"{folder}/採点.json": grading_bytes,
        f"{folder}/得点.json": score_bytes,
        f"{folder}/赤入れ.json": corrections_bytes,
        f"{folder}/位置.json": positions_bytes,
        # Studio だけの物。画面の記号（`Score.marks`）を、そのまま刷らせる（`_adapt`）
        f"{folder}/{MARKS_FILE}": dump({resolved.mark_ids[i]: mark for i, mark in assign_marks(answer).items()}),
        f"{folder}/{PRAISE_FILE}": dump(praised_questions(answer)),
        f"{folder}/{NUDGE_FILE}": dump(moved_ink(resolved, answer)),
    }


# ---------------------------------------------------------------- 入力ハッシュ

@functools.lru_cache(maxsize=1)
def engine_fingerprint() -> str:
    """engine/ 一式の SHA。動いている間に変わらない物として1回だけ数える。"""
    digest = hashlib.sha256(ADAPTER_VERSION)
    root = ENGINE_DIR.resolve()
    for path in sorted(p for p in root.rglob("*") if p.is_file() and not p.is_symlink()
                       and "__pycache__" not in p.parts and p.name != ".DS_Store"):
        digest.update(str(path.relative_to(root)).encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def praised_questions(answer: Answer) -> list[str]:
    """自分の言葉で短評を書いた設問。満点なら、判定印がはなまるになる（1ページに1つ・配点の大きい設問。道具の決まりどおり）。"""
    return [c.question_id for c in answer.comments if c.body.strip() not in ("", FULL_MARK)]


def moved_ink(resolved: Resolved, answer: Answer) -> dict[str, dict[str, list[float]]]:
    """人が動かした赤入れ。種類 → 道具の番号 → ずれ（pt）。消した指摘の分は渡さない。"""
    out: dict[str, dict[str, list[float]]] = {"mark": {}, "text": {}, "rest": {}}
    for n in answer.nudges:
        name = resolved.mark_ids.get(n.id) if n.kind == "mark" else n.id
        if name is not None:
            out[n.kind][name] = [n.dx, n.dy]
    return out


def _marked(resolved: Resolved, answer: Answer) -> dict[str, Issue]:
    """エンジンの指摘ID → 指摘。"""
    return {resolved.mark_ids[i.id]: i for i in answer.issues}


def _surname(settings: Settings) -> str:
    return printable(settings.grader_surname.strip())


def input_hash(documents: dict[str, bytes], answer: Answer, settings: Settings) -> str:
    digest = hashlib.sha256()
    for name, content in documents.items():
        digest.update(name.encode() + b"\0" + hashlib.sha256(content).digest())
    for part in (answer.source_sha256, answer.normalized_sha256, engine_fingerprint(), pymupdf.VersionBind,
                 _surname(settings), settings.return_form):
        digest.update(part.encode() + b"\0")
    return digest.hexdigest()


def current_hash(project: Project, answer: Answer, settings: Settings) -> str:
    """今の内容の入力ハッシュ（`BuildState.up_to_date` の判定に使う）。"""
    return input_hash(engine_documents(find_assignment(project, answer.assignment_id), answer), answer, settings)


# ---------------------------------------------------------------- 検査

def _check(code: str, severity: str, message: str, fix: str, answer_id: str, *, detail: str | None = None, **where) -> Check:
    empty = dict.fromkeys(("page", "question_id", "issue_id", "field_id"))
    return Check(code=code, severity=severity, message=message, fix=fix, detail=detail,
                 where=Where(answer_id=answer_id, **{**empty, **where}))


@functools.lru_cache(maxsize=1)
def _print_font():
    parts = engine_module("赤入れ部品")
    return parts.混ぜた字体(parts.フォントの場所())


def _missing_glyphs(text: str) -> list[str]:
    """替えても刷れない字。"""
    text = printable(text)
    with PDF_LOCK:      # 字体も MuPDF の物なので、描画と同時に触らない
        font = _print_font()
        return sorted({c for c in text if not c.isspace() and not font.has_glyph(ord(c))})


def _named_inputs(answer: Answer, surname: str) -> list[tuple[str, FocusKey, str]]:
    """枠にも指摘にも結ばれない、刷る入力欄: (画面での名前, `Where.focus_key`, 文)"""
    # 講評は画面では1つの欄なので、1件にまとめる。`focus_key` は、刷れない字のある最初の部分
    parts = [(name, getattr(answer.overall, name)) for name, _ in OVERALL_KEYS]
    first = next((name for name, words in parts if _missing_glyphs(words)), "reply")
    return [("講評", OVERALL_FOCUS[first], "".join(words for _, words in parts)), ("生徒の氏名", "student_name", answer.student.name), ("添削者の姓", "grader_name", surname)]


def _text_missing(issue: Issue) -> tuple[tuple[str, str, str, str], FocusKey] | None:
    """指摘の文が何も書かれていなければ、それを言う検査。書く欄は1つなので、どこか1か所に文があればよい。"""
    if issue.kind == "判読できない" or any(t.strip() for t in printed_text(issue).values()):
        return None
    return ("ISSUE_TEXT_MISSING", "stop", "文が書かれていない指摘があります。", "指摘の欄に文を書いてください。"), "issue.on_answer"


def _glyph_checks(answer: Answer, surname: str) -> list[Check]:
    """人が書いた、刷る文にある刷れない字。編集の検査と、組版が止まったときの説明で同じ物を使う。"""
    names = _Names(answer, {}, {})
    found = [(printed_text(i).values(), "", names.at(i)) for i in answer.issues if i.kind != "判読できない"]
    found += [((c.body,), "短評に", {"question_id": c.question_id}) for c in answer.comments]
    found += [((words,), f"{place}に", {"focus_key": focus_key}) for place, focus_key, words in _named_inputs(answer, surname)]
    return [_check("MISSING_GLYPH", "stop", f"{place}刷れない字があります: {' '.join(missing)}", "別の字に書き直してください。", answer.id, **where)
            for words, place, where in found if (missing := _missing_glyphs("".join(words)))]


def _name_required(answer: Answer, detail: str | None = None) -> Check:
    return _check("STUDENT_NAME_REQUIRED", "stop", "生徒の氏名が空です。", "氏名を入れてください。", answer.id, detail=detail, focus_key="student_name")


def measure_overall(answer: Answer, overall: OverallComment, return_form: str = "まとめた形") -> OverallMeasure:
    """講評が何行になるか。字の大きさ・箱・折り返しは、組版と同じ道具で測る。"""
    field = next((f for f in answer.fields if f.role == "overall" and not f.deleted), None)
    if field is None:
        raise StudioError("FIELD_REQUIRED", "講評欄の枠がありません。", "「枠を直す」で講評欄を囲んでください。", where={"answer_id": answer.id})
    texts = [getattr(overall, name) for name, _ in OVERALL_KEYS]
    text = printable("".join(t for t in texts if t.strip()))
    material, parts = engine_module("読み取りの材料を作る"), engine_module("赤入れ部品")
    printed = engine_module("まとめた形").講評の言い方(text) if return_form == "まとめた形" else text
    with PDF_LOCK:
        box = material.講評の箱(sheet_box(field), answer.page_width_pt, answer.page_height_pt)
        lines = len(parts.折り返す(printed, _print_font(), material.講評の字, box.width)) if printed else 0
        capacity = max(0, int(box.height // material.講評の行送り))
    return OverallMeasure(lines=lines, capacity=capacity, chars=len(re.sub(r"\s", "", text)), overflow=lines > capacity)


def overall_that_fits(answer: Answer) -> OverallComment:
    """欄に入る行までの講評。長すぎる間も、ほかの赤入れを紙に出し続けるため（書き出しは OVERALL_OVERFLOW で止まる）。"""
    whole = answer.overall
    if not any(f.role == "overall" and not f.deleted for f in answer.fields):
        return whole
    fits = lambda o: not any(measure_overall(answer, o, form).overflow for form in ("まとめた形", "今の形"))  # noqa: E731
    if fits(whole):
        return whole

    def cut(length: int) -> OverallComment:
        parts = {}
        for name, _ in OVERALL_KEYS:
            text = getattr(whole, name)
            parts[name], length = text[:length], length - len(text[:length])
        last = next((n for n, _ in reversed(OVERALL_KEYS) if parts[n].strip()), None)
        return OverallComment(**{**parts, **({last: parts[last].rstrip() + "…"} if last else {})})
    low, high = 0, sum(len(getattr(whole, name)) for name, _ in OVERALL_KEYS)
    while high - low > 1:
        middle = (low + high) // 2
        low, high = (middle, high) if fits(cut(middle)) else (low, middle)
    return cut(low)


def overlapping(issues: list[Issue]) -> list[tuple[Issue, Issue]]:
    """下線が重なって、エンジンが紙全体を止める2つの組。"""
    lined = [i for i in issues if i.target.type == "spans" and i.target.mark == "underline"]

    def crossed(s, t) -> bool:
        overlap = min(s.x1, t.x1) - max(s.x0, t.x0)
        inside = (s.x0 <= t.x0 and t.x1 <= s.x1) or (t.x0 <= s.x0 and s.x1 <= t.x1)
        return s.line == t.line and overlap > 0.003 and (inside or overlap > min(s.x1 - s.x0, t.x1 - t.x0) / 3)
    places = lambda i: [(s.line, s.x0, s.x1) for s in i.target.spans]
    return [(a, b) for n, a in enumerate(lined) for b in lined[n + 1:]
            if a.target.field_id == b.target.field_id and places(a) != places(b)        # 同じ範囲の2つは、1本の下線に並べて刷る
            and any(crossed(s, t) for s in a.target.spans for t in b.target.spans)]


def lines_that_fit(answer: Answer) -> Answer:
    """重なった下線を、両方を含む1本にそろえた写し。直すまでの間も、赤入れを紙に出し続けるため（書き出しは SPAN_OVERLAP で止まる）。"""
    if not overlapping(answer.issues):
        return answer
    shown = answer.model_copy(update={"issues": [i.model_copy(deep=True) for i in answer.issues]})
    groups = {i.id: [i] for i in shown.issues}
    while pairs := overlapping(shown.issues):
        a, b = pairs[0]
        group = groups[a.id] if groups[a.id] is groups[b.id] else groups[a.id] + groups[b.id]
        rows: dict[int, Span] = {}
        for span in (s for i in group for s in i.target.spans):
            row = rows.setdefault(span.line, span.model_copy())
            chars = (min(row.chars[0], span.chars[0]), max(row.chars[1], span.chars[1])) if row.chars and span.chars else None
            row.x0, row.x1, row.chars = min(row.x0, span.x0), max(row.x1, span.x1), chars
        for i in group:
            groups[i.id] = group
            i.target = i.target.model_copy(update={"text": "", "spans": [rows[n].model_copy() for n in sorted(rows)]})
    return shown


# エンジンの文の中の、利用者には意味の取れない参照（決まりの番号・手順書の場所など）
_INTERNAL = re.compile(r"(?:[DR]-\d+(?: 案\w)?|C5 案\d+|手引き ?[^（）・。]*|手順書[^（）・。]*|完成PDFの確認で見る|画像で見る)")


def _plain(text: str) -> str:
    text = _INTERNAL.sub("", text).replace("刷った減点の和と小計が合わない", "印字した減点の合計と小計が一致しません")
    text = re.sub(r"[・。]+(?=[・。）])", "", text)
    text = re.sub(r"（[・。\s]+", "（", text)
    return text.replace("（）", "")


@dataclass
class _Names:
    """検査の文の頭に付ける名札（「問4-1（ア）」など）と、エンジンの番号からの逆引き。"""
    answer: Answer
    titles: dict[str, str]                                              # 設問ID → 画面と同じ設問の名前
    owner: dict[str, str]                                               # 採点基準の項目ID → 設問ID
    marks: dict[str, str] = dc_field(default_factory=dict)              # Issue.id → （ア）
    surname: str = ""                                                   # 添削者の姓
    issue_of: dict[str, str] = dc_field(default_factory=dict)           # エンジンの指摘ID → Issue.id

    @classmethod
    def of(cls, assignment: Assignment, answer: Answer, surname: str = "", issue_of: dict[str, str] | None = None) -> _Names:
        return cls(answer, {q.id: q.title or f"問{q.id}" for q in assignment.questions},
                   {i.id: q.id for q in assignment.questions for i in q.items}, surname=surname, issue_of=issue_of or {})

    def question(self, question_id: str) -> str:
        return self.titles.get(question_id, f"問{question_id}")

    def issue(self, issue: Issue) -> str:
        if issue.id in self.marks:
            return self.question(issue.question_id) + self.marks[issue.id]
        same = [i.id for i in self.answer.issues if i.question_id == issue.question_id]      # 点が数えられず、記号がまだない
        return f"{self.question(issue.question_id)}の{same.index(issue.id) + 1}つ目の指摘"

    def at(self, issue: Issue) -> dict:
        field = next((f for f in self.answer.fields if f.id == issue.target.field_id and not f.deleted), None)
        return {"question_id": issue.question_id, "issue_id": issue.id, "field_id": issue.target.field_id, "page": field.page if field else None}

    def label(self, check: Check) -> Check:
        """どの指摘・設問・枠の話かを、文の頭に付ける。"""
        w = check.where
        issue = next((i for i in self.answer.issues if i.id == w.issue_id), None)
        field = next((f for f in self.answer.fields if f.id == w.field_id), None)
        if issue is not None:
            name = self.issue(issue)
        elif field is not None:
            role = "解答欄" if field.role == "answer" else SHEET_ROLES[field.role]
            name = f"{self.question(field.question_id)} {role}" if field.question_id else role
        elif w.question_id is not None:
            name = self.question(w.question_id)
        else:
            return check
        return check.model_copy(update={"message": f"{name}: {check.message}"})

    def from_engine(self, code: str, text: str, fix: str) -> Check:
        """「<番号>: 文」の形のエンジンの警告。番号を名札と `where` に直す。"""
        by_id = {i.id: i for i in self.answer.issues}
        issues = {mark: by_id[i] for mark, i in self.issue_of.items() if i in by_id}
        head, colon, body = text.partition(": ")
        where: dict = {}
        names = []
        for part in re.split(r"( と |・)", head) if colon else []:
            if part in issues:
                where = where or self.at(issues[part])
                part = self.issue(issues[part])
            elif part in self.titles or part in self.owner:
                question_id = part if part in self.titles else self.owner[part]
                where = where or {"question_id": question_id}
                part = self.question(question_id)
            names.append(part)
        message = f"{''.join(names)}: {_plain(body)}" if where else _plain(text)
        return _check(code, "warn", message, fix, self.answer.id, **where)


def _missing_frames(assignment: Assignment, answer: Answer) -> list[Check]:
    """組むのに要る枠がない。"""
    active = [f for f in answer.fields if not f.deleted]
    lack = lambda label, **where: _check("FIELD_REQUIRED", "stop", f"{label}の枠がありません。", "「枠を直す」で囲んでください。", answer.id, **where)
    out = [lack(label, question_id=q.id) for q in assignment.questions for role, label in (("answer", "解答欄"), ("number", "小問番号"))
           if not any(f.role == role and f.question_id == q.id for f in active)]
    return out + [lack(label) for role, label in (("total", "総得点欄"), ("overall", "講評欄")) if not any(f.role == role for f in active)]


def edit_checks(assignment: Assignment, answer: Answer, settings: Settings) -> list[Check]:
    """組まずに分かる検査（契約書 §3.5 の「編集」）。文の頭に、どの指摘・設問の話かを付けて返す。

    止めるのは、返却PDF が正しく作れないときと、書き忘れだけ。人が書いた文の言い回しと長さは見ない。
    """
    out = _missing_frames(assignment, answer)
    ready: list[Check] = []         # 名札がもう付いている物

    def add(code: str, severity: str, message: str, fix: str, **where) -> None:
        out.append(_check(code, severity, message, fix, answer.id, **where))

    active = [f for f in answer.fields if not f.deleted]
    for q in assignment.questions:
        boxes = [f for f in active if f.role == "score" and f.question_id == q.id]
        if len(boxes) > 1:      # 用紙の小問より設問が少ないときなど。エンジンは、設問の得点欄の全部に小計を刷る
            add("SCORE_WARNING", "warn", f"得点欄が {len(boxes)} か所あり、全部に同じ小計を刷ります。",
                "設問の数を用紙の小問に合わせるか、いらない得点欄の枠を消してください。", question_id=q.id, page=boxes[1].page)
    for f in active:
        if not f.confirmed:
            add("LAYOUT_UNCONFIRMED", "stop", "確かめていない枠があります。", "枠を確かめて確定してください。",
                page=f.page, question_id=f.question_id, field_id=f.id)

    fields = {f.id: f for f in active}
    for issue in answer.issues:
        field = fields.get(issue.target.field_id)
        at = {"question_id": issue.question_id, "issue_id": issue.id, "field_id": issue.target.field_id,
              "page": field.page if field else None}
        if missing := _text_missing(issue):
            add(*missing[0], **at, focus_key=missing[1])
        if issue.needs_position_check:
            add("POSITION_CHECK_REQUIRED", "stop", "行が変わったので、下線の確認が要ります。", "下線を引き直すか、今の位置で保存してください。", **at)

    for a, b in overlapping(answer.issues):
        field = fields.get(a.target.field_id)
        add("SPAN_OVERLAP", "stop", "2つの指摘の下線が重なっています。", "範囲を分けるか、同じ範囲にそろえてください。",
            question_id=a.question_id, issue_id=b.id, other_issue_id=a.id, field_id=a.target.field_id, page=field.page if field else None)

    out += _glyph_checks(answer, settings.grader_surname)
    if missing := _missing_glyphs(answer.student_message):      # 返却PDF には刷らないので、書き出しは止めない
        add("MISSING_GLYPH", "warn", f"生徒からの一言に刷れない字があります: {' '.join(missing)}",
            "一言は返却 PDF に刷らないので、このまま書き出せます。講評で引くときは、別の字に替えてください。", focus_key="student_comment")
    if not any(getattr(answer.overall, name).strip() for name, _ in OVERALL_KEYS):
        add("OVERALL_EMPTY", "warn", "講評が空です。", "答案の講評欄を押すと書けます。")
    if any(f.role == "overall" for f in active):
        size = measure_overall(answer, answer.overall, settings.return_form)
        if size.overflow:
            add("OVERALL_OVERFLOW", "stop", f"講評が {size.lines} 行あります（入るのは {size.capacity} 行）。", "講評を短くしてください。")
    if not answer.student.name.strip():
        out.append(_name_required(answer))
    if not settings.grader_surname.strip():
        add("GRADER_REQUIRED", "stop", "添削者の姓が空です。", "設定で姓を入れてください。")

    names = _Names.of(assignment, answer)
    for question_id, message in point_mismatches(assignment):
        add("SCORE_WARNING", "warn", message, "「設問と配点を直す」で配点を確かめてください。このままでも採点はできます。", question_id=question_id)
    for question_id, issue, message in excess_points(assignment, answer):
        add("INVALID_DEDUCTION", "stop", message, "点か区分を選び直してください。", **(names.at(issue) if issue else {"question_id": question_id}))
    if assignment.questions:
        try:
            score = score_answer(assignment, answer)
        except StudioError as e:        # 数えられない理由も検査の1つとして見せる（ほかの検査は残す）
            where = {k: v for k, v in (e.where or {}).items() if k != "answer_id"}
            if not any(c.code == e.code and c.where.issue_id == where.get("issue_id") for c in out):
                add(e.code, "stop", e.message, e.fix, **where)
        else:
            names.marks = score.marks
            names.issue_of = {mark: i.id for mark, i in _marked(resolve(assignment, answer), answer).items()}
            ungraded, unmarked = set(score.ungraded_item_ids), set(unmarked_questions(assignment, answer))
            for q in assignment.questions:
                if q.id in unmarked:
                    add("UNGRADED_ITEM", "stop", "まだ採点していない設問です。", "正しければ、答案の得点欄の所で○を選んでください。", question_id=q.id)
                for _ in (i for i in q.items if i.id in ungraded):
                    add("UNGRADED_ITEM", "stop", "まだ採点していない項目があります。", "答案の得点欄の所で、○か×（加点は点）を選んでください。", question_id=q.id)
            ready = [names.from_engine("SCORE_WARNING", w, "点が正しいか確かめてください。") for w in score.warnings
                     if "区分の満点の和が設問の満点を" not in w]        # 配点の合計が合わないことは、上で言ってある
    return [names.label(c) for c in out] + ready


# ---------------------------------------------------------------- 組版

@dataclass
class BuildOutput:
    """1回の組版の結果。`build.status` が `succeeded` のときだけ `pdf` がある。"""
    build: Build
    folder: Path                # 返却.pdf・配置.json・段.json・続き.json のある答案フォルダ
    pdf: Path | None


def _package_root() -> Path:
    """`python -m <package>.engine_adapter` で読めるようにするフォルダ。"""
    return Path(__file__).resolve().parents[len(__package__.split("."))]


def _worker_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in ("ZEN_FONT", "PYTHONSTARTUP")}
    return env | {"PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1",
                  "PYTHONWARNINGS": "ignore",     # `-W` は孫（続きのページ）に届かない。ライブラリの警告が止めた理由を隠すのを防ぐ
                  "PYTHONPATH": os.pathsep.join(filter(None, [str(_package_root()), os.environ.get("PYTHONPATH", "")]))}


def warm_engine_start() -> None:
    """組版の道具を先に温めておく。使えない環境では何もしない。"""
    warm_engine.shared(_worker_env()).start()


def _run_worker(folder: Path, surname: str, form: str, timeout: float, cancel: threading.Event | None) -> str | None:
    """別のプロセスで組む。戻り値は、結果のファイルがないときの理由（`timeout`・`crashed`・`cancelled`）。"""
    options = {"surname": surname, "form": form}
    job = warm_engine.shared(_worker_env()).submit(folder, options)
    if job is None:
        return _run_cold(folder, options, timeout, cancel)
    deadline = time.monotonic() + timeout
    while not job.ended.wait(0.05):
        reason = "cancelled" if cancel is not None and cancel.is_set() else "timeout" if time.monotonic() > deadline else None
        if reason is not None:
            job.kill()
            return reason
    if job.lost and not (folder / RESULT_FILE).is_file():
        return _run_cold(folder, options, max(1.0, deadline - time.monotonic()), cancel)
    return None if (folder / RESULT_FILE).is_file() else "crashed"


def _run_cold(folder: Path, options: dict, timeout: float, cancel: threading.Event | None) -> str | None:
    """温めた道具が使えないとき。1件のために起動する。"""
    process = subprocess.Popen([sys.executable, "-B", "-W", "ignore", "-m", f"{__package__}.engine_adapter", "--worker", str(folder)],
                               stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               env=_worker_env(), start_new_session=True)
    try:
        process.stdin.write(json.dumps(options).encode())      # 姓を引数の一覧に出さない
        process.stdin.close()
        deadline = time.monotonic() + timeout
        while True:
            try:
                process.wait(0.1)
                break
            except subprocess.TimeoutExpired:
                if cancel is not None and cancel.is_set():
                    return "cancelled"
                if time.monotonic() > deadline:
                    return "timeout"
    except BrokenPipeError:
        process.wait()
    finally:
        if process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGKILL)      # 続きのページの孫プロセスごと止める
            except ProcessLookupError:
                pass
            process.wait()
    return None if (folder / RESULT_FILE).is_file() else "crashed"


_NOT_MADE = "返却PDF を作れませんでした。入力は残っています。"
_CRASHED = ("BUILD_CRASHED", "stop", "組版が途中で終わりました。入力は残っています。", "もう一度試し、続くときは直前の変更を戻してください。")

# エンジンの止めの文 → 画面の文。上から順に見る（せまい言い方を先に置く）。
_STOPS = tuple((re.compile(pattern), *rest) for pattern, *rest in (
    (r"総得点の下に", "NO_ROOM_FOR_MARK", "総得点欄に、点を書く場所がありません。", "総得点欄の枠を確かめてください。"),
    (r"添削者の姓の下に", "NO_ROOM_FOR_MARK", "添削者欄に、姓を書く場所がありません。", "添削者欄の枠を確かめてください。"),
    (r"小計の字の置き場がない", "NO_ROOM_FOR_MARK", "得点欄に、小計を書く場所がありません。", "得点欄の枠を確かめてください。"),
    (r"通しのページ番号", "NO_ROOM_FOR_MARK", "用紙の右下に、ページ番号を書く場所がありません。", "右下の余白に書き込みがないか確かめてください。"),
    (r"説明の置き場がない", "NO_ROOM_FOR_MARK", "説明を書く場所がありません。", "説明を短くしてください。"),
    (r"置き場がない", "NO_ROOM_FOR_MARK", "記号と点数を置く場所がありません。", "指摘の範囲を変えるか、答案全体への指摘にしてください。"),
    (r"下線の重なり", "SPAN_OVERLAP", "2つの指摘の下線が重なっています。", "範囲を分けるか、同じ範囲にそろえてください。"),
    (r"講評が欄に入らない", "OVERALL_OVERFLOW", "講評が欄に入りません。", "講評を短くしてください。"),
    (r"講評の字が.*にかかる", "ENGINE_STOP", "講評が、用紙の線にかかります。", "講評欄の枠を確かめてください。"),
    (r"小問番号の枠がない", "FIELD_REQUIRED", "小問番号の枠がありません。", "「枠を直す」で囲んでください。"),
    (r"読めない字の印", "ENGINE_STOP", "読めない字の印を、正しく刷れません。", "指摘の範囲に、印をまるごと含めるか外してください。"),
    (r"容量", "ENGINE_STOP", "返却PDF が大きすぎます（4MB まで）。", "容量の小さい PDF で取り込み直してください。"),
    (r"\[見出し\]", "ENGINE_STOP", "続きのページの見出しを、正しく刷れません。", "氏名と講座名を確かめ、長いときは短くしてください。"),
    (r"はみ出し|重なり|ページまたぎ|\[戻る\]|余白の外|余白に出る|欄の枠に入る|行が数えたより多い|筆跡", "ENGINE_STOP",
     "説明か記号が、紙に収まりません。", "説明を短くするか、指摘の範囲を変えてください。"),
    (r"字体.*見つからない|Zen Maru Gothic Medium が見つからない", "ENGINE_STOP", "組版に使う字体が見つかりません。", "engine フォルダを確かめてください。"),
))
_NO_NAME = re.compile(r"\[見出し\] 氏名: 読み取りに記名がなく")
_NO_GLYPH = re.compile(r"\[字の欠け\]|Zen Maru Gothic にない|フォントにない")


def _stop_place(message: str, names: _Names, issue_of: dict[str, str]) -> dict:
    """止めの文に出てくるエンジンの番号から、直す場所を割り出す。分からなければ空。"""
    answer = names.answer
    issues = {i.id: i for i in answer.issues}
    fields = {f.id: f for f in answer.fields if not f.deleted}
    tokens = [t for t in re.split(r"[\s:「」、（）]+", re.sub(r"^\[.*?\]", "", message)) if t]
    for token in tokens:
        if issue_of.get(token) in issues:
            return names.at(issues[issue_of[token]])
    for before, token, after in zip(["", *tokens], tokens, [*tokens[1:], ""]):
        if after.startswith("ページ"):          # 「3 ページ: …」は設問の番号ではない
            continue
        if before in ("答案", "欄") and token in fields:
            return {"field_id": token, "question_id": fields[token].question_id, "page": fields[token].page}
        if token in names.titles and (before in ("", "設問", "答案", "問題", "小問", "説明", "短評") or before.endswith("枚目")):
            return {"question_id": token}
    return {}


def _glyph_stop(message: str, assignment: Assignment, names: _Names, where: dict) -> Check:
    """刷れない字の止め。どの字が、どこに書いてあるかを探して言う。"""
    answer = names.answer
    chars = re.findall(r"「(.)」\(U\+", message, re.DOTALL)
    if not chars and (m := re.search(r"講評の字 (.+?) が", message)):
        chars = m[1].split("・")
    has = lambda *texts: any(c in printable(t) for c in chars for t in texts)
    question = where.get("question_id")
    here = lambda question_id: question in (None, question_id)
    place, fix = "", "別の字に書き直してください。"
    if "issue_id" in where:
        place = "説明に"
    elif issue := next((i for i in answer.issues if here(i.question_id) and has(*printed_text(i).values())), None):
        place, where = "説明に", names.at(issue)
    elif comment := next((c for c in answer.comments if here(c.question_id) and has(c.body)), None):
        place, where = "短評に", {"question_id": comment.question_id}
    elif field := next((f for f in answer_fields(answer) if here(f.question_id) and has(*(r.text or "" for r in f.rows))), None):
        place, where = "答案の打ち込みに", {"question_id": field.question_id, "field_id": field.id, "page": field.page}
    elif prompt := next((q for q in assignment.questions if here(q.id) and has(q.prompt)), None):
        place, where, fix = "問題文に", {"question_id": prompt.id}, "課題の問題文を直してください。"
    elif named := next((x for x in _named_inputs(answer, names.surname) if has(x[2])), None):
        place, where = f"{named[0]}に", {"focus_key": named[1]}
    elif has(assignment.course):
        place, fix = "講座名に", "課題の講座名を直してください。"
    shown = " ".join(c if c.isprintable() else f"U+{ord(c):04X}" for c in dict.fromkeys(chars))
    return _check("MISSING_GLYPH", "stop", f"{place}刷れない字があります{': ' + shown if shown else '。'}", fix, answer.id, detail=message, **where)


def _engine_stop(message: str, assignment: Assignment, names: _Names, issue_of: dict[str, str], form: str, *, made: bool = False) -> Check:
    """エンジンの止めの文を、画面の文と `code` と場所に直す。元の文は `detail` にだけ残す。

    made: 返却PDF はできていて、仕上がりの検査で止まったとき。
    """
    where = _stop_place(message, names, issue_of)
    if _NO_GLYPH.search(message):
        return _glyph_stop(message, assignment, names, where)
    if _NO_NAME.search(message):
        return _name_required(names.answer, message)
    for pattern, code, text, fix in _STOPS:
        if pattern.search(message):
            return _check(code, "stop", text, fix, names.answer.id, detail=message, **where)
    text, fix = "返却PDF の仕上がりに問題があります。" if made else _NOT_MADE, "書いた内容と枠を確かめて、もう一度試してください。"
    if "続く先がない" in message:
        # 「今の形」は、決まりも理由も刷らない指摘（うっかり・判読できない・白紙）だけの設問を組めない
        text = "「今の形」では、説明のない指摘（うっかり・判読できない・白紙）だけの設問を組めません。"
        fix = ("設定の返却の形を「まとめた形」にしてください。" if form == "今の形" else
               "「まとめた形」に入りきらず「今の形」で組み直しています。講評と説明を短くしてください。")
    return _check("ENGINE_STOP", "stop", text, fix, names.answer.id, detail=message, **where)


def _needs_transcription(answer: Answer, continued: dict) -> list[str]:
    """伏せ字が刷られた設問。続きのページには紙の切り抜きを載せるので、ふつうは空（最後の見張り）。"""
    waiting = {f.question_id for f in answer_fields(answer) if f.content != "空欄" and any(r.text is None for r in f.rows)}
    sent = [q for page in continued.get("ページ", []) for q in page.get("設問", [])]
    # 設問を割り出せないときも、書き出させない
    return [q for q in dict.fromkeys(sent) if q in waiting] or sorted(waiting)


def _mark_boxes(pdf_sizes: list[tuple[float, float]], placement: dict, continued: dict, issue_of: dict[str, str]) -> list[MarkBox]:
    """指摘の箱を、返却PDF のページ番号とページ割合に直す。"""
    inserted = [p["原本ページ"] for p in continued.get("ページ", [])]
    found = [(x["指摘ID"], x["ページ"] + sum(o < x["ページ"] for o in inserted), x["箱"]) for x in placement["指摘"]]
    found += [(b["指摘ID"], p["番号"], b["箱"]) for p in continued.get("ページ", []) for b in p.get("箱", []) if b.get("指摘ID")]
    out = []
    for mark, page, box in found:
        if mark in issue_of and 1 <= page <= len(pdf_sizes):
            w, h = pdf_sizes[page - 1]
            out.append(MarkBox(issue_id=issue_of[mark], page=page, box=(box[0] / w, box[1] / h, box[2] / w, box[3] / h)))
    return out


def _printed_letters(page: pymupdf.Page, box: list[float]) -> list[tuple[str, tuple[float, float, float, float], int]]:
    """箱の中の黒い字（字・場所・行の番号）。記号の赤と、欄の名の灰は除く。"""
    out = []
    lines = [line for block in page.get_text("rawdict", clip=pymupdf.Rect(box) + (-1, -1, 1, 1))["blocks"] for line in block.get("lines", [])]
    for n, line in enumerate(lines):
        for span in line["spans"]:
            red, green, blue = pymupdf.sRGB_to_rgb(span["color"])
            if max(red, green, blue) < 80:
                out += [(c["c"], c["bbox"], n) for c in span["chars"] if not c["c"].isspace()]
    return out


def _answer_runs(page: pymupdf.Page, box: list[float], fields: list[Field]) -> list[NextPageRun]:
    """文字で刷った「あなたの答案」の字が、打った文の何行目の何字目か。紙の上でなぞって、下線を直すのに使う。"""
    typed = [(f.id, n, i, c) for f in fields for n, row in enumerate(f.rows) for i, c in enumerate(printable(row.text or "")) if not c.isspace()]
    printed = _printed_letters(page, box)
    w, h = page.rect.width, page.rect.height
    runs: list[NextPageRun] = []
    last = None
    for m in difflib.SequenceMatcher(None, [t[3] for t in typed], [p[0] for p in printed], autojunk=False).get_matching_blocks():
        for k in range(m.size):
            (field_id, line, at, _), (_, (x0, y0, x1, y1), row) = typed[m.a + k], printed[m.b + k]
            run = runs[-1] if runs and last == (field_id, line, row) else None
            missing = at - run.start - len(run.edges) + 1 if run else 0      # 間の空白
            if run and (0 < missing <= 3 or missing == 0 and x0 / w - run.edges[-1] < 0.004):      # 間に記号が入った所では分ける
                run.edges[-1:] = [run.edges[-1] + (x0 / w - run.edges[-1]) * i / max(1, missing) for i in range(missing)] + [x0 / w, x1 / w]
            else:
                runs.append(NextPageRun(field_id=field_id, line=line, start=at, y0=y0 / h, y1=y1 / h, edges=[x0 / w, x1 / w]))
            last = (field_id, line, row)
    return runs


def _next_page(doc: pymupdf.Document, answer: Answer, continued: dict) -> list[NextPageAnswer]:
    """続きのページの、題と「あなたの答案」の場所。画面で押して、題と答案の文を書くのに使う。"""
    out = []
    for page in continued.get("ページ", []):
        number = page["番号"]
        if not 1 <= number <= len(doc):
            continue
        sheet = doc[number - 1]
        w, h = sheet.rect.width, sheet.rect.height
        part = lambda b: (b[0] / w, b[1] / h, b[2] / w, b[3] / h)
        for box in page.get("箱", []):
            if box["種類"] != "頭":
                continue
            shown = (box.get("答案") or {}).get("箱")
            # 1行でも打っていない欄は、手書きの切り抜きで載る
            fields = [f for f in fields_from_top(answer) if f.question_id == box["設問ID"] and f.content != "空欄" and all(r.text is not None for r in f.rows)]
            x0, y0, x1, y1 = box["箱"]
            out.append(NextPageAnswer(question_id=box["設問ID"], page=number,
                                      title=part((x0, y0, x1, max(y0 + 8, shown[1] - 16) if shown else y1)), answer=part(shown) if shown else None,
                                      runs=_answer_runs(sheet, shown, fields) if shown else []))
    return out


def _next_total(doc: pymupdf.Document, originals: int) -> NextPageTotal | None:
    """別紙の最後の1枚の「合計得点 44/50点」の、44 の場所と、すぐ左の地の色。"""
    if len(doc) <= originals:
        return None
    page = doc[-1]
    for block in page.get_text("rawdict")["blocks"]:
        for line in block.get("lines", []):
            chars = [c for span in line["spans"] for c in span["chars"]]
            found = re.search(r"合計得点\s*(\d+)/", "".join(c["c"] for c in chars))
            if not found:
                continue
            boxes = [pymupdf.Rect(c["bbox"]) for c in chars[found.start(1):found.end(1)]]
            x0, y0, x1, y1 = boxes[0].x0, boxes[0].y0, boxes[-1].x1, boxes[0].y1
            pixel = page.get_pixmap(clip=pymupdf.Rect(x0 - 1.5, y0, x0 - 0.5, y0 + 1), alpha=False).pixel(0, 0)
            w, h = page.rect.width, page.rect.height
            return NextPageTotal(page=len(doc), box=(x0 / w, y0 / h, x1 / w, y1 / h), paper="#%02x%02x%02x" % pixel[:3])
    return None


def _is_printed(sentence: str, printed: str) -> bool:
    """1文が刷られているか。続きのページの境目では、見出しをはさんで2つに分かれる。"""
    return sentence in printed or any(sentence[:n] in printed and sentence[n:] in printed for n in range(1, len(sentence)))


def _dropped_checks(answer: Answer, folder: Path, printed: str, names: _Names, issue_of: dict[str, str]) -> list[Check]:
    """人が書いた文のうち、返却PDF に出ていない物。道具が文を省いても、黙って返さないための最後の見張り。"""
    unread = engine_module("読めない字").刷る形
    squeeze = lambda text: re.sub(r"\s", "", unread(text)[0]) if text else ""
    printed = squeeze(printed)
    missing = lambda *texts: any(not _is_printed(part, printed) for t in texts for part in re.findall(r"[^。]+。*", squeeze(t)))
    corrections = json.loads((folder / "赤入れ.json").read_text(encoding="utf-8"))
    issues = {i.id: i for i in answer.issues}
    found = []
    for c in corrections["指摘"]:
        on_page = missing(c.get("答案の上")) and (answer.writing_style != "従来" or not c.get("誤り") or missing(c["誤り"]))
        if on_page or missing((c.get("正しい考え") or {}).get("大前提"), c.get("理由"), c.get("手のつけ方"), c.get("直し方")):
            found.append(("説明", names.at(issues[issue_of[c["指摘ID"]]])))
    found += [("短評", {"question_id": c["設問ID"]}) for c in corrections["短評"] if missing(c.get("本文"))]
    return [names.label(_check("TEXT_NOT_PRINTED", "stop", f"{what}の一部が、返却PDF に入りませんでした。", "文を短くしてください。", answer.id, **where))
            for what, where in found]


def _collect(build: Build, assignment: Assignment, answer: Answer, folder: Path, issue_of: dict[str, str], surname: str) -> Build:
    """子プロセスの結果を `Build` に直す。"""
    names = _Names.of(assignment, answer, surname, issue_of)
    result = json.loads((folder / RESULT_FILE).read_text(encoding="utf-8"))
    if not result["ok"]:
        # 説明のない指摘だけの設問では、エンジンが途中で終わることがある
        missing = [names.label(_check(*lack[0], answer.id, **names.at(i), focus_key=lack[1]))
                   for i in answer.issues if (lack := _text_missing(i))]
        if result["crashed"]:
            crash = _check(*_CRASHED, answer.id, detail=result["detail"])
            return _failed(build, [missing[0].model_copy(update={"detail": result["detail"]}), *missing[1:]] if missing else [crash])
        # エンジンは最初の止めで終わり、直す入力欄まで言わないことがある。書いてある文の刷れない字を先に言う
        glyphs = _glyph_checks(answer, surname)
        stops = [_engine_stop(text, assignment, names, issue_of, build.return_form) for text in result["stops"]]
        if any(c.where.focus_key == "student_name" for c in glyphs):        # 氏名の字が刷れないと、見出しも合わない
            stops = [c for c in stops if not (c.detail or "").startswith("[見出し]")]
        # 同じ話は最初の1件。刷れない字は、言い方が違っても場所が同じなら同じ話
        key = lambda c: (c.code, c.where.model_dump_json() if c.code == "MISSING_GLYPH" else c.message, c.where.issue_id)
        found = [*(names.label(c) for c in glyphs), *missing, *(names.label(c) for c in stops)]
        first: dict[tuple, Check] = {}
        for c in found:
            first.setdefault(key(c), c)
        checks = list(first.values())
        checks[0] = checks[0].model_copy(update={"detail": result["detail"]})
        return _failed(build, checks)
    read = lambda name: json.loads((folder / name).read_text(encoding="utf-8"))
    placement, continued = read("配置.json"), read("続き.json")
    with PDF_LOCK, pymupdf.open(folder / "返却.pdf") as doc:
        sizes = [(p.rect.width, p.rect.height) for p in doc]
        printed = "".join(p.get_text() for p in doc)
        next_total = _next_total(doc, len(doc) - len(continued.get("ページ", [])))
        next_page = _next_page(doc, answer, continued)
    leaked = UNREAD in printed
    names.marks = {issue_of[k]: v for k, v in placement["記号"].items() if k in issue_of}
    checks, degraded = [], False
    for level, text in placement["検査の結果"]:
        if level == "止める":
            checks.append(names.label(_engine_stop(text, assignment, names, issue_of, build.return_form, made=True)))
        elif text.startswith("まとめた形で組めず"):
            degraded = True
            checks.append(_check("LAYOUT_DEGRADED", "stop", "「まとめた形」に収まらず、別の形で組みました。",
                                 "長い説明を短くするか、設定で返却の形を変えてください。", answer.id, detail=text))
        # ほかは置き方の覚え書き（引き出し線で置いた・薄い字に近い・欄の行が余っているなど）。人が直せる物ではないので、配置.json にだけ残す
    checks += _dropped_checks(answer, folder, printed, names, issue_of)
    checks += [names.label(_check("TEXT_ONLY_ON_NEXT_PAGE", "warn", "説明が全部、続きのページに行きました。答案のページには記号と点だけが出ます。",
                                  "答案のページにも出したいときは、説明を短くしてください。", answer.id, question_id=m.group(1)))
               for note in placement.get("印", []) if (m := re.match(r"(.+?): 説明の空きがなく", str(note)))]
    waiting = _needs_transcription(answer, continued) if leaked else []
    checks += [names.label(_check("NEEDS_TRANSCRIPTION", "stop", "続きのページに載る答案が、まだ打ち込まれていません。",
                                  "この設問の答案を打ち込むか、説明を短くしてください。", answer.id, question_id=q)) for q in waiting]
    return build.model_copy(update={
        "status": "succeeded", "degraded": degraded, "page_count": len(sizes), "needs_transcription": waiting, "checks": checks,
        "marks": names.marks,
        "mark_boxes": _mark_boxes(sizes, placement, continued, issue_of), "next_page": next_page, "next_total": next_total, "finished_at": now()})


def _failed(build: Build, checks: list[Check]) -> Build:
    """`error` は最初の1件。"""
    first = checks[0]
    error = StudioError(first.code, first.message, first.fix, where=first.where.model_dump(), detail=first.detail).to_api_error()
    return build.model_copy(update={"status": "failed", "checks": checks, "error": error, "finished_at": now()})


def _prune_builds(root: Path, keep: Path) -> None:
    others = sorted((p for p in root.iterdir() if p.is_dir() and p != keep), key=lambda p: p.stat().st_mtime, reverse=True)
    for path in others[KEEP_BUILDS - 1:]:
        shutil.rmtree(path, ignore_errors=True)


def build_answer(project: Project, answer: Answer, settings: Settings, normalized_pdf: Path, builds_dir: Path, *,
                 build_id: str | None = None, timeout: float = BUILD_TIMEOUT, cancel: threading.Event | None = None,
                 reuse: bool = True) -> BuildOutput:
    """返却PDF を組む。同じ入力の成功があれば、組まずにそれを返す。

    同じ答案の組版を並べて走らせないこと（作業フォルダの片づけがぶつかる）。`cancel` を立てると子プロセスごと止まる。
    """
    assignment = find_assignment(project, answer.assignment_id)
    documents = engine_documents(assignment, answer)
    digest = input_hash(documents, answer, settings)
    root = builds_dir / digest
    folder = root / "答案" / engine_answer_id(answer.id)
    issue_of = {mark: i.id for mark, i in _marked(resolve(assignment, answer), answer).items()}
    build = Build(id=build_id or str(uuid.uuid4()), answer_id=answer.id, answer_revision=answer.revision, input_hash=digest,
                  return_form=settings.return_form, status="running", degraded=False, page_count=None, needs_transcription=[],
                  checks=[], marks={}, mark_boxes=[], error=None, created_at=now(), finished_at=None)

    if frames := _missing_frames(assignment, answer):       # エンジンは、解答欄のない設問があると理由を言わずに終わる
        names = _Names.of(assignment, answer)
        return BuildOutput(_failed(build, [names.label(c) for c in frames]), folder, None)
    if not (reuse and _is_complete(folder)):
        shutil.rmtree(root, ignore_errors=True)
        pdf = normalized_pdf.read_bytes()
        if sha256(pdf) != answer.normalized_sha256:
            raise StudioError("SOURCE_CHANGED", "答案の PDF が受け取った時と違います。", "PDF を取り込み直してください。", status=500,
                              where={"answer_id": answer.id})
        private_dir(root)
        for name, content in {f"受領/{engine_answer_id(answer.id)}.pdf": pdf, **documents}.items():
            atomic_write(root / name, content)
        reason = _run_worker(folder, _surname(settings), settings.return_form, timeout, cancel)
        if reason == "cancelled":
            shutil.rmtree(root, ignore_errors=True)
            return BuildOutput(build.model_copy(update={"status": "superseded", "finished_at": now()}), folder, None)
        if reason is not None:
            check = (_check("BUILD_TIMEOUT", "stop", f"組版が {timeout:.0f} 秒で終わりませんでした。入力は残っています。", "もう一度試してください。", answer.id)
                     if reason == "timeout" else
                     _check(*_CRASHED, answer.id))
            return BuildOutput(_failed(build, [check]), folder, None)
    os.utime(root)
    build = _collect(build, assignment, answer, folder, issue_of, settings.grader_surname)
    if build.status == "succeeded":
        atomic_write(folder / INK_FILE, dump({**read_ink(folder, issue_of), "snapshot": _snapshot(lines_that_fit(answer))}))
    _prune_builds(builds_dir, root)
    return BuildOutput(build, folder, folder / "返却.pdf" if build.status == "succeeded" else None)


def _snapshot(answer: Answer) -> dict:
    """この組版に入れた中身。画面は、今の中身と違う指摘・短評・講評だけを「まだ反映していない」とみなす。"""
    keep = {"target", "kind", "deduction", "item_id", "section_id", "question_id", "text"}
    return {"issues": {i.id: i.model_dump(include=keep) for i in answer.issues},
            "comments": {c.question_id: c.body for c in answer.comments}, "overall": answer.overall.model_dump(),
            "nudges": [n.model_dump() for n in answer.nudges]}


def _is_complete(folder: Path) -> bool:
    """前の組版が成功していて、返却PDF がその時のままか。"""
    try:
        result = json.loads((folder / RESULT_FILE).read_text(encoding="utf-8"))
        return bool(result["ok"]) and all((folder / n).is_file() for n in OUTPUT_FILES) \
            and sha256((folder / "返却.pdf").read_bytes()) == result["sha256"]
    except (OSError, ValueError, KeyError):
        return False


# ---------------------------------------------------------------- 提出用の ZIP・書き出し

def _file_stem(source_name: str) -> str:
    return re.sub(r'[/\\:\x00-\x1f]', '', source_name)


def file_names(project: Project) -> dict[str, str]:
    """答案の ID → 書き出すファイルに使う元の名前。同じ `source_name` が2件以上あれば、画面と同じく出てくる順に (1)・(2) を付ける。

    書き出す分だけでなく案件の全部で数えるので、確認用・1件・ZIP のどれでも同じ番号になる。
    """
    total, seen = Counter(a.source_name for a in project.answers), Counter()
    names, used = {}, set()
    for a in project.answers:
        name = _file_stem(a.source_name)
        if total[a.source_name] > 1:
            seen[a.source_name] += 1
            name += f" ({seen[a.source_name]})"
        base, n = name, 1
        while _same_file(name) in used:         # 大文字小文字だけの違いや、元から「(1)」の付いた名前とぶつかるとき
            n += 1
            name = f"{base} ({n})"
        used.add(_same_file(name))
        names[a.id] = name
    return names


def _same_file(name: str) -> str:
    """ディスクの上で同じファイルになる名前は、同じ値になる。"""
    return unicodedata.normalize("NFC", name).casefold()


def submission_name(total: int, source_name: str) -> str:
    return f"{total}_{_file_stem(source_name)}.pdf"


def preview_name(source_name: str) -> str:
    """確認用。提出用（`<点>_<元の名前>.pdf`）と見比べられるように、元の名前で付ける。"""
    return f"確認_{_file_stem(source_name)}.pdf"


def write_submission_zip(entries: list[tuple[str, Path]], output: Path) -> Path:
    """PDF だけを平らに入れた ZIP。名前が重なれば作らない。書いた物を読み返して確かめてから公開する。"""
    if not entries:
        raise StudioError("VALIDATION_ERROR", "書き出す答案がありません。", "答案を選んでください。")
    seen = set()
    for name, _ in entries:
        key = _same_file(name)
        if key in seen:
            raise StudioError("DUPLICATE_FILE_NAME", "書き出すファイルの名前が重なっています。", "元のファイル名を変えて取り込み直してください。")
        seen.add(key)
    private_dir(output.parent)
    tmp = output.with_name(f".{output.name}.{uuid.uuid4().hex}.tmp")
    try:
        hashes = {}
        with open(os.open(tmp, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600), "w+b") as raw:
            with zipfile.ZipFile(raw, "w", zipfile.ZIP_DEFLATED) as archive:
                for name, path in entries:
                    content = path.read_bytes()
                    if not content.startswith(b"%PDF-"):
                        raise StudioError("ENGINE_STOP", "返却PDF が壊れています。", "もう一度組んでください。", status=500)
                    hashes[name] = sha256(content)
                    archive.writestr(zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0)), content, zipfile.ZIP_DEFLATED)
            raw.flush()
            os.fsync(raw.fileno())
        with zipfile.ZipFile(tmp) as archive:
            if archive.namelist() != [n for n, _ in entries] or any(sha256(archive.read(n)) != h for n, h in hashes.items()):
                raise StudioError("INTERNAL_ERROR", "ZIP を正しく書けませんでした。", "もう一度試してください。", status=500)
        os.replace(tmp, output)
    finally:
        tmp.unlink(missing_ok=True)
    return output


def check_export_request(project: Project, request: ExportRequest) -> list[Answer]:
    """書き出す答案の選び方と版を確かめ、その答案を返す。版が古ければ `REVISION_CONFLICT`。"""
    ids = [t.answer_id for t in request.answers]
    if not ids or len(set(ids)) != len(ids) or (request.format == "pdf" and len(ids) != 1):
        raise StudioError("VALIDATION_ERROR", "書き出す答案の選び方が正しくありません。", "答案を選び直してください。")
    answers = [find_answer(project, i) for i in ids]
    for target, answer in zip(request.answers, answers):
        if target.revision != answer.revision:
            raise StudioError("REVISION_CONFLICT", "確認した後に変更された答案があります。", "内容を確かめて、もう一度書き出してください。",
                              status=409, where={"answer_id": answer.id}, current_revision=answer.revision)
    return answers


def export_answers(store: Store, project_id: str, request: ExportRequest, settings: Settings, *, export_id: str | None = None,
                   cancel: threading.Event | None = None, on_progress=None) -> tuple[ExportJob, Path | None]:
    """返却PDF か ZIP を書き出す。1つでも通らない答案があれば、ファイルを作らない。

    版が古い依頼は `REVISION_CONFLICT` を投げる。検査で止まったときは `blocked` を返す。
    """
    project = store.load(project_id)
    answers = check_export_request(project, request)
    job = ExportJob(id=export_id or str(uuid.uuid4()), status="running", format=request.format, progress=0.0, file_name=None,
                    checks=[], error=None)
    checks: list[Check] = []
    for answer in answers:
        checks += edit_checks(find_assignment(project, answer.assignment_id), answer, settings)
    if any(c.severity == "stop" for c in checks):      # 組まなくても出せないと分かっている
        return job.model_copy(update={"status": "blocked", "checks": checks}), None
    entries, names = [], file_names(project)
    for n, answer in enumerate(answers, 1):
        output = build_answer(project, answer, settings, store.normalized_pdf(project_id, answer.id),
                              store.builds_dir(project_id, answer.id), cancel=cancel)
        checks += output.build.checks
        if output.build.status == "superseded":
            return job.model_copy(update={"status": "failed", "checks": checks}), None
        if output.pdf is not None:
            total = score_answer(find_assignment(project, answer.assignment_id), answer).total
            entries.append((submission_name(total, names[answer.id]), output.pdf))
        job = job.model_copy(update={"progress": n / (len(answers) + 1)})
        if on_progress:
            on_progress(job)
    if len(entries) != len(answers) or any(c.severity == "stop" for c in checks) or (checks and not request.acknowledge_warnings):
        return job.model_copy(update={"status": "blocked", "checks": checks}), None
    folder = store.exports_dir(project_id) / job.id
    if request.format == "pdf":
        name, source = entries[0]
        path = folder / name
        atomic_write(path, source.read_bytes())
    else:
        path = folder / f"返却_{len(entries)}件.zip"
        try:
            write_submission_zip(entries, path)
        except StudioError as e:
            if e.code != "DUPLICATE_FILE_NAME":
                raise
            checks.append(_check(e.code, "stop", e.message, e.fix, answers[0].id))
            return job.model_copy(update={"status": "blocked", "checks": checks}), None
    store.mark_exported(project_id, {t.answer_id: t.revision for t in request.answers})
    return job.model_copy(update={"status": "succeeded", "progress": 1.0, "file_name": path.name, "checks": checks}), path


# ---------------------------------------------------------------- 子プロセス

def _watch_children() -> list[str]:
    """失敗した孫プロセスの出力を控える。エンジンは最後の1行しか残さず、止めた理由が消えることがある。"""
    outputs: list[str] = []
    run = subprocess.run

    def watched(command, *args, **options):
        if unicodedata.normalize("NFC", Path(command[1]).stem) == CONTINUED:       # `_continued` を通して動かす
            command = [command[0], "-B", "-W", "ignore", "-m", f"{__package__}.engine_adapter", "--continued", *command[2:]]
        done = run(command, *args, **options)
        if done.returncode and isinstance(done.stdout, str):
            outputs.append(f"{done.stdout}\n{done.stderr or ''}".strip())
        return done
    subprocess.run = watched
    return outputs


def _stopped(message: str, outputs: list[str]) -> dict:
    """止めの結果。続きのページの孫プロセスが止まったときは、その「止める …」の行を全部渡す。"""
    if not outputs:
        return {"ok": False, "crashed": False, "stops": [message], "detail": message}
    lines = [line.strip() for line in outputs[-1].splitlines()]
    stops = [line.removeprefix("止める").strip() for line in lines if line.startswith("止める ")]
    return {"ok": False, "crashed": not stops, "stops": stops, "detail": outputs[-1][-DETAIL_LIMIT:]}


class _Kept(list):
    """段落が1つもなくても載せる指摘の、空の段落。"""

    def __init__(self, keep: bool):
        super().__init__()
        self.keep = keep

    def __bool__(self) -> bool:
        return self.keep


def _adapt(pages, folder: Path):
    """読み込んだ「続きのページ」の道具を、Studio の決まりに合わせる。engine/ のファイルは変えない。

    - 記号は、画面と同じ物（`記号.json`）を使う。道具は設問ごとに振るので、答案の上から順にならないことがある
    - 人が書いた文を、言葉（資料の名前・「[?]」などの印）で止めない
    - 打ち込んでいない答案は、紙の切り抜きを載せる（`answer_picture`）
    - 指摘も短評もない答案（○×だけで採点した物）は、続きのページが0枚になる。道具は0枚の PDF を保存できずに落ちるので、空の記録を渡す
    """
    marks = json.loads((folder / MARKS_FILE).read_text(encoding="utf-8"))
    pages.記号を振る = lambda *_: dict(marks)
    pages.出典の語 = re.compile(r"(?!)")
    pages.読めない字.残り = lambda text: []
    # 開発の時に人が見比べる「仮の原本ページ」。返却PDF には入らないので、字を並べない
    pages.答案のページの文 = lambda *_: []
    pages.仮の原本ページ = lambda doc, *_: doc.new_page()
    arrange, assemble, laid = pages.並べる, pages.組んで確かめる, []

    def arranged(*args):
        laid[:] = [arrange(*args)]
        return laid[0]

    def assembled(source, name, output, title="続き", *args, **options):
        try:
            return assemble(source, name, output, title, *args, **options)
        except ValueError:
            if laid != [[]]:
                raise
        record = {"記号": dict(marks), "合計ページ数": source["読み取り"]["原本"]["ページ数"], "ページ": [], "続く": {}, "置き換えた字": []}
        with pymupdf.open() as blank:       # 答案のページの道具が開くだけの物。返却PDF には入らない
            blank.new_page()
            blank.save(output / f"{title}.pdf")
        atomic_write(output / f"{title}.json", dump(record))
        return record, []
    pages.並べる, pages.組んで確かめる = arranged, assembled
    answer_picture.attach(pages, folder, UNREAD, marks)
    lineup, paragraphs, moved = pages.設問の並び, pages.指摘の段落, set()

    def lined_up(source):
        """紙に説明を置けなかった設問では、1文だけの指摘（うっかりなど）も載せる。道具は説明の段落がない指摘を省くので、どこにも刷られなくなる。"""
        levels = source.get("段", {})
        moved.clear()
        moved.update(i["指摘ID"] for i in source["赤入れ"]["指摘"] if i.get("答案の上") and levels.get(i["設問ID"], 1) in (2, 3))
        return lineup(source)

    pages.設問の並び = lined_up
    pages.指摘の段落 = lambda issue, *args, **options: paragraphs(issue, *args, **options) or _Kept(issue["指摘ID"] in moved)
    head = pages.設問の頭を組む

    def headed(g, q, *args, **options):     # 題がない設問は、題に設問の名前が入っている。「問1-(1)　問1-(1)」と2度刷らない
        name = pages.部品.問の名(q["設問ID"])
        return head(g, dict(q, 題="") if q["題"].strip().removeprefix("問") in (q["設問ID"], name.removeprefix("問")) else q, *args, **options)
    pages.設問の頭を組む = headed
    return pages


def _continued(args: list[str]) -> int:
    """孫プロセス。続きのページを、`_adapt` をかけてから元の `main()` で組む。"""
    pages = _adapt(engine_module(CONTINUED), Path(args[0]))
    sys.argv = [CONTINUED, *args]
    return pages.main()


PRAISED = '短評.get(i, {}).get("満点")'
BEFORE_DRAWING = "    # ---- 描く ----\n"


def _open_engine(layout) -> None:
    """答案のページの道具に、2つの口を足す。engine/ のファイルは変えず、読み込んだ関数の文を2か所だけ読み替える。

    - はなまるの条件に「自分の言葉で短評を書いた設問」を足す。道具は、短評に「満点の3つ」（良かった所・使える知識・次の一歩）が
      ある時だけはなまるにする。今の書き方はその3つを書かないので、そのままでは1つも付かない。3つを空で渡すと、続きのページに空の段が刷られる
    - 描く直前に、人が動かした記号の場所を入れる（`_move_marks`）
    """
    if hasattr(layout, "はなまるの設問"):
        return
    source = inspect.getsource(layout.組む)
    if source.count(PRAISED) != 1 or source.count(BEFORE_DRAWING) != 1:
        raise RuntimeError("答案のページの道具の書き方が変わっている")
    source = source.replace(PRAISED, f"({PRAISED} or i in はなまるの設問)").replace(
        BEFORE_DRAWING, "    記号を動かす(指摘の配置, 記録, 同じ所の仲間, W, H)\n")
    layout.はなまるの設問, layout.記号を動かす = set(), lambda *_: None
    text = "\n" * (layout.組む.__code__.co_firstlineno - 1) + source
    exec(compile(text, layout.__file__, "exec", flags=__future__.annotations.compiler_flag, dont_inherit=True), layout.__dict__)


def _shift(box, by: list[float], width: float, height: float, margin: float) -> tuple[float, float]:
    """箱が紙の余白の内側に収まるまで縮めたずれ。"""
    dx, dy = by
    return (max(margin - box[0], min(dx, width - margin - box[2])), max(margin - box[1], min(dy, height - margin - box[3])))


TIE = 20.0      # 記号が下線からこれより離れたら、細い線で結ぶ（pt）


def _move_marks(layout, moves: dict[str, list[float]], placed: dict, record: dict, groups: dict[str, list[str]], width: float, height: float) -> None:
    for first, names in {**{k: [k] for k, a in placed.items() if not a.get("同じ所")}, **groups}.items():
        by = next((moves[n] for n in names if n in moves), None)
        if by is None:
            continue
        a = placed[first]
        box = a["箱"]
        dx, dy = _shift(box, by, width, height, layout.余白)
        box = pymupdf.Rect(box.x0 + dx, box.y0 + dy, box.x1 + dx, box.y1 + dy)
        a.update(箱=box, 白い縁=True)      # 字の上へ動かしても読めるように、白い縁を付ける
        if a["下線"]:
            end = a["下線"][-1][2]
            far = max(box.x0 - end.x, end.x - box.x1, 0) + max(box.y0 - end.y, end.y - box.y1, 0)
            a["置き方"] = "引き出し線" if far > TIE else "手で動かした"
        for entry in record["指摘"]:
            if entry["指摘ID"] in names:
                entry.update(箱=[round(v, 1) for v in box], 置き方=a["置き方"])


def _movable_text(combined, moves: dict[str, dict[str, list[float]]], blocks: dict):
    """まとめた形の説明のかたまりを、人が動かした場所に刷る。

    道具は「描く → どの行がどの指摘かを控える」の順に2つの関数を呼ぶ。描く方は設問を知らないので、控える時に合わせて描く。
    """
    if hasattr(combined, "_動かせる"):
        return combined
    combined._動かせる = True
    draw, note, build, held = combined.描く, combined.行の記録, combined.組む, []
    count = combined.残った中身

    def counted(folder, original):      # 続きのページの境目で2つに分かれた文も、刷られている文として数える
        found = count(folder, original)
        squeeze = lambda text: re.sub(r"\s", "", text or "")
        with pymupdf.open(folder / "返却.pdf") as doc:
            printed = squeeze("".join(p.get_text() for p in doc))
        lost = lambda *texts: any(not _is_printed(squeeze(s), printed) for t in texts if t for s in combined.文に(t) if squeeze(s))
        found["刷られていない"] = [x["指摘ID"] for x in original["指摘"]
                             if lost(x.get("理由"), x.get("手のつけ方"), x.get("直し方"), (x.get("正しい考え") or {}).get("大前提"))
                             or lost(x.get("答案の上")) and (not x.get("誤り") or lost(x["誤り"]))]
        found["刷られていない"] += [x["設問ID"] for x in original["短評"] if lost(x.get("本文"))]
        found["全部ある"] = not found["刷られていない"]
        return found

    def drawn(*args):
        held[:] = args

    def noted(page, question, x0, lines, ys):
        sheet, picture, left, right, _, _ = held
        kind = "rest" if lines and lines[0][0] == "見出し" else "text"
        size = combined.SZ
        box = [left, ys[0] - size - 2, right, ys[-1] + 5]
        dx, dy = 0.0, 0.0
        if question is not None and question in moves[kind]:
            dx, dy = _shift(box, moves[kind][question], sheet.rect.width, sheet.rect.height, combined.組.余白)
            picture.塗る(left - 3, ys[0] - size - 3, right + 3, ys[-1] + 6)
        at = [y + dy for y in ys]
        draw(sheet, picture, left + dx, right + dx, lines, at)
        if question is not None:
            blocks[kind, question] = {"ページ": page, "種類": kind, "設問ID": question,
                                      "箱": [round(v, 2) for v in (box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy)]}
        return note(page, question, x0 + dx, lines, at)

    def built(*args, **options):        # 別紙の数が変わると、道具は初めから組み直す
        blocks.clear()
        return build(*args, **options)
    combined.描く, combined.行の記録, combined.組む, combined.残った中身 = drawn, noted, built, counted
    return combined


def warm_up() -> None:
    """1件目より前に、どの答案でも使う物を読み込んでおく（`warm_engine` の待つプロセスが呼ぶ）。"""
    layout = engine_module("答案のページを組む")
    _open_engine(layout)
    speed_up(layout)
    for name, file in (("続き", f"{CONTINUED}.py"), ("まとめた形", "まとめた形.py")):
        layout._読み込む(name, file)
    fonts = layout.部品.混ぜた字体(layout.部品.フォントの場所())
    fonts.text_length("あア亜A1−（）。", 9)
    layout.部品.別の字体の名("ɑ")
    layout.部品.別の字体の名("㉑")


def compose(folder: Path, options: dict) -> int:
    """組んで `配置.json` と結果を書く。エンジンの出力は親が捨てる。"""
    layout = engine_module("答案のページを組む")
    layout.得点道具.道具の版 = lambda: ENGINE_VERSION
    _open_engine(layout)
    layout.はなまるの設問 = set(json.loads((folder / PRAISE_FILE).read_text(encoding="utf-8")))
    speed_up(layout)
    load = layout._読み込む
    moves, blocks = json.loads((folder / NUDGE_FILE).read_text(encoding="utf-8")), {}
    layout.記号を動かす = functools.partial(_move_marks, layout, moves["mark"])

    def loaded(name, file):
        module = load(name, file)
        return _adapt(module, folder) if name == "続き" else _movable_text(module, moves, blocks) if name == "まとめた形" else module
    layout._読み込む = loaded
    check = layout.確かめる

    def checked(*args):     # 人が動かした記号が、ほかの赤入れに重なっても止めない
        return [c for c in check(*args) if not (c[0] == "止める" and c[1].startswith("重なり: ") and any(
            f"記号 {name}" in re.split(" と |（", c[1].removeprefix("重なり: ")) for name in moves["mark"]))]
    layout.確かめる = checked
    outputs = _watch_children()
    result: dict
    try:
        record, checks = layout.形を選んで組む(folder, options["surname"] or None, options["form"])
        record["検査の結果"] = [list(c) for c in checks]
        record["説明の塊"] = list(blocks.values()) if record.get("形") == "まとめた形" else []
        atomic_write(folder / "配置.json", dump(record))
        result = {"ok": True, "sha256": sha256((folder / "返却.pdf").read_bytes())}
    except layout.止める as e:
        result = _stopped(str(e), outputs)
    except SystemExit as e:
        result = _stopped(str(e.code), outputs)
    except Exception as e:      # 例外の文には答案の字が入りうるので、種類と場所だけを残す
        result = {"ok": False, "crashed": True, "detail": failure_place(e)}
    atomic_write(folder / RESULT_FILE, dump(result))
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--continued":
        sys.exit(_continued(sys.argv[2:]))
    if len(sys.argv) != 3 or sys.argv[1] != "--worker":
        sys.exit(2)
    sys.exit(compose(Path(sys.argv[2]), json.loads(sys.stdin.buffer.read())))
