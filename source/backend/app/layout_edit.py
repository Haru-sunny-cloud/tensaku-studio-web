"""枠と行の変更（契約書 §4.4）。答案（`Answer`）を直接書き換え、保存は呼び手（`Store.update_answer`）がする。

- 優先順は 人の修正 ＞ 型 ＞ 自動検出。検出のやり直しは、人が直した枠を動かさない。
- 行が変わった欄の指摘は `needs_position_check` にするだけで、下線は動かさない。
"""
from __future__ import annotations

from pathlib import Path

from . import StudioError
from .cv import layout_detect as detect
from .cv.page_cache import PageCache
from .engine_adapter import edit_checks
from .models import (
    Answer, Assignment, Box, Field, FieldEdit, FieldEditInput, Row, Settings, SnapCreateRequest, TranscriptInput,
)
from .scoring import blank_questions, unblank_judged
from .storage import not_found, now, settle_layout_status

EXCLUDED_ROLES = ("score", "number", "total", "grader")     # 解答欄の中にあっても、答案の墨に数えない枠
LINKED_ROLES = ("answer", "score", "number")                # 設問に結ばないと使えない枠
SHEET_ROLES = ("total", "grader", "overall", "message", "name")     # 設問に結ばない枠
SAME_LINE = 0.002       # 行の線がこれだけ（約1.7pt）しか動かなければ、同じ行とみなす
SAME_FIELD = 0.5        # 検出し直した枠と、前の枠を同じ物とみなす重なり
SAME_PLACE = 0.004      # 写した枠と前の枠の差がこれだけ（約3pt）までなら、動かさない
MIN_SIDE = 0.004


class Pages:
    """1回の変更の間だけ使う、答案のページの画素と直線。"""

    def __init__(self, cache: PageCache, pdf: Path, answer: Answer):
        self._cache, self._pdf, self._key = cache, pdf, answer.normalized_sha256
        self._layouts: dict[int, detect.PageLayout] = {}
        self.size = (answer.page_width_pt, answer.page_height_pt)

    def gray(self, page: int):
        return self._cache.gray(self._pdf, page, doc_key=self._key)

    def layout(self, page: int) -> detect.PageLayout:
        if page not in self._layouts:
            self._layouts[page] = detect.analyze_page(self.gray(page), page)
        return self._layouts[page]


def _invalid(message: str, fix: str, answer: Answer, field: Field | None = None, code: str = "VALIDATION_ERROR",
             status: int = 422) -> StudioError:
    where = {"answer_id": answer.id}
    if field is not None:
        where |= {"field_id": field.id, "page": field.page, "question_id": field.question_id}
    return StudioError(code, message, fix, status=status, where=where)


def _find(answer: Answer, field_id: str | None) -> Field:
    for f in answer.fields:
        if f.id == field_id:
            return f
    raise not_found("枠")


def _issues_on(answer: Answer, field: Field):
    return [i for i in answer.issues if i.target.field_id == field.id]


def _refuse_if_used(answer: Answer, field: Field) -> None:
    if _issues_on(answer, field):
        raise _invalid("この枠には指摘が付いています。", "先に指摘を消すか、別の枠へ付け直してください。", answer, field, "ITEM_IN_USE", 409)


# ---------------------------------------------------------------- 行

def _middle(line, field: Field) -> float:
    return line[0] + line[1] * (field.box[0] + field.box[2]) / 2


def _same_rows(old: list[Row], new: list[Row], field: Field) -> bool:
    return len(old) == len(new) and all(
        abs(_middle(a.top, field) - _middle(b.top, field)) <= SAME_LINE
        and abs(_middle(a.bottom, field) - _middle(b.bottom, field)) <= SAME_LINE for a, b in zip(old, new))


def _carry_texts(old: list[Row], new: list[Row], field: Field) -> list[Row]:
    """打ち込んだ文を、同じ高さの行へ引き継ぐ。"""
    out, taken = [], set()
    for row in new:
        y, reach = _middle(row.bottom, field), 0.4 * abs(_middle(row.bottom, field) - _middle(row.top, field))
        near = [(abs(_middle(o.bottom, field) - y), n) for n, o in enumerate(old) if o.text is not None and n not in taken]
        gap, n = min(near, default=(1.0, -1))
        if gap <= reach:
            taken.add(n)
            row = row.model_copy(update={"text": old[n].text})
        out.append(row)
    return out


