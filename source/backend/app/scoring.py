"""得点の計算。`project.json` の答案を既存エンジンの 基準・採点 に直し、`得点を出す.py` に数えさせる。

点・小計・記号・点の表示は自前で計算しない（契約書 §3.1）。ここが受け持つのは、
指摘と判定から項目ごとの結果を1つに決めること（§3.4）と、エンジンの戻り値を `Score` に直すこと。
"""
from __future__ import annotations

import importlib.util
import re
import sys
import threading
from dataclasses import dataclass, field as dc_field
from types import ModuleType
from typing import Any

from . import StudioError
from .models import (
    Answer, Assignment, Field, FieldSectionDefault, Issue, IssueCreate, IssuePatch, ItemJudgement, ItemScore,
    JudgementInput, Question, QuestionScore, RubricItem, Score,
)
from .settings import ENGINE_DIR

# engine/ に __pycache__ を作らせない。既存の道具は関数の中でもほかの道具を読み込むので、初めから止めておく。
sys.dont_write_bytecode = True

ENGINE_VERSION = "Tensaku Studio"
UNREAD = "〓"            # 転記のない行に入れる伏せ字
UNREAD_LENGTH = 100
BY_HAND = "添削者が入力"
SAME_SLOT = (0.08, 0.03)    # 枠の中心の差（横, 縦）がここまでなら、ほかの答案でも同じ枠とみなす。FE の `lib/sectionMemory.ts` と同じ

_modules: dict[str, ModuleType] = {}
_engine_lock = threading.RLock()


def engine_module(name: str) -> ModuleType:
    """`engine/道具/<name>.py` を読み込む（1回だけ）。engine/ の外の物をつかんだら止める。"""
    with _engine_lock:
        if name in _modules:
            return _modules[name]
        root = ENGINE_DIR.resolve()
        path = root / "legacy_tools" / f"{name}.py"
        spec = importlib.util.spec_from_file_location(f"tensaku_engine_{len(_modules)}", path)
        if spec is None or spec.loader is None or not path.is_file():
            raise StudioError("ENGINE_MISSING", "組版の道具が見つかりません。", "engine フォルダを確かめてください。", status=500)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        assert_engine_origin()
        _modules[name] = module
        return module


def assert_engine_origin() -> None:
    """読み込んだ道具（名前が日本語のモジュール）が、全部 engine/ の下の物かを調べる。"""
    root = ENGINE_DIR.resolve()
    for name, module in list(sys.modules.items()):
        file = getattr(module, "__file__", None)
        if file and not name.isascii() and root not in type(root)(file).resolve().parents:
            raise StudioError("ENGINE_MISSING", "別の場所の組版の道具が読み込まれました。", "起動し直してください。", status=500)


def _scorer() -> ModuleType:
    module = engine_module("得点を出す")
    module.道具の版 = lambda: ENGINE_VERSION          # 計算のたびに git を起動させない
    # 組になった減点は画面で1つずつ付けるので、片方だけの間も計算は止めず、警告にする（score_answer）
    module.区分をまたぐ組を見る = False
    return module


# ---------------------------------------------------------------- 取り込んだ控え

def unchanged(issue: Issue, *keys: str) -> bool:
    """取り込んだ時の値から変わっていないか。変わった所の控えは使わない（契約書 §3.3）。"""
    origin = issue.legacy.get("元")
    if not origin:
        return False
    now = issue.model_dump(mode="json", include=set(keys))
    return all(origin.get(k) == now[k] for k in keys)


# ---------------------------------------------------------------- 対象（何行目の何字目）

def answer_fields(answer: Answer, question_id: str | None = None) -> list[Field]:
    return [f for f in answer.fields if f.role == "answer" and not f.deleted
            and (question_id is None or f.question_id == question_id)]


def row_text(field: Field, line: int) -> str:
    text = field.rows[line].text if 0 <= line < len(field.rows) else None
    return UNREAD * UNREAD_LENGTH if text is None else text


def _char_range(field: Field, span, wanted: str) -> tuple[int, int]:
    """横の位置から字の番号を見積もる。語が転記の中に見つかれば、見積もりにいちばん近い所を採る。"""
    if span.chars is not None:
        return span.chars
    text = row_text(field, span.line)
    size = max(1, len(text))
    left, right = field.box[0], field.box[2]
    width = max(right - left, 1e-9)
    start = min(size - 1, max(0, int((span.x0 - left) / width * size)))
    end = min(size, max(start + 1, round((span.x1 - left) / width * size)))
    if wanted and field.rows[span.line].text:
        found = [i for i in range(len(text)) if text.startswith(wanted, i)]
        if found:
            start = min(found, key=lambda i: abs(i - start))
            end = start + len(wanted)
    return start, end


