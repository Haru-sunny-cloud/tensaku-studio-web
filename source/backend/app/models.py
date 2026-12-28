"""統一契約書 §2.2 の型。契約書から写した物なので、変えるときは契約書を先に直す。"""
from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field as PField

class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

Box = tuple[float, float, float, float]
LineEq = tuple[float, float]
XRange = tuple[float, float]
CharRange = tuple[int, int]
Point = tuple[float, float]
Legacy = dict[str, Any]
Method = Literal["加点", "減点", "一致"]
QuestionType = Literal["和訳", "空所補充", "整序", "正誤", "選択", "英作文", "内容説明", "文構造"]
IssueKind = Literal["通常", "うっかり", "判読できない", "減点なし"]
IssueCategory = Literal["途中から誤り", "別解で誤り", "方針から誤り", "白紙", "減点なし", "別解で正解"]
ItemResult = Literal["得た", "得ていない", "減点", "減点なし", "当てはまらない", "裁量"]
FieldRole = Literal["answer", "score", "total", "grader", "overall", "message", "number", "name", "note"]
FieldContent = Literal["文", "記号", "空欄"]
Script = Literal["en", "ja", "mixed"]
EditOp = Literal["create", "move", "resize", "relabel", "rows", "delete"]
FieldEditAction = Literal["revert"] | EditOp
AnswerStatus = Literal["not_started", "editing", "exported"]
LayoutStatus = Literal["pending", "detecting", "review", "confirmed", "failed"]
WritingStyle = Literal["短め", "従来"]
ReturnForm = Literal["まとめた形", "今の形"]
Severity = Literal["stop", "warn"]
JobStatus = Literal["queued", "running", "succeeded", "failed", "superseded"]
ExportStatus = Literal["queued", "running", "succeeded", "blocked", "failed"]
Confidence = Literal["high", "medium", "low"]
TextSource = Literal["transcript", "ocr", "manual"]
FocusKey = Literal["overall.reply", "overall.good", "overall.weak", "overall.improve", "overall.next",
                   "student_name", "grader_name", "student_comment", "issue.corrected", "issue.on_answer", "issue.why"]

# ---- project.json ----

class Project(Model):
    schema_version: Literal[1]
    id: str
    name: str
    revision: int
    created_at: str
    updated_at: str
    assignments: list[Assignment]
    answers: list[Answer]
    completed: bool | None = None       # 人が決めた「完了」。None の間は、全部書き出したら完了とみなす。前の版の案件には欄がない

class Assignment(Model):
    id: str
    legacy_id: str
    subject: Literal["英語"]
    course: str
    round: int
    max_points: int
    template_id: str | None
    questions: list[Question]
    legacy: Legacy
    answer_key_pdf: AnswerKeyPdf | None = None      # 解答解説の PDF。前の版で保存した案件には欄がない
    field_section_defaults: list[FieldSectionDefault] = PField(default_factory=list)      # 同じ枠で前に選んだ区分

class KeyPlace(Model):
    """解答解説の中の、設問の場所。y はページの高さに対する割合。"""
    page: int
    y: float
    basis: KeyPlace | None = None       # 「【採点基準】」の節での場所

class FieldSectionDefault(Model):
    question_id: str
    page: int
    x: float            # 枠の中心。枠の番号や並びは答案ごとにずれるので、位置で同じ枠とみなす
    y: float
    section_id: str

class AnswerKeyPdf(Model):
    filename: str
    page_count: int

class Question(Model):
    id: str
    title: str
    max_points: int
    method: Method
    question_type: QuestionType
    prompt: str
    model_answer: str
    deduction_cap: int | None
    sections: list[Section]
    items: list[RubricItem]
    legacy: Legacy

class Section(Model):
    id: str
    name: str
    max_points: int
    legacy: Legacy

class RubricItem(Model):
    id: str
    label: str
    points: int
    section_id: str | None
    legacy: Legacy

class Answer(Model):
    id: str
    revision: int
    assignment_id: str
    source_name: str
    source_sha256: str
    normalized_sha256: str
    page_count: int
    page_width_pt: float
    page_height_pt: float
    student: Student
    student_message: str
    writing_style: WritingStyle
    status: AnswerStatus
    layout_status: LayoutStatus
    fields: list[Field]
    issues: list[Issue]
    judgements: list[ItemJudgement]
    comments: list[QuestionComment]
    overall: OverallComment
    exported: ExportRecord | None
    updated_at: str
    legacy: Legacy
    nudges: list[Nudge] = []            # 人がつかんで動かした赤入れ
    correct: list[str] = []             # 人が「正しい」（○）とした減点の設問の番号