def _set_rows(answer: Answer, field: Field, rows: list[Row], origin: str) -> None:
    """行を差し替える。線が変わったときだけ、その欄の下線の指摘に確認の印を付ける。"""
    if _same_rows(field.rows, rows, field):
        return
    field.rows, field.rows_origin = rows, origin
    field.legacy = {k: v for k, v in field.legacy.items() if k != "行の位置"}
    for issue in _issues_on(answer, field):
        if issue.target.type == "spans":
            issue.needs_position_check = True


def _measure_rows(answer: Answer, field: Field, pages: Pages) -> None:
    """解答欄の行を画像から求め直す。"""
    exclude = [f.box for f in answer.fields if f.page == field.page and not f.deleted and f.role in EXCLUDED_ROLES]
    found, origin = detect.compute_rows(pages.gray(field.page), field.box, exclude, pages.layout(field.page))
    had_rows = bool(field.rows)
    _set_rows(answer, field, _carry_texts(field.rows, [Row.model_validate(r) for r in found], field), origin)
    # 「空欄」は、書いてある行の有無が変わったときだけ付け外しする（人が選んだ値を残すため）
    if field.rows and not had_rows and field.content == "空欄":
        field.content = "文"
    elif not field.rows and field.content in (None, "文") and not _issues_on(answer, field):
        field.content = "空欄"


# ---------------------------------------------------------------- 人の修正

def _check_box(answer: Answer, box: Box | None, field: Field | None = None) -> Box:
    if box is None or not (0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1) \
            or min(box[2] - box[0], box[3] - box[1]) < MIN_SIDE:
        raise _invalid("枠の位置が正しくありません。", "ページの中で囲み直してください。", answer, field)
    return box


def _snap(box: Box, page: int, handles, pages: Pages) -> tuple[Box, bool]:
    moved, snapped = detect.snap_box_to_lines(pages.gray(page), box, pages.size, handles, pages.layout(page))
    moved = tuple(min(1.0, max(0.0, v)) for v in moved)
    if moved[2] - moved[0] < MIN_SIDE or moved[3] - moved[1] < MIN_SIDE:
        return box, False
    return moved, snapped


def _new_id(answer: Answer, role: str, question_id: str | None) -> str:
    base = role if question_id is None else question_id if role == "answer" else f"{question_id}/{role}"
    used = {f.id for f in answer.fields}
    if base not in used and not (role == "answer" and question_id is None):
        return base
    n = 1 if role == "answer" else 2
    while f"{base}-{n}" in used:
        n += 1
    return f"{base}-{n}"


def _relabel(assignment: Assignment, answer: Answer, field: Field, e: FieldEditInput, pages: Pages) -> None:
    sent = e.model_fields_set
    role = e.role if "role" in sent else field.role
    question_id = e.question_id if "question_id" in sent else field.question_id
    if role in SHEET_ROLES:
        question_id = None
    if question_id is not None and all(q.id != question_id for q in assignment.questions):
        raise _invalid("設問が見つかりません。", "設問を選び直してください。", answer, field)
    if (role, question_id) != (field.role, field.question_id):
        _refuse_if_used(answer, field)
    if role != field.role:
        field.legacy = {}
        field.role, field.question_id = role, question_id
        field.content, field.script, field.rows, field.rows_origin = None, None, [], None
        if role == "answer":
            field.content, field.script = "文", "mixed"
            _measure_rows(answer, field, pages)
    field.question_id = question_id
    if role != "answer":
        return
    if "content" in sent:
        if e.content == "空欄" and any(i.category != "白紙" for i in _issues_on(answer, field)):
            _refuse_if_used(answer, field)
        field.content = e.content
    if "script" in sent:
        field.script = e.script