def build_targets(answer: Answer) -> dict[str, dict]:
    """指摘ごとの `対象`。範囲が違うのに同じ番号になった物は、空いた番号へずらす（同じ番号は1本の下線にまとまるため）。"""
    fields = {f.id: f for f in answer_fields(answer)}
    out: dict[str, dict] = {}
    used: dict[tuple, tuple] = {}
    # 番号が確かな物に先に場所を取らせる
    for issue in sorted(answer.issues, key=lambda i: any(s.chars is None for s in i.target.spans)):
        target = issue.target
        field = fields.get(target.field_id)
        if field is None:
            raise StudioError("FIELD_REQUIRED", "指摘の付いた解答欄がありません。", "枠を戻すか、指摘を消してください。",
                              where={"answer_id": answer.id, "issue_id": issue.id, "field_id": target.field_id})
        if target.type == "field" or not target.spans:
            out[issue.id] = {"欄ID": field.id}
            continue
        first, last = target.spans[0], target.spans[-1]
        if not all(0 <= s.line < len(field.rows) for s in target.spans):
            raise StudioError("POSITION_CHECK_REQUIRED", "指摘の行が解答欄にありません。", "下線を引き直してください。",
                              where={"answer_id": answer.id, "issue_id": issue.id, "field_id": field.id})
        pieces = target.text.split("\n")
        if len(pieces) != len(target.spans):
            pieces = [""] * len(target.spans)
        a = _char_range(field, first, pieces[0])[0]
        b = _char_range(field, last, pieces[-1])[1]
        shape = tuple((s.line, s.x0, s.x1) for s in target.spans)
        if any(s.chars is None for s in target.spans):
            limit_a, limit_b = len(row_text(field, first.line)), len(row_text(field, last.line))
            for shift in [0, *(d for n in range(1, UNREAD_LENGTH) for d in (n, -n))]:
                key = (field.id, first.line, a + shift, last.line, b + shift)
                if 0 <= a + shift < limit_a and 0 < b + shift <= limit_b and used.get(key, shape) == shape:
                    a, b = a + shift, b + shift
                    break
        used.setdefault((field.id, first.line, a, last.line, b), shape)
        if target.text:
            text = target.text
        elif first.line == last.line:
            text = row_text(field, first.line)[a:b]
        else:
            middle = [row_text(field, n) for n in range(first.line + 1, last.line)]
            text = "\n".join([row_text(field, first.line)[a:], *middle, row_text(field, last.line)[:b]])
        out[issue.id] = {"欄ID": field.id, "始め": [first.line, a], "終わり": [last.line, b], "文字列": text}
    return out


# ---------------------------------------------------------------- 項目の結果を決める

@dataclass
class Resolved:
    """1答案の判定。エンジンの 採点.json・赤入れ.json はここから作る。"""
    results: dict[str, dict] = dc_field(default_factory=dict)        # 項目ID → 結果・点・空欄・指摘・判定
    synthetic: dict[str, list[dict]] = dc_field(default_factory=dict)  # 設問ID → 基準に足す項目
    extras: list[Issue] = dc_field(default_factory=list)             # 基準にない減点
    mark_ids: dict[str, str] = dc_field(default_factory=dict)        # Issue.id → 指摘ID
    item_ids: dict[str, str] = dc_field(default_factory=dict)        # Issue.id → 項目ID
    outcomes: dict[str, str] = dc_field(default_factory=dict)        # Issue.id → 結果
    repeats: dict[str, str] = dc_field(default_factory=dict)         # 同じ項目の2つ目からの指摘: Issue.id → 仮の番号（点は引かない）
    split: dict[str, list[RubricItem]] = dc_field(default_factory=dict)  # 加点の設問ID → 指摘ごとに分けた項目（`_split()`）
    ungraded: list[str] = dc_field(default_factory=list)
    blank_questions: set[str] = dc_field(default_factory=set)


def is_blank_question(question: Question, answer: Answer) -> bool:
    fields = answer_fields(answer, question.id)
    if fields and all(f.content == "空欄" for f in fields):
        return True
    # 印刷の英文だけの欄が残る白紙: 設問の満点を失う白紙の指摘が、その設問のただ1つの指摘
    issues = [i for i in answer.issues if i.question_id == question.id]
    return len(issues) == 1 and issues[0].category == "白紙" and issues[0].deduction >= question.max_points


def _blank_sections(question: Question, issues: list[Issue]) -> set[str]:
    """区分1つだけの白紙。白紙の指摘の失点が区分の満点と同じで、その区分にほかの指摘がないとき。"""
    points = {s.id: s.max_points for s in question.sections}
    return {i.section_id for i in issues
            if i.category == "白紙" and i.section_id in points and i.deduction == points[i.section_id]
            and sum(j.section_id == i.section_id for j in issues) == 1}


def fields_from_top(answer: Answer) -> list[Field]:
    """解答欄を、ページ → 上から → 左から の順に並べる。真ん中の高さがほぼ同じ欄は、横に並ぶ1段とみなす。"""
    middle = lambda f: (f.box[1] + f.box[3]) / 2
    height = lambda f: f.box[3] - f.box[1]
    steps: list[list[Field]] = []
    for f in sorted(answer_fields(answer), key=lambda f: (f.page, middle(f), f.box[0])):
        first = steps[-1][0] if steps else None
        if first is not None and first.page == f.page and middle(f) - middle(first) < min(height(f), height(first)) / 2:
            steps[-1].append(f)
        else:
            steps.append([f])
    return [f for step in steps for f in sorted(step, key=lambda f: f.box[0])]


def _reading_order(answer: Answer, issues: list[Issue]) -> list[Issue]:
    """答案を読む順（ページ → 欄の上から → 行 → 左から）。欄全体の指摘はその欄の最後。同じ所なら、付けた順。"""
    place = {f.id: n for n, f in enumerate(fields_from_top(answer))}

    def key(issue: Issue) -> tuple:
        first = issue.target.spans[0] if issue.target.spans else None
        return place.get(issue.target.field_id, len(place)), first.line if first else 10**6, first.x0 if first else 0.0
    return sorted(issues, key=key)


def assign_marks(answer: Answer) -> dict[str, str]:
    """`Issue.id` → （ア）（イ）…。答案の上から順。画面も返却PDF もこれを使う。"""
    letters = engine_module("続きのページを組む").記号の列
    if len(answer.issues) > len(letters):
        raise StudioError("TOO_MANY_ISSUES", "指摘が多すぎて記号を振れません。", "指摘を減らしてください。", where={"answer_id": answer.id})
    return {i.id: f"（{letter}）" for i, letter in zip(_reading_order(answer, answer.issues), letters)}


def _repeat_id(item_id: str, used: set[str]) -> str:
    n = 2
    while f"{item_id}-同{n}" in used:
        n += 1
    used.add(f"{item_id}-同{n}")
    return f"{item_id}-同{n}"