class Nudge(Model):
    kind: Literal["mark", "text", "rest"]     # 記号と点・その問の説明・別の空きへ続いた説明
    id: str                                   # mark は指摘の番号、ほかは設問の番号
    dx: float                                 # 道具が決めた場所からのずれ（pt）
    dy: float

class Student(Model):
    name: str
    course: str

class ExportRecord(Model):
    revision: int
    at: str

class Field(Model):
    id: str
    question_id: str | None
    role: FieldRole
    page: int
    box: Box
    origin: Literal["auto", "template", "manual"]
    confirmed: bool
    deleted: bool
    content: FieldContent | None
    script: Script | None
    rows: list[Row]
    rows_origin: Literal["rule", "ink", "manual"] | None
    auto: AutoField | None
    edit: FieldEdit | None
    legacy: Legacy

class Row(Model):
    top: LineEq
    bottom: LineEq
    text: str | None

class AutoField(Model):
    source: Literal["detect", "template"]
    box: Box
    snap_ref: Box | None
    confidence: float
    reasons: list[str]
    detector_version: str

class FieldEdit(Model):
    op: EditOp
    box: Box
    handles: list[Literal["left", "top", "right", "bottom"]]
    snapped: bool
    at: str

class Issue(Model):
    id: str
    question_id: str
    item_id: str | None
    extra_id: str | None
    section_id: str | None
    kind: IssueKind
    category: IssueCategory
    question_type: QuestionType
    deduction: int
    target: Target
    text: IssueText
    needs_position_check: bool
    legacy: Legacy

class Target(Model):
    field_id: str
    type: Literal["spans", "field"]
    mark: Literal["underline", "bracket"]
    spans: list[Span]
    text: str
    text_source: TextSource | None

class Span(Model):
    line: int
    x0: float
    x1: float
    underline_offset: float | None
    chars: CharRange | None
    manual: bool

class IssueText(Model):
    error_kind: str
    corrected: str
    on_answer: str
    on_answer_auto: bool
    rule: str
    why: str

class ItemJudgement(Model):
    item_id: str
    result: ItemResult
    points: int | None
    blank: bool
    legacy: Legacy

class QuestionComment(Model):
    question_id: str
    title: str
    body: str
    legacy: Legacy

class OverallComment(Model):
    reply: str
    strengths: str
    mistakes: str
    improvement: str
    next: str

# ---- data/settings.json・data/templates/*.json ----

class Settings(Model):
    schema_version: Literal[1]
    grader_surname: str
    return_form: ReturnForm
    ocr_enabled: bool

class SheetTemplate(Model):
    schema_version: Literal[1]
    id: str
    name: str
    version: int
    page_count: int
    made_from_sha256: str
    page_boxes: list[list[Box]]
    page_skew_deg: list[float]
    fields: list[TemplateField]
    updated_at: str

class TemplateField(Model):
    id: str
    question_id: str | None
    role: FieldRole
    page: int
    box: Box
    snap_box: Box | None
    rows: list[Row]

# ---- 計算結果（保存しない） ----

class Score(Model):
    answer_id: str
    answer_revision: int
    total: int
    max_points: int
    provisional: bool
    ungraded_item_ids: list[str]
    questions: list[QuestionScore]
    marks: dict[str, str]
    issue_points: dict[str, str]
    warnings: list[str]

class QuestionScore(Model):
    question_id: str
    method: Method
    max_points: int
    subtotal: int
    display: str
    items: list[ItemScore]

class ItemScore(Model):
    item_id: str
    result: ItemResult
    points: int
    display: str | None
    discretionary: bool

class Where(Model):
    answer_id: str | None
    page: int | None
    question_id: str | None
    issue_id: str | None
    field_id: str | None
    focus_key: FocusKey | None = None       # カーソルを入れる入力欄（枠にも指摘にも結ばれない物と、指摘の空いている欄）
    other_issue_id: str | None = None       # 下線が重なっている、もう1つの指摘