def _edit_one(assignment: Assignment, answer: Answer, e: FieldEditInput, pages: Pages) -> None:
    if any(getattr(e, name) is None for name in e.model_fields_set - {"id", "question_id"}):
        raise _invalid("空にできない項目です。", "値を入れてください。", answer)
    handles, snapped = e.handles or [], False

    if e.action == "create":
        if e.id is not None or e.role is None or e.page is None or not 1 <= e.page <= answer.page_count:
            raise _invalid("足す枠の種類かページがありません。", "枠の種類を選んで、囲み直してください。", answer)
        box = _check_box(answer, e.box)
        if e.snap:
            box, snapped = _snap(box, e.page, ["left", "top", "right", "bottom"], pages)
        field = Field(id="", question_id=None, role="note", page=e.page, box=box, origin="manual", confirmed=False, deleted=False,
                      content=None, script=None, rows=[], rows_origin=None, auto=None, edit=None, legacy={})
        _relabel(assignment, answer, field, e, pages)
        if field.role == "answer" and "content" in e.model_fields_set and not field.rows and e.content == "文":
            field.content = "空欄"       # 画面は「文」で送ってくる。書いてある行がなければ空欄
        field.id = _new_id(answer, field.role, field.question_id)
        answer.fields.append(field)
    else:
        field = _find(answer, e.id)
        if field.deleted and e.action != "revert":
            raise not_found("枠")
        if e.action == "revert":
            if field.auto is None:
                raise _invalid("この枠には、自動で見つけた位置がありません。", "「元に戻す」を使うか、枠を動かしてください。", answer, field)
            field.box, field.deleted, field.edit = field.auto.box, False, None
            field.origin = "auto" if field.auto.source == "detect" else "template"
            if field.role == "answer":
                _measure_rows(answer, field, pages)
            return
        if e.action == "delete":
            _refuse_if_used(answer, field)
            field.deleted = True
        elif e.action in ("move", "resize"):
            box = _check_box(answer, e.box, field)
            if e.snap:
                box, snapped = _snap(box, field.page, handles if e.action == "resize" else None, pages)
            upright = (box[1], box[3]) != (field.box[1], field.box[3])
            field.box = box
            if field.role == "answer" and upright:
                _measure_rows(answer, field, pages)
        elif e.action == "relabel":
            _relabel(assignment, answer, field, e, pages)
        elif e.action == "rows":
            if field.role != "answer" or e.rows is None:
                raise _invalid("行を直せるのは解答欄だけです。", "解答欄を選んでください。", answer, field)
            if any(_middle(r.top, field) >= _middle(r.bottom, field) for r in e.rows) \
                    or any(_middle(a.bottom, field) >= _middle(b.bottom, field) for a, b in zip(e.rows, e.rows[1:])):
                raise _invalid("行の並びが正しくありません。", "上から順に、行を置き直してください。", answer, field)
            _set_rows(answer, field, e.rows, "manual")
    field.origin = "manual"
    field.edit = FieldEdit(op=e.action, box=field.box, handles=handles, snapped=snapped, at=now())


def apply_edits(assignment: Assignment, answer: Answer, edits: list[FieldEditInput], pages: Pages) -> None:
    if not edits:
        raise _invalid("変える枠がありません。", "枠を選んでください。", answer)
    for e in edits:
        _edit_one(assignment, answer, e, pages)
    settle_layout_status(answer)


def create_around(assignment: Assignment, answer: Answer, data: SnapCreateRequest, pages: Pages) -> Field:
    """枠の外をなぞった所に、その設問の解答欄を足す。なぞった所がもうその設問の解答欄の中なら、その枠を返す。

    人が今なぞって設問を選んだ枠なので、確かめた印を付ける（ほかの枠の印は変えない）。
    """
    if not 1 <= data.page <= answer.page_count:
        raise _invalid("ページがありません。", "ページを開き直してください。", answer)
    x0, y0, x1, y1 = data.rect
    if not (0 <= x0 <= x1 <= 1 and 0 <= y0 <= y1 <= 1):
        raise _invalid("なぞった所が正しくありません。", "ページの中をなぞってください。", answer)
    own = [f for f in answer.fields if f.role == "answer" and not f.deleted and f.page == data.page]
    x, y = (x0 + x1) / 2, (y0 + y1) / 2
    for f in own:
        if f.question_id == data.question_id and f.box[0] <= x <= f.box[2] and f.box[1] <= y <= f.box[3]:
            return f
    edit = FieldEditInput(id=None, action="create", snap=False, role="answer", question_id=data.question_id, page=data.page,
                          box=_around(own, data.rect), content="文", script="mixed")
    _edit_one(assignment, answer, edit, pages)
    field = answer.fields[-1]
    field.confirmed = True
    settle_layout_status(answer)
    return field


def discard_created(answer: Answer, field_id: str) -> None:
    """枠の外をなぞって足した枠を、指摘を書かずにやめたとき。足した枠そのものをなくす（消した印は残さない）。

    指摘の付いた枠と、検出や型から来た枠は消さない。
    """
    field = _find(answer, field_id)
    if field.auto is not None or field.edit is None:
        raise _invalid("この枠は、なぞって足した枠ではありません。", "消すときは「枠を直す」で消してください。", answer, field)
    _refuse_if_used(answer, field)
    answer.fields.remove(field)
    settle_layout_status(answer)