def _from_issue(question: Question, item: RubricItem, issue: Issue) -> dict:
    lost = min(issue.deduction, item.points)      # 課題を直して項目の点が下がったとき。`excess_points()` が知らせる
    if question.method == "減点":
        if lost == 0:
            return {"結果": "減点なし"}
        return {"結果": "減点"} if lost == item.points else {"結果": "裁量", "点": lost}
    if lost == 0:
        return {"結果": "得た"}
    return {"結果": "得ていない"} if lost == item.points else {"結果": "裁量", "点": item.points - lost}


def _split(question: Question, issues: list[Issue], taken: set[str]) -> tuple[dict[str, str], list[RubricItem]]:
    """項目が1つだけの加点の設問で、失点を指摘ごとに数えるための項目。`Issue.id` → 項目ID と、項目の並び。

    4点の設問で記号（1点）と正しい形（3点）の2か所を落としたら、「＋0/1」「＋0/3」と刷って 0/4 にする。
    失点の合計が配点を超えるとき（同じ誤りを2か所で指したとき）は分けず、いちばん大きい1つだけを数える。
    """
    if question.method != "加点" or len(question.items) != 1:
        return {}, []
    item = question.items[0]
    lost = [i for i in issues if i.item_id == item.id and i.deduction > 0]
    rest = item.points - sum(i.deduction for i in lost)
    if not lost or rest < 0 or (len(lost) == 1 and rest == 0):
        return {}, []
    ids = {i.id: item.id if n == 0 else _repeat_id(item.id, taken) for n, i in enumerate(lost)}
    items = [item.model_copy(update={"id": ids[i.id], "points": i.deduction}) for i in lost]
    if rest:
        items.append(item.model_copy(update={"id": _repeat_id(item.id, taken), "points": rest}))
    return ids, items


def resolve(assignment: Assignment, answer: Answer) -> Resolved:
    """指摘 → 判定 → 既定値 の順で、項目ごとの結果を1つに決める（契約書 §3.4）。"""
    out = Resolved()
    judgements = {j.item_id: j for j in answer.judgements}
    taken = {i.id for q in assignment.questions for i in q.items}
    for q in assignment.questions:
        issues = [i for i in answer.issues if i.question_id == q.id]
        by_item: dict[str, Issue] = {}
        for i in sorted((i for i in _reading_order(answer, issues) if i.item_id), key=lambda i: -i.deduction):
            if i.item_id in by_item:        # 点を数えるのは、失点のいちばん大きい1つ（同じなら読む順で先の物）だけ
                out.repeats[i.id] = _repeat_id(i.item_id, taken)
            else:
                by_item[i.item_id] = i
        blank = is_blank_question(q, answer)
        parts, items = ({}, []) if blank else _split(q, _reading_order(answer, issues), taken)
        if items:
            out.split[q.id] = items
            for issue_id in parts:
                out.repeats.pop(issue_id, None)
        blank_sections = set() if blank else _blank_sections(q, issues)
        section = q.sections[0].id if q.sections else None
        synthetic = out.synthetic.setdefault(q.id, [])
        if not q.items:
            synthetic.append({"id": f"{q.id}-無0", "label": BY_HAND, "section": section})
            out.results[f"{q.id}-無0"] = {"結果": "当てはまらない"}
        first_item = q.items[0].id if q.items else f"{q.id}-無0"
        if blank:
            out.blank_questions.add(q.id)

        for item in items:
            issue = next((i for i in issues if parts.get(i.id) == item.id), None)
            out.results[item.id] = {"結果": "得ていない" if issue else "得た", "指摘": issue, "判定": None}
        for item in [] if items else q.items:
            issue, judgement = by_item.get(item.id), judgements.get(item.id)
            if issue is not None:
                result = _from_issue(q, item, issue)
            elif judgement is not None:
                result = {"結果": judgement.result}
                if judgement.result == "裁量":
                    result["点"] = min(judgement.points or 0, item.points)
            elif q.method == "減点":
                result = {"結果": "当てはまらない"}
            else:
                result = {"結果": "得ていない"}
                if not blank:
                    out.ungraded.append(item.id)
            if item.section_id in blank_sections:
                result = {"結果": "得ていない", "空欄": True}
            out.results[item.id] = {**result, "指摘": issue, "判定": judgement}

        for issue in issues:
            mark = parts.get(issue.id) or out.repeats.get(issue.id) or issue.item_id or issue.extra_id
            if not mark:
                raise StudioError("INTERNAL_ERROR", "指摘の番号がありません。", "指摘を付け直してください。", status=500,
                                  where={"answer_id": answer.id, "question_id": q.id, "issue_id": issue.id})
            out.mark_ids[issue.id] = mark
            if blank:
                out.item_ids[issue.id] = issue.item_id or first_item
                out.outcomes[issue.id] = "得ていない"
                continue
            out.item_ids[issue.id] = mark
            if issue.id in parts:
                out.outcomes[issue.id] = "得ていない"
            elif issue.item_id:
                if issue.item_id not in out.results:
                    raise StudioError("VALIDATION_ERROR", "指摘の項目が採点基準にありません。", "項目を選び直してください。",
                                      where={"answer_id": answer.id, "question_id": q.id, "issue_id": issue.id})
                item = next((i for i in q.items if i.id == issue.item_id), None)
                out.outcomes[issue.id] = _from_issue(q, item, issue)["結果"] if item and issue.id in out.repeats \
                    else out.results[issue.item_id]["結果"]
            elif issue.deduction == 0:
                synthetic.append({"id": mark, "label": "減点なしの指摘", "section": issue.section_id or section})
                out.results[mark] = {"結果": "減点なし", "指摘": issue}
                out.outcomes[issue.id] = "減点なし"
            else:
                out.extras.append(issue)
                out.outcomes[issue.id] = "裁量"

        if blank:
            for item_id in [i.id for i in q.items] + [s["id"] for s in synthetic]:
                out.results[item_id] = {**out.results[item_id], "結果": "得ていない", "空欄": True}
                out.results[item_id].pop("点", None)
    return out


# ---------------------------------------------------------------- 基準.json・採点.json