class Check(Model):
    code: str
    severity: Severity
    message: str
    fix: str
    where: Where
    detail: str | None = None       # エンジンの生の文。画面では折りたたむ。ログには出さない

class AnswerEnvelope(Model):
    answer: Answer
    score: Score | None
    checks: list[Check]
    can_undo: bool
    can_redo: bool
    undo_revision: int | None = None    # ⌘Z で戻る変更を保存する前の、答案の版。書きかけと、どちらが後かを比べる
    redo_revision: int | None = None    # ⇧⌘Z でやり直す変更を、元に戻した時の版

class ApiError(Model):
    code: str
    message: str
    fix: str
    where: Where | None
    current_revision: int | None
    detail: str | None = None       # 同上

# ---- 一覧・課題・サンプル ----

class ProjectSummary(Model):
    id: str
    name: str
    created_at: str
    updated_at: str
    answer_count: int
    exported_count: int
    completed: bool

class SampleInfo(Model):
    id: str
    label: str
    assignment_count: int
    answer_count: int
    page_count: int

class SampleImportRequest(Model):
    writing_style: WritingStyle

class AssignmentInput(Model):
    course: str
    round: int
    questions: list[QuestionInput]

class QuestionInput(Model):
    id: str
    title: str
    max_points: int
    method: Method
    question_type: QuestionType
    prompt: str
    model_answer: str
    deduction_cap: int | None
    sections: list[SectionInput]
    items: list[RubricItemInput]
    was: str | None = None      # 保存してある設問の番号。番号だけを変えた時に、付けた物を引き継ぐ。省くと、同じ番号の設問とみなす

class SectionInput(Model):
    id: str
    name: str
    max_points: int

class RubricItemInput(Model):
    id: str
    label: str
    points: int
    section_id: str | None
    was: str | None = None      # 保存してある項目の番号

class AssignmentPatch(Model):
    course: str | None = None
    round: int | None = None
    questions: list[QuestionInput] | None = None    # 送るときは全設問ぶん（送らなかった設問は消える）

class ProjectCreate(Model):
    name: str
    assignments: list[AssignmentInput]

class AnswerPatch(Model):
    student: Student | None = None
    student_message: str | None = None
    writing_style: WritingStyle | None = None

# ---- 枠 ----

class DetectRequest(Model):
    template: Literal["auto", "none"]
    discard_edits: bool

class FieldEditInput(Model):
    id: str | None
    action: FieldEditAction
    snap: bool
    question_id: str | None = None
    role: FieldRole | None = None
    page: int | None = None
    box: Box | None = None
    handles: list[Literal["left", "top", "right", "bottom"]] | None = None
    content: FieldContent | None = None
    script: Script | None = None
    rows: list[Row] | None = None

class LayoutPatch(Model):
    edits: list[FieldEditInput]

class LayoutConfirm(Model):
    field_ids: list[str] | None

class FieldDiscard(Model):
    field_id: str

class TranscriptInput(Model):
    field_id: str
    texts: list[str | None]

class TemplateCreate(Model):
    name: str
    project_id: str
    answer_id: str

class TemplateUpdate(Model):
    project_id: str
    answer_id: str
    field_ids: list[str]
    apply_to_unconfirmed: bool

class ApplyTemplateRequest(Model):
    template_id: str

# ---- スナップ ----

class SnapRequest(Model):
    page: int
    rect: Box
    start: Point | None
    end: Point | None
    unit: Literal["auto", "word", "char"]
    field_id: str | None

class AdjustSpan(Model):
    line: int
    x0: float
    x1: float

class SnapAdjustRequest(Model):
    field_id: str
    spans: list[AdjustSpan]
    snap_to_ink: bool

class LetterSpan(Model):
    line: int
    chars: CharRange

class SnapLettersRequest(Model):
    issue_id: str
    field_id: str
    spans: list[LetterSpan]

class TextCandidate(Model):
    text: str
    source: TextSource
    score: float

class SnapAlternative(Model):
    label: str
    target: Target

class SnapResponse(Model):
    question_id: str | None
    target: Target | None
    confidence: Confidence
    reasons: list[str]
    text_candidates: list[TextCandidate]
    alternatives: list[SnapAlternative]
    units: list[LineUnits]
    existing_issue_ids: list[str]