def _around(own: list[Field], rect: Box) -> Box:
    """なぞった行を、本文の幅まで広げた枠。ほかの解答欄には重ねない（FE の `lib/outsideField.ts` の `boxAround` と同じ式）。"""
    grow = max(0.006, (0.022 - (rect[3] - rect[1])) / 2)
    y0, y1, middle = max(0.0, rect[1] - grow), min(1.0, rect[3] + grow), (rect[1] + rect[3]) / 2
    x0 = max(0.0, min([rect[0] - 0.012, *(f.box[0] for f in own)]))
    x1 = min(1.0, max([rect[2] + 0.012, *(f.box[2] for f in own)]))
    for f in own:
        if min(x1, f.box[2]) <= max(x0, f.box[0]) or min(y1, f.box[3]) <= max(y0, f.box[1]):
            continue
        if (f.box[1] + f.box[3]) / 2 > middle:
            y1 = min(y1, max(f.box[1], middle + 0.006))
        else:
            y0 = max(y0, min(f.box[3], middle - 0.006))
    return x0, y0, x1, y1


def _link_rest(assignment: Assignment, fields: list[Field]) -> None:
    """設問の決まっていない枠を、用紙の順で設問に当てる。"""
    fields = [f for f in fields if f.role in LINKED_ROLES]
    links = detect.link_by_order([f.model_dump(include={"question_id", "role", "page", "box", "auto"}) for f in fields],
                                 [q.id for q in assignment.questions])
    for f, question_id in zip(fields, links):
        if f.question_id is None and question_id is not None and not f.confirmed:
            f.question_id = question_id
            if f.auto is not None:
                f.auto.reasons = [r for r in f.auto.reasons if r != "unlinked"] + ["linked_by_order"]


def confirm(assignment: Assignment, answer: Answer, field_ids: list[str] | None, settings: Settings) -> None:
    """枠を確かめた印を付ける。`None` は、どのページの枠も、小問番号の弱い候補も含めて全部。

    枠のない設問があっても、ある枠は確定できる（足りない枠は `edit_checks` が書き出しの前に知らせる）。
    """
    active = [f for f in answer.fields if not f.deleted]
    if field_ids is None:
        _link_rest(assignment, active)
        chosen = active
    else:
        chosen = [f for i in field_ids for f in [_find(answer, i)] if not f.deleted]
    for f in chosen:
        if f.role in LINKED_ROLES and f.question_id is None and not f.confirmed:
            raise _invalid("設問の決まっていない枠があります。", "枠を選んで設問を決めるか、いらない枠を消してください。", answer, f, "FIELD_REQUIRED")
    if field_ids is None:
        some = any(f.role == "answer" for f in active)      # 解答欄が1つもなければ、確かめる物がない
        missing = next((c for c in edit_checks(assignment, answer, settings) if c.code == "FIELD_REQUIRED"
                        and (c.where.question_id is None or not some)), None)
        if missing is not None:
            raise StudioError(missing.code, missing.message, missing.fix, where=missing.where.model_dump())
    for f in chosen:
        f.confirmed = True
    settle_layout_status(answer)


def put_transcript(answer: Answer, data: TranscriptInput) -> None:
    """行の文を入れる。変わった行の指摘は、古い字の番号を捨てる（位置から見積もり直させる）。"""
    field = _find(answer, data.field_id)
    if field.deleted or field.role != "answer" or len(data.texts) != len(field.rows):
        raise _invalid("行の数が合いません。", "画面を読み込み直してください。", answer, field)
    texts = [None if t is None or not t.strip() else " ".join(t.splitlines()) for t in data.texts]
    changed = {n for n, (row, text) in enumerate(zip(field.rows, texts)) if row.text != text}
    field.rows = [row.model_copy(update={"text": text}) for row, text in zip(field.rows, texts)]
    for issue in _issues_on(answer, field):
        target = issue.target
        if not any(s.line in changed for s in target.spans):
            continue
        spans = [s.model_copy(update={"chars": None}) if s.line in changed else s for s in target.spans]
        update: dict = {"spans": spans}
        if target.text:         # 前に読み取った字が、打った文と違う時は捨てる
            pieces = target.text.split("\n")
            if len(pieces) != len(spans) or any(p not in (texts[s.line] or "") for p, s in zip(pieces, spans)
                                                if 0 <= s.line < len(texts)):
                update |= {"text": "", "text_source": None}
        issue.target = target.model_copy(update=update)


# ---------------------------------------------------------------- 検出・型の結果を入れる