def engine_answer_id(answer_id: str) -> str:
    """`a02` → `答案02`。"""
    return "答案" + answer_id[1:]


def join_prompt(problem: Any) -> str:
    """基準の「問題」（1つか、片の並び）を画面で直せる1つの文にする。"""
    return "\n".join(p["文字列"] for p in (problem if isinstance(problem, list) else [problem])) if problem else ""


def build_criteria(assignment: Assignment, resolved: Resolved) -> dict:
    """`基準.json`"""
    basis = {"ページ": 1, "文字列": BY_HAND}
    questions = []
    for q in assignment.questions:
        legacy = {k: v for k, v in q.legacy.get("基準", {}).items()}
        problem = legacy.pop("問題", None)
        if problem is None or join_prompt(problem) != q.prompt:
            problem = {"ページ": 1, "文字列": q.prompt}
        entry = {"設問ID": q.id, "満点": q.max_points, "方式": q.method, "模範解答": q.model_answer, "問題": problem,
                 "配点の根拠": basis, **legacy}
        if q.deduction_cap is not None:
            entry["減点の上限"] = q.deduction_cap
        if q.sections:
            entry["区分"] = [{"区分ID": s.id, "名": s.name, "満点": s.max_points, "根拠": basis, **s.legacy} for s in q.sections]
        items = [{"項目ID": i.id, "内容": i.label, "点": i.points, "根拠": basis, **i.legacy}
                 | ({"区分": i.section_id} if i.section_id else {}) for i in resolved.split.get(q.id, q.items)]
        items += [{"項目ID": s["id"], "内容": s["label"], "点": 1, "根拠": basis}
                  | ({"区分": s["section"]} if s["section"] else {}) for s in resolved.synthetic.get(q.id, [])]
        questions.append(entry | {"項目": items})
    return {"課題ID": assignment.legacy_id, "教科": assignment.subject, "講座": assignment.course, "回": assignment.round,
            "満点": assignment.max_points, "出典": [{"ファイル": BY_HAND, "SHA256": "0" * 64}], "道具": ENGINE_VERSION,
            **assignment.legacy, "設問": questions}


def build_grading(assignment: Assignment, answer: Answer, resolved: Resolved, targets: dict[str, dict],
                  reading_sha: str = "0" * 64, criteria_sha: str = "0" * 64) -> dict:
    """`採点.json`"""
    judged = []
    order = [i.id for q in assignment.questions
             for i in [*resolved.split.get(q.id, q.items), *(RubricItem(id=s["id"], label="", points=1, section_id=None, legacy={})
                                   for s in resolved.synthetic.get(q.id, []))]]
    for item_id in order:
        r = resolved.results[item_id]
        issue: Issue | None = r.get("指摘")
        judgement: ItemJudgement | None = r.get("判定")
        entry = {"項目ID": item_id, "結果": r["結果"], "引用": [targets[issue.id]] if issue else [], "理由": BY_HAND}
        again = [targets[i.id] for i in _reading_order(answer, answer.issues) if i.id in resolved.repeats and i.item_id == item_id]
        if issue and unchanged(issue, "target", "deduction"):
            entry |= {k: v for k, v in issue.legacy.get("採点", {}).items() if k in ("引用", "理由", "字に頼る")}
        elif not issue and judgement:
            entry |= {k: v for k, v in judgement.legacy.get("採点", {}).items() if k in ("引用", "理由", "字に頼る")}
        if again:           # 同じ項目を2か所以上で指摘した
            entry["引用"] = [*entry["引用"], *(t for t in again if t not in entry["引用"])]
        if "点" in r:
            entry["点"] = r["点"]
        if r.get("空欄"):
            entry |= {"引用": [], "引用なし": "空欄"}
        judged.append(entry)
    extras = []
    for issue in resolved.extras:
        section, limit = _extra_place(_question(assignment, issue.question_id), issue)
        entry = {"追加ID": issue.extra_id, "設問ID": issue.question_id, "点": min(issue.deduction, limit),
                 "内容": issue.text.error_kind.strip() or "基準にない誤り", "引用": [targets[issue.id]], "理由": BY_HAND}
        if section:
            entry["区分"] = section
        raw = issue.legacy.get("採点", {})
        if unchanged(issue, "target", "deduction", "section_id"):   # 許容の番号と字数の印は、点を変えたら捨てる
            entry |= {k: v for k, v in raw.items() if k not in ("追加ID", "設問ID", "点", "区分")}
        extras.append(entry)
    return {"答案ID": engine_answer_id(answer.id), "課題ID": assignment.legacy_id,
            "道具": answer.legacy.get("採点", {}).get("道具", ENGINE_VERSION),
            "入力": {"読み取り": reading_sha, "基準": criteria_sha}, "判定": judged, "追加の減点": extras}


def _extra_place(question: Question, issue: Issue) -> tuple[str | None, int]:
    """基準にない減点を引く区分と、そこで引ける点の上限。

    課題に区分を足した後で、まだ区分を選んでいない指摘は、仮に最初の区分から引く（`excess_points()` が知らせる）。
    """
    sections = {s.id: s.max_points for s in question.sections}
    if not sections or (issue.section_id is None and issue.legacy.get("採点", {}).get("字数")):     # 字数の減点は設問の小計から引く
        return issue.section_id, question.max_points
    section = issue.section_id if issue.section_id in sections else question.sections[0].id
    return section, sections[section]