class SnapCreateRequest(Model):
    question_id: str
    page: int
    rect: Box
    start: Point | None
    end: Point | None
    unit: Literal["auto", "word", "char"]

class SnapCreateResponse(Model):
    envelope: AnswerEnvelope
    field_id: str
    snap: SnapResponse

class LineUnits(Model):
    field_id: str
    line: int
    script: Script
    source: Literal["transcript", "ocr", "ink"]
    units: list[XRange]
    atoms: list[XRange]

class RowExtent(Model):
    field_id: str
    line: int
    x: XRange

class PageUnits(Model):
    page: int
    ocr_pending: bool
    lines: list[LineUnits]
    extents: list[RowExtent] = []

# ---- 指摘・採点・文 ----

class IssueCreate(Model):
    id: str
    question_id: str
    item_id: str | None
    section_id: str | None
    kind: IssueKind
    category: IssueCategory | None
    question_type: QuestionType | None
    deduction: int
    target: Target
    text: IssueText

class IssuePatch(Model):
    item_id: str | None = None
    section_id: str | None = None
    kind: IssueKind | None = None
    category: IssueCategory | None = None
    question_type: QuestionType | None = None
    deduction: int | None = None
    target: Target | None = None
    text: IssueText | None = None

class JudgementInput(Model):
    item_id: str
    result: ItemResult | None
    points: int | None

class JudgementsPut(Model):
    judgements: list[JudgementInput]

class CorrectPut(Model):
    question_ids: list[str]
    on: bool
    carried: bool = False       # 前の版がブラウザに覚えていた ○ の引き継ぎ。元に戻す対象にせず、答案の版も変えない

class CommentInput(Model):
    question_id: str
    title: str
    body: str

class CommentsPut(Model):
    comments: list[CommentInput]

class OverallMeasure(Model):
    lines: int
    capacity: int
    chars: int
    overflow: bool

# ---- 本組版・書き出し・通知 ----

class Job(Model):
    id: str
    kind: Literal["detect", "apply_template", "ocr"]
    answer_id: str
    status: JobStatus
    progress: float
    error: ApiError | None

class MarkBox(Model):
    issue_id: str
    page: int
    box: Box

class NextPageRun(Model):
    field_id: str
    line: int
    start: int
    y0: float
    y1: float
    edges: list[float]

class NextPageAnswer(Model):
    question_id: str
    page: int
    title: Box
    answer: Box | None
    runs: list[NextPageRun] = []

class NextPageTotal(Model):
    page: int
    box: Box
    paper: str

class ReadLine(Model):
    field_id: str
    line: int
    text: str

class Build(Model):
    id: str
    answer_id: str
    answer_revision: int
    input_hash: str
    return_form: ReturnForm
    status: JobStatus
    degraded: bool
    page_count: int | None
    needs_transcription: list[str]
    checks: list[Check]
    marks: dict[str, str]
    mark_boxes: list[MarkBox]
    next_page: list[NextPageAnswer] = []
    next_total: NextPageTotal | None = None
    error: ApiError | None
    created_at: str
    finished_at: str | None

class BuildState(Model):
    current: Build | None
    last_success: Build | None
    up_to_date: bool

class ExportTarget(Model):
    answer_id: str
    revision: int

class ExportRequest(Model):
    answers: list[ExportTarget]
    format: Literal["pdf", "zip"]
    acknowledge_warnings: bool

class ExportJob(Model):
    id: str
    status: ExportStatus
    format: Literal["pdf", "zip"]
    progress: float
    file_name: str | None
    checks: list[Check]
    error: ApiError | None

class Health(Model):
    status: Literal["ok", "degraded"]
    engine_ok: bool
    ocr: Literal["ready", "loading", "disabled", "unavailable"]
    problems: list[str]
    unreadable: int = 0

class AnswerUpdatedEvent(Model):
    type: Literal["answer.updated"]
    answer_id: str
    revision: int

class JobUpdatedEvent(Model):
    type: Literal["job.updated"]
    job: Job

class BuildUpdatedEvent(Model):
    type: Literal["build.updated"]
    build: Build

class ExportUpdatedEvent(Model):
    type: Literal["export.updated"]
    export: ExportJob

StudioEvent = Annotated[AnswerUpdatedEvent | JobUpdatedEvent | BuildUpdatedEvent | ExportUpdatedEvent, PField(discriminator="type")]