def _overlap(a: Box, b: Box) -> tuple[float, float]:
    """（和に対する重なり, 小さいほうに対する重なり）"""
    cross = max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    sizes = [(v[2] - v[0]) * (v[3] - v[1]) for v in (a, b)]
    return cross / max(1e-9, sum(sizes) - cross), cross / max(1e-9, min(sizes))


def _near(a: Box, b: Box) -> bool:
    """スキャンのずれの分だけ違う、用紙の同じ所の枠か。"""
    return all(abs((a[i] + a[i + 2]) - (b[i] + b[i + 2])) / 2 <= 0.05 for i in (0, 1))


def _likeness(old: Field, new: Field) -> float:
    if old.page != new.page or old.role != new.role:
        return 0.0
    return max(_overlap(b, new.box)[0] for b in ([old.box, old.auto.box] if old.auto else [old.box]))


# ---------------------------------------------------------------- 同じ課題のほかの答案へ引き継ぐ

def touched(answer: Answer) -> bool:
    """人が枠を直した答案か。"""
    return any(f.edit is not None for f in answer.fields)


def carried_fields(answer: Answer) -> list[Field]:
    """ほかの答案へ写す枠。全部確かめてあれば全部、確かめている途中なら人が足した・直した枠だけ。"""
    active = [f for f in answer.fields if not f.deleted and (f.role not in LINKED_ROLES or f.question_id is not None)]
    return active if answer.layout_status == "confirmed" else [f for f in active if f.edit is not None]


def carry_fields(assignment: Assignment, answer: Answer, source: list[Field], found: list[dict], gone: list[Field],
                 changed_ids: frozenset[str] = frozenset()) -> bool:
    """別の答案で人が足した・直した枠（`source`）を、この答案の位置に合わせた `found` で写す。→ 変わったか

    - 人が枠を直した答案には何もしない
    - 前からある枠を動かすのは、元の答案で人が直した枠だけ。ほかは、この答案で足りない枠を足すだけ
    - `gone`（元の答案で人が消した枠）は、指摘の付いていない自動の枠だけを外す
    - 写した枠には確かめた印を付けない。この答案で確かめてある枠は、元の答案で今変えた枠（`changed_ids`）でなければ、
      位置も印もそのまま残す（枠を1つ足しただけで、ほかの枠まで確かめ直させない）
    """
    if touched(answer):
        return False
    used = {i.target.field_id for i in answer.issues}
    written = {q.id for q in assignment.questions} - blank_questions(assignment, answer)
    origin = {f.id: f for f in source}
    taken: set[str] = set()
    changed = False

    def partner(wanted: Field, box: Box) -> Field | None:
        rest = [f for f in answer.fields if f.id not in taken and not f.deleted and f.page == wanted.page]
        # 番号が同じでも、検出か型から来た枠でなければ、同じ枠とは限らない
        same = next((f for f in rest if f.id == wanted.id and f.auto is not None
                     and (_near(f.auto.box, wanted.auto.box) if wanted.auto else f.auto.source == "template")), None)
        if same is not None:
            return same
        near = [(_overlap(f.box, b)[0], n) for n, f in enumerate(rest) if f.role == wanted.role
                for b in (box, *([wanted.auto.box] if wanted.auto else []))]
        likeness, n = max(near, default=(0.0, 0))
        return rest[n] if likeness >= SAME_FIELD else None

    for f in gone:
        old = partner(f, f.box)
        if old is not None and old.auto is not None and old.id not in used:
            answer.fields.remove(old)
            changed = True

    known = {q.id for q in assignment.questions}
    for item in found:
        new = Field.model_validate(item)
        wanted = origin.get(new.id)
        if wanted is None or (new.question_id is not None and new.question_id not in known):
            continue
        old = partner(wanted, new.box)
        if old is None:
            same_role = [f for f in answer.fields if f.page == new.page and f.role == new.role and not f.deleted]
            if any(_overlap(f.box, new.box)[1] >= SAME_FIELD for f in same_role):
                continue        # 大きさは違っても、同じ所にもう枠がある
            if new.role == "number" and any(f.role == "number" and not f.deleted and f.question_id == new.question_id for f in answer.fields):
                continue        # 小問番号は1つの設問に1つ。この答案の番号は別の所にある
            others = [f for f in answer.fields if f.role == "answer" and not f.deleted and f.question_id == new.question_id]
            if new.role == "answer" and others and all(f.content == "空欄" for f in others):
                continue        # 白紙の設問に印刷の英文の枠を足すと、白紙でなくなる
            if any(f.id == new.id for f in answer.fields):
                new.id = _new_id(answer, new.role, new.question_id)
            answer.fields.append(new)
            taken.add(new.id)
            changed = True
            continue
        taken.add(old.id)
        moved = max(abs(a - b) for a, b in zip(old.box, new.box)) > SAME_PLACE
        fixed = wanted.edit is not None or (wanted.auto is not None and wanted.auto.source == "template")
        if old.confirmed and wanted.id not in changed_ids:
            continue
        if not fixed or old.auto is None or ((old.role, old.question_id) == (new.role, new.question_id) and not moved):
            continue
        if old.id in used:
            if (old.role, old.question_id) != (new.role, new.question_id):
                continue        # 指摘の付いた欄は、設問を変えない
            if new.content == "空欄":
                new.content = old.content
        same_rows = old.role == new.role and _same_rows(old.rows, new.rows, new)
        new.id, new.rows = old.id, old.rows if same_rows else _carry_texts(old.rows, new.rows, new)
        if not same_rows:
            for issue in _issues_on(answer, old):
                issue.needs_position_check = issue.needs_position_check or issue.target.type == "spans"
        answer.fields[answer.fields.index(old)] = new
        changed = True
    if changed:
        unblank_judged(assignment, answer, written)     # 写した枠が空欄に見えても、人の判定を消さない
        answer.fields.sort(key=lambda f: (f.page, f.box[1], f.box[0]))
        settle_layout_status(answer)
    return changed