def engine_score(assignment: Assignment, answer: Answer, resolved: Resolved, criteria: dict, grading: dict,
                 criteria_sha: str = "0" * 64, grading_sha: str = "0" * 64) -> dict:
    """`得点.json`。計算は既存の道具だけがする。その後に、道具が見ない上限で止め、同じ項目の2つ目からの指摘に「点なし」を付ける。"""
    scorer = _scorer()
    try:
        scored = scorer.得点を作る(criteria, grading, criteria_sha, grading_sha)
        blank, blank_sections = scorer.白紙の設問(criteria, grading), scorer.白紙の区分(criteria, grading)
    except scorer.止める as e:
        raise StudioError("INVALID_DEDUCTION", f"この点の付け方では計算できません（{e.決まり}）。",
                          "失点を配点の中に収めてください。") from None
    by_question = {s["設問ID"]: s for s in scored["設問"]}
    for q in assignment.questions:
        s = by_question[q.id]
        subtotal, reason = _capped(q, s, sum(x.max_points for x in q.sections if (q.id, x.id) in blank_sections))
        if q.id not in blank and subtotal != s["小計"]:
            scored["警告"].append(f"{q.id}: {reason}")
            s["小計"], s["表示"] = subtotal, f"{subtotal}/{q.max_points}"
        for issue in answer.issues:
            if issue.question_id == q.id and issue.id in resolved.repeats:
                s["項目"].append({"項目ID": resolved.repeats[issue.id], "結果": "当てはまらない", "点": 0,
                                "表示": "減点なし" if q.method == "減点" and issue.deduction == 0 else "点なし", "裁量": False})
    scored["合計"] = sum(s["小計"] for s in scored["設問"])
    return scored


def _capped(question: Question, scored: dict, blank_points: int) -> tuple[int, str]:
    """道具が止めない上限で止めた小計と、その理由。止める所がなければ、道具の小計のまま。

    - 加点・一致: 項目の点の和が、区分や設問の満点を超えるとき
    - 減点: 区分と「減点の上限」の両方がある設問（道具は区分だけを見る）。区分を丸ごと落とした白紙の分は、上限に数えない
    """
    q, subtotal = question, scored["小計"]
    if q.method != "減点":
        section_of = {i.id: i.section_id for i in q.items}
        gained: dict[str | None, int] = {}
        for k in scored["項目"]:
            section = section_of.get(k["項目ID"])
            gained[section] = gained.get(section, 0) + k["点"]
        limits = {s.id: s.max_points for s in q.sections}
        total = sum(min(n, limits.get(section, n)) for section, n in gained.items())
        return min(total, q.max_points), f"項目の点の和 {subtotal} を、区分か設問の満点で止めた"
    if q.sections and q.deduction_cap is not None and "字数の0点" not in scored:
        lowest = q.max_points - blank_points - q.deduction_cap
        return max(subtotal, lowest), f"引いた点 {q.max_points - subtotal} を減点の上限 {q.deduction_cap} で止めた"
    return subtotal, ""


def printed_category(issue: Issue, resolved: Resolved) -> str:
    """エンジンに渡す類型。`方針から誤り` は設問の点を全部並べて刷るので、同じ項目の2つ目からの指摘では使わない。"""
    return "途中から誤り" if issue.id in resolved.repeats and issue.category == "方針から誤り" else issue.category


def excess_points(assignment: Assignment, answer: Answer) -> list[tuple[str, Issue | None, str]]:
    """課題の配点・区分を直した後に、合わなくなった点: (設問ID, 指摘, 文)。計算は配点までで止めてある。"""
    out = []
    for q in assignment.questions:
        if is_blank_question(q, answer):
            continue
        points = {i.id: i.points for i in q.items}
        issues = [i for i in answer.issues if i.question_id == q.id]
        blank = _blank_sections(q, issues)
        for issue in issues:
            if issue.item_id:
                limit, what = points.get(issue.item_id, issue.deduction), "項目の配点"
                if issue.section_id in blank:
                    continue
            else:
                section, limit = _extra_place(q, issue)
                what = "区分の配点" if section else "設問の配点"
                if section != issue.section_id:
                    name = next(s.name for s in q.sections if s.id == section)
                    out.append((q.id, issue, f"減点の区分が決まっていません。仮に「{name}」から引いています。"))
            if issue.deduction > limit:
                out.append((q.id, issue, f"失点（{issue.deduction}点）が{what}（{limit}点）を超えています。{limit}点として数えています。"))
        used = {i.item_id for i in issues}
        for j in answer.judgements:
            if j.item_id in points and j.item_id not in used and j.result == "裁量" and (j.points or 0) > points[j.item_id]:
                out.append((q.id, None, f"判定の点（{j.points}点）が項目の配点（{points[j.item_id]}点）を超えています。"
                                        f"{points[j.item_id]}点として数えています。"))
    return out


def point_mismatches(assignment: Assignment) -> list[tuple[str, str]]:
    """配点の合計が合わない設問: (設問ID, 文)。計算は止めない。"""
    out = []
    for q in assignment.questions:
        if q.sections and (total := sum(s.max_points for s in q.sections)) != q.max_points:
            out.append((q.id, f"区分の合計（{total}点）と設問の配点（{q.max_points}点）が合いません。"))
        if q.method == "減点" or not q.items:
            continue
        for section, name, limit in [(s.id, f"区分「{s.name}」", s.max_points) for s in q.sections] or [(None, "設問", q.max_points)]:
            total = sum(i.points for i in q.items if i.section_id == section)
            if total != limit:
                out.append((q.id, f"{q.method}の項目の合計（{total}点）と{name}の配点（{limit}点）が合いません。"))
    return out


# ---------------------------------------------------------------- Score

# 人が自分で付けた点を、もう一度確かめさせるだけの警告。画面に出さない（満点や上限で止めた知らせは残す）
_RECONFIRM = re.compile(r": (?:基準にない誤りで |裁量で |段階法で |採点基準の許容（1か所ごと）で |字数の減点 \S+（基準の字数)")


def score_answer(assignment: Assignment, answer: Answer) -> Score:
    """小計・合計・記号・点の表示・警告。編集のたびに呼べる（ファイルも子プロセスも使わない）。"""
    if not assignment.questions:
        raise StudioError("NO_QUESTIONS", "設問がまだありません。", "「設問と配点を直す」で設問を足してください。", status=409)
    resolved = resolve(assignment, answer)
    targets = build_targets(answer)
    criteria = build_criteria(assignment, resolved)
    grading = build_grading(assignment, answer, resolved, targets)
    scored = engine_score(assignment, answer, resolved, criteria, grading)
    pages = engine_module("続きのページを組む")
    by_question = {s["設問ID"]: s for s in scored["設問"]}
    marks = assign_marks(answer)
    points = {i.id: pages.指摘の点数({"指摘ID": i.id, "項目ID": resolved.item_ids[i.id], "類型": printed_category(i, resolved)},
                                by_question[i.question_id], i.question_id in resolved.blank_questions)
              for i in answer.issues}
    warnings = [w for w in scored["警告"] if not _RECONFIRM.search(w)]
    warnings += [text for _, text in _scorer().区分をまたぐ組の決まり(criteria, grading)]
    questions = []
    hidden = set(resolved.repeats.values())
    for q in assignment.questions:
        s = by_question[q.id]
        if not 0 <= s["小計"] <= q.max_points:
            raise StudioError("INVALID_DEDUCTION", "小計が 0〜満点の外になります。", "失点を配点の中に収めてください。",
                              where={"answer_id": answer.id, "question_id": q.id})
        questions.append(QuestionScore(
            question_id=q.id, method=q.method, max_points=q.max_points, subtotal=s["小計"], display=s["表示"],
            items=[ItemScore(item_id=k["項目ID"], result=k["結果"], points=k["点"], display=k["表示"], discretionary=k["裁量"])
                   for k in s["項目"] if k["項目ID"] != f"{q.id}-無0" and k["項目ID"] not in hidden]))
    return Score(answer_id=answer.id, answer_revision=answer.revision, total=scored["合計"], max_points=scored["満点"],
                 provisional=bool(resolved.ungraded), ungraded_item_ids=resolved.ungraded, questions=questions,
                 marks=marks, issue_points=points, warnings=warnings)


# ---------------------------------------------------------------- 指摘と判定の決まり（保存の前に通す）

def _question(assignment: Assignment, question_id: str) -> Question:
    for q in assignment.questions:
        if q.id == question_id:
            return q
    raise StudioError("VALIDATION_ERROR", "設問が見つかりません。", "設問を選び直してください。")


def _new_extra_id(answer: Answer, question_id: str, kind: str) -> str:
    """`<設問ID>-追N`・`-無N`。消した番号は使い回さない。"""
    prefix = f"{question_id}-{kind}"
    taken = [int(i.extra_id[len(prefix):]) for i in answer.issues
             if i.extra_id and i.extra_id.startswith(prefix) and i.extra_id[len(prefix):].isdigit()]
    sequence = answer.legacy.setdefault("番号", {})
    sequence[prefix] = max([sequence.get(prefix, 0), *taken]) + 1
    return f"{prefix}{sequence[prefix]}"


def _normalize(assignment: Assignment, answer: Answer, issue: Issue, category_given: bool) -> None:
    """点・類型・番号をそろえる。`issue` は `answer.issues` に入っている物。"""
    q = _question(assignment, issue.question_id)
    where = {"answer_id": answer.id, "question_id": q.id, "issue_id": issue.id}

    def refuse(code: str, message: str, fix: str) -> StudioError:
        return StudioError(code, message, fix, where=where)

    field = next((f for f in answer_fields(answer, q.id) if f.id == issue.target.field_id), None)
    if field is None:
        raise refuse("VALIDATION_ERROR", "指摘の場所がこの設問の解答欄ではありません。", "場所を選び直してください。")
    if category_given and issue.category == "白紙":
        field.content = "空欄"
    whole = all(f.content == "空欄" for f in answer_fields(answer, q.id))
    if not category_given:
        if whole:
            issue.category = "白紙"
        elif issue.kind == "減点なし" or issue.deduction == 0:
            issue.category = "減点なし" if q.method == "減点" else "別解で正解"
        else:
            issue.category = "途中から誤り"
    others = [i for i in answer.issues if i.id != issue.id]
    if whole:
        # 記号の欄と正しい形の欄のように解答欄が分かれていれば、欄ごとに書ける。点は設問の満点を1度だけ引く
        if any(i.question_id == q.id and i.target.field_id == issue.target.field_id for i in others):
            raise refuse("INVALID_DEDUCTION", "白紙の解答欄に付けられる指摘は1つです。", "前に付けた指摘を直してください。")
        issue.category = "白紙"
        issue.deduction = q.max_points
        issue.item_id = q.items[0].id if q.items else None
        if q.sections and issue.item_id is None:
            issue.section_id = q.sections[0].id
    elif issue.kind == "減点なし" and issue.deduction != 0:
        raise refuse("INVALID_DEDUCTION", "「減点なし」の指摘の失点は 0 です。", "点を選び直してください。")
    elif issue.kind in ("通常", "うっかり") and issue.deduction < 1:
        raise refuse("INVALID_DEDUCTION", "失点は 1 以上にしてください。", "点を選び直すか、「減点なし」にしてください。")
    if issue.deduction < 0:
        raise refuse("INVALID_DEDUCTION", "失点は 0 以上にしてください。", "点を選び直してください。")

    sections = {s.id: s.max_points for s in q.sections}
    if issue.item_id is not None:
        item = next((i for i in q.items if i.id == issue.item_id), None)
        if item is None:
            raise refuse("VALIDATION_ERROR", "項目が見つかりません。", "項目を選び直してください。")
        issue.section_id, issue.extra_id = item.section_id, None
        # 白紙の指摘は、設問か区分を丸ごと落とすときだけ、項目の点を超えてよい
        alone = issue.category == "白紙" and (is_blank_question(q, answer) or item.section_id in _blank_sections(
            q, [i for i in answer.issues if i.question_id == q.id]))
        if issue.deduction > item.points and not alone:
            raise refuse("INVALID_DEDUCTION", f"失点が項目の配点（{item.points}点）を超えています。", "点を選び直してください。")
        return
    if q.method != "減点":
        raise refuse("VALIDATION_ERROR", "この設問の指摘には項目が必要です。", "項目を選んでください。")
    if issue.category == "白紙" and not whole and q.items:
        raise refuse("VALIDATION_ERROR", "一部だけ白紙の設問の指摘には項目が必要です。", "項目を選んでください。")
    if sections and issue.section_id not in sections:
        raise refuse("VALIDATION_ERROR", "この設問の減点には区分が必要です。", "区分を選んでください。")
    if not sections:
        issue.section_id = None
    limit = sections.get(issue.section_id, q.max_points)
    if issue.deduction > limit:
        raise refuse("INVALID_DEDUCTION", f"失点が配点（{limit}点）を超えています。", "点を選び直してください。")
    kind = "追" if issue.deduction > 0 and not whole else "無"
    if not (issue.extra_id or "").startswith(f"{q.id}-{kind}"):
        issue.extra_id = _new_extra_id(answer, q.id, kind)