def merge_detected(assignment: Assignment, answer: Answer, found: list[dict], discard_edits: bool) -> None:
    """検出か型の結果（`Field` の形の dict）を答案へ入れる。`auto` だけを書き換え、人の修正と指摘の付いた欄を残す。"""
    known = {q.id for q in assignment.questions}
    old_fields = list(answer.fields)
    written = known - blank_questions(assignment, answer)
    used = {i.target.field_id for i in answer.issues}
    fresh = [Field.model_validate(f) for f in found]
    pairs = sorted(((_likeness(o, n), a, b) for a, o in enumerate(old_fields) for b, n in enumerate(fresh)), reverse=True)
    partner: dict[int, int] = {}        # 新しい枠 → 前の枠
    for likeness, a, b in pairs:
        if likeness >= SAME_FIELD and b not in partner and a not in partner.values():
            partner[b] = a

    kept: list[Field] = []              # 前からある番号のまま残す枠
    added: list[Field] = []
    for b, new in enumerate(fresh):
        if new.question_id is not None and new.question_id not in known:
            new.question_id = None
            new.auto.reasons.append("unlinked")
    _link_rest(assignment, fresh)       # 設問の名前が違う型を写したとき
    for b, new in enumerate(fresh):
        old = old_fields[partner[b]] if b in partner else None
        if old is None:
            added.append(new)
            continue
        same_place = old.confirmed and new.question_id in (None, old.question_id) \
            and max(abs(a - b) for a, b in zip(old.box, new.box)) <= SAME_PLACE
        if not discard_edits and (old.edit is not None or old.auto is None or same_place):
            if old.auto is not None:
                old.auto = new.auto
            kept.append(old)
            continue
        same = _same_rows(old.rows, new.rows, new)
        new.rows = old.rows if same else _carry_texts(old.rows, new.rows, new)
        if old.id not in used:
            added.append(new)
            continue
        new.id, new.question_id = old.id, old.question_id       # 指摘の付いた欄は、番号と設問を変えない
        if not same:
            for issue in _issues_on(answer, old):
                issue.needs_position_check = issue.needs_position_check or issue.target.type == "spans"
        if new.content == "空欄" and old.content != "空欄":
            new.content = old.content
        kept.append(new)
    matched = set(partner.values())
    kept += [old for a, old in enumerate(old_fields) if a not in matched
             and (old.id in used or (not discard_edits and (old.edit is not None or old.auto is None)))]

    answer.fields = kept
    for new in added:
        # 残した枠と大きさは違っても同じ所にある枠は、二重になるので足さない
        if any(f.page == new.page and f.role == new.role and _overlap(f.box, new.box)[1] >= SAME_FIELD for f in kept):
            continue
        if any(f.id == new.id for f in answer.fields):
            new.id = _new_id(answer, new.role, new.question_id)
        answer.fields.append(new)
    unblank_judged(assignment, answer, written)         # 検出し直して空欄に見えても、人の判定を消さない
    answer.fields.sort(key=lambda f: (f.page, f.box[1], f.box[0]))
    answer.layout_status = "review"