def compose_on_answer(error_kind: str, corrected: str) -> str:
    """答案の上の文を作る（契約書 §3.3 の式。FE の `lib/onAnswer.ts` と同じ）。"""
    k, c = error_kind.strip(), corrected.strip()
    if k and not k.endswith("。"):
        k += "。"
    if not c:
        return k
    if "。" in c:      # 文で書いてあれば、そのまま刷る
        return k + c
    japanese = any("\u3040" <= ch <= "\u30ff" or "\u3400" <= ch <= "\u9fff" or ch in "々〆" for ch in c)
    return f"{k}「{c}」と直しましょう。" if japanese else f"{k}“{c}” と直しましょう。"


def _compose(issue: Issue) -> None:
    if issue.text.on_answer_auto:
        issue.text = issue.text.model_copy(update={"on_answer": compose_on_answer(issue.text.error_kind, issue.text.corrected)})


def add_issue(assignment: Assignment, answer: Answer, data: IssueCreate) -> Issue:
    """指摘を足す。同じ ID があれば、それを返す（再送）。"""
    for existing in answer.issues:
        if existing.id == data.id:
            return existing
    q = _question(assignment, data.question_id)
    issue = Issue(id=data.id, question_id=q.id, item_id=data.item_id, extra_id=None, section_id=data.section_id,
                  kind=data.kind, category=data.category or "途中から誤り", question_type=data.question_type or q.question_type,
                  deduction=data.deduction, target=data.target.model_copy(deep=True), text=data.text.model_copy(),
                  needs_position_check=False, legacy={})
    answer.issues.append(issue)
    yield_to_others(answer, issue)
    _normalize(assignment, answer, issue, data.category is not None)
    _compose(issue)
    score_answer(assignment, answer)      # エンジンが数えられない点の付け方は、保存する前に断る
    return issue


def remember_section(assignment: Assignment, answer: Answer, issue: Issue) -> None:
    """人が選んだ区分を、課題に覚える。同じ枠で次に指摘するとき（ほかの答案でも）の初期値にする。採点には使わない。"""
    question = _question(assignment, issue.question_id)
    if len(question.sections) < 2 or issue.item_id is not None or issue.category == "白紙" or issue.section_id is None:
        return          # 区分を項目や白紙から決めたときは、人が選んだ物ではない
    field = next(f for f in answer.fields if f.id == issue.target.field_id)
    x, y = (field.box[0] + field.box[2]) / 2, (field.box[1] + field.box[3]) / 2
    slots = assignment.field_section_defaults
    near = [(abs(s.x - x) + abs(s.y - y), n) for n, s in enumerate(slots) if (s.question_id, s.page) == (question.id, field.page)
            and abs(s.x - x) <= SAME_SLOT[0] and abs(s.y - y) <= SAME_SLOT[1]]
    if near:
        del slots[min(near)[1]]
    slots.append(FieldSectionDefault(question_id=question.id, page=field.page, x=x, y=y, section_id=issue.section_id))


def refit_issues(old: Assignment, new: Assignment, answer: Answer) -> None:
    """課題を直した後に、答案の指摘を新しい配点と区分へ合わせる。人が選んだ点は変えない（白紙で落とす満点だけは付いていく）。"""
    after = {q.id: q for q in new.questions}
    for q in old.questions:
        issues = [i for i in answer.issues if i.question_id == q.id]
        now = after.get(q.id)
        if now is None or not issues:
            continue
        section_of = {i.id: i.section_id for i in now.items}
        before, points = {s.id: s.max_points for s in q.sections}, {s.id: s.max_points for s in now.sections}
        blank, blank_sections = is_blank_question(q, answer), _blank_sections(q, issues)
        for issue in issues:
            if issue.category == "白紙" and blank:
                issue.deduction = now.max_points
            elif issue.category == "白紙" and issue.section_id in blank_sections and issue.deduction == before[issue.section_id]:
                issue.deduction = points.get(issue.section_id, issue.deduction)
            if issue.item_id in section_of:
                issue.section_id = section_of[issue.item_id]
            elif not now.sections:
                issue.section_id = None


def find_issue(answer: Answer, issue_id: str) -> Issue:
    for issue in answer.issues:
        if issue.id == issue_id:
            return issue
    raise StudioError("NOT_FOUND", "指摘が見つかりません。", "画面を読み込み直してください。", status=404)


def yield_to_others(answer: Answer, issue: Issue) -> None:
    """下線の端がほかの指摘の下線に少しかかったら、かかった分だけ縮める。

    続け字などで語の端が分けられないと、隣り合う2つの指摘の下線が重なり、紙に刷れなくなる。人に引き直させない。
    片方がもう片方の中に入る時と、半分より多く重なる時は、選んだ場所そのものが同じなので触らない。
    """
    if issue.target.type != "spans" or issue.target.mark != "underline":
        return
    others = [s for i in answer.issues if i.id != issue.id and i.target.type == "spans" and i.target.mark == "underline"
              and i.target.field_id == issue.target.field_id for s in i.target.spans]
    for span in issue.target.spans:
        for other in others:
            overlap = min(span.x1, other.x1) - max(span.x0, other.x0)
            inside = (span.x0 <= other.x0 and other.x1 <= span.x1) or (other.x0 <= span.x0 and span.x1 <= other.x1)
            if other.line != span.line or overlap <= 0 or inside or overlap > 0.5 * min(span.x1 - span.x0, other.x1 - other.x0):
                continue
            if span.x0 < other.x0:
                span.x1 = other.x0 - 0.002
            else:
                span.x0 = other.x1 + 0.002


def patch_issue(assignment: Assignment, answer: Answer, issue_id: str, patch: IssuePatch) -> Issue:
    issue = find_issue(answer, issue_id)
    sent = patch.model_fields_set
    for name in sent:
        value = getattr(patch, name)
        if value is None and name not in ("item_id", "section_id"):
            raise StudioError("VALIDATION_ERROR", "空にできない項目です。", "値を入れてください。",
                              where={"answer_id": answer.id, "issue_id": issue_id})
        setattr(issue, name, value.model_copy(deep=True) if hasattr(value, "model_copy") else value)
    if "target" in sent:
        issue.needs_position_check = False
        yield_to_others(answer, issue)
    if sent - {"text", "question_type"}:
        # 点か種類を変えたのに類型が送られなければ、類型を決め直す
        _normalize(assignment, answer, issue, "category" in sent or not sent & {"kind", "deduction"})
    _compose(issue)
    score_answer(assignment, answer)
    return issue


def remove_issue(answer: Answer, issue_id: str) -> None:
    answer.issues.remove(find_issue(answer, issue_id))


def blank_questions(assignment: Assignment, answer: Answer) -> set[str]:
    return {q.id for q in assignment.questions if is_blank_question(q, answer)}


def unblank_judged(assignment: Assignment, answer: Answer, question_ids: set[str]) -> None:
    """点を取ったと人が判定した設問の「空欄」を「文」に直す。薄い字の欄は、自動で「空欄」になることがある。

    `question_ids` の設問だけを見る。白紙の指摘がある設問は、人が白紙と決めた物なので変えない。
    """
    gained = {j.item_id for j in answer.judgements if j.result == "得た" or (j.result == "裁量" and j.points)}
    for q in assignment.questions:
        if q.id in question_ids and q.method != "減点" and any(i.id in gained for i in q.items) \
                and not any(i.question_id == q.id and i.category == "白紙" for i in answer.issues) and is_blank_question(q, answer):
            for f in answer_fields(answer, q.id):
                f.content = "文"


def unmarked_questions(assignment: Assignment, answer: Answer) -> list[str]:
    """まだ採点していない減点の設問。指摘がなければ満点になるので、点だけでは、確かめた満点と見分けられない。

    ○・指摘・判定・短評がある設問と、白紙の設問は、採点した物とみなす。画面の `lib/unmarked.ts` と同じ決まり。
    """
    judged = {j.item_id for j in answer.judgements}
    marked = {*answer.correct, *(i.question_id for i in answer.issues), *(c.question_id for c in answer.comments if c.body.strip())}
    return [q.id for q in assignment.questions if q.method == "減点" and q.id not in marked
            and not any(i.id in judged for i in q.items) and not is_blank_question(q, answer)]


def settled_questions(assignment: Assignment, answer: Answer) -> list[str]:
    """採点の済んだ答案（取り込んだ答案・前の版で書き出した答案）で、○ とみなす設問。指摘のない減点の設問。"""
    found = {i.question_id for i in answer.issues}
    return [q.id for q in assignment.questions if q.method == "減点" and q.id not in found]


def put_correct(assignment: Assignment, answer: Answer, question_ids: list[str], on: bool) -> None:
    """減点の設問を「正しい」とする・取り消す。送られた設問だけを変える。"""
    allowed = {q.id for q in assignment.questions if q.method == "減点"}
    if not allowed.issuperset(question_ids):
        raise StudioError("VALIDATION_ERROR", "○を付けられない設問です。", "設問を選び直してください。", where={"answer_id": answer.id})
    chosen = (set(answer.correct) | set(question_ids)) if on else set(answer.correct) - set(question_ids)
    answer.correct = [q.id for q in assignment.questions if q.id in chosen]


def put_judgements(assignment: Assignment, answer: Answer, inputs: list[JudgementInput]) -> None:
    """送られた項目だけを変える。`result: null` は未判定に戻す。"""
    items = {i.id: (q, i) for q in assignment.questions for i in q.items}
    used = {i.item_id for i in answer.issues if i.item_id}
    allowed = _scorer().方式ごとの結果
    kept = {j.item_id: j for j in answer.judgements}
    touched = set()
    for data in inputs:
        where = {"answer_id": answer.id}
        if data.item_id not in items:
            raise StudioError("VALIDATION_ERROR", "項目が見つかりません。", "項目を選び直してください。", where=where)
        q, item = items[data.item_id]
        where["question_id"] = q.id
        touched.add(q.id)
        if data.item_id in used:
            raise StudioError("ITEM_HAS_ISSUE", "この項目には指摘があります。", "指摘のほうで点を直してください。", status=409, where=where)
        if data.result is None:
            kept.pop(data.item_id, None)
            continue
        if data.result not in allowed[q.method]:
            raise StudioError("VALIDATION_ERROR", "この設問では使えない判定です。", "判定を選び直してください。", where=where)
        if data.result == "裁量" and not (data.points is not None and 0 <= data.points <= item.points):
            raise StudioError("INVALID_DEDUCTION", f"点は 0〜{item.points} にしてください。", "点を選び直してください。", where=where)
        kept[data.item_id] = ItemJudgement(item_id=data.item_id, result=data.result,
                                           points=data.points if data.result == "裁量" else None, blank=False, legacy={})
    answer.judgements = [kept[i] for i in items if i in kept]
    unblank_judged(assignment, answer, touched)
    score_answer(assignment, answer)
