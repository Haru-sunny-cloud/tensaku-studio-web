export type Box = [number, number, number, number];
export type LineEq = [number, number];
export type XRange = [number, number];
export type CharRange = [number, number];
export type Point = [number, number];
export type Legacy = Record<string, unknown>;

export type Method = "加点" | "減点" | "一致";
export type QuestionType = "和訳" | "空所補充" | "整序" | "正誤" | "選択" | "英作文" | "内容説明" | "文構造";
export type IssueKind = "通常" | "うっかり" | "判読できない" | "減点なし";
export type IssueCategory = "途中から誤り" | "別解で誤り" | "方針から誤り" | "白紙" | "減点なし" | "別解で正解";
export type ItemResult = "得た" | "得ていない" | "減点" | "減点なし" | "当てはまらない" | "裁量";
export type FieldRole = "answer" | "score" | "total" | "grader" | "overall" | "message" | "number" | "name" | "note";
export type FieldContent = "文" | "記号" | "空欄";
export type Script = "en" | "ja" | "mixed";
export type EditOp = "create" | "move" | "resize" | "relabel" | "rows" | "delete";
export type FieldEditAction = EditOp | "revert";
export type AnswerStatus = "not_started" | "editing" | "exported";
export type LayoutStatus = "pending" | "detecting" | "review" | "confirmed" | "failed";
export type WritingStyle = "短め" | "従来";
export type ReturnForm = "まとめた形" | "今の形";
export type Severity = "stop" | "warn";
export type JobStatus = "queued" | "running" | "succeeded" | "failed" | "superseded";
export type ExportStatus = "queued" | "running" | "succeeded" | "blocked" | "failed";
export type Confidence = "high" | "medium" | "low";
export type TextSource = "transcript" | "ocr" | "manual";

// ---- project.json ----
export interface Project {
  schema_version: 1;
  id: string;
  name: string;
  revision: number;
  created_at: string;
  updated_at: string;
  assignments: Assignment[];
  answers: Answer[];
  /** 人が決めた「完了」。null の間は、全部書き出したら完了 */
  completed: boolean | null;
}
export interface Assignment {
  id: string;
  legacy_id: string;
  subject: "英語";
  course: string;
  round: number;
  max_points: number;
  template_id: string | null;
  questions: Question[];
  legacy: Legacy;
  /** 解答解説の PDF。まだ入れていない課題は null（古い案件は欄そのものがない） */
  answer_key_pdf?: AnswerKeyPdf | null;
}
export interface AnswerKeyPdf {
  filename: string;
  page_count: number;
}
export interface Question {
  id: string;
  title: string;
  max_points: number;
  method: Method;
  question_type: QuestionType;
  prompt: string;
  model_answer: string;
  deduction_cap: number | null;
  sections: Section[];
  items: RubricItem[];
  legacy: Legacy;
}
export interface Section {
  id: string;
  name: string;
  max_points: number;
  legacy: Legacy;
}
export interface RubricItem {
  id: string;
  label: string;
  points: number;
  section_id: string | null;
  legacy: Legacy;
}
export interface Answer {
  id: string;
  revision: number;
  assignment_id: string;
  source_name: string;
  source_sha256: string;
  normalized_sha256: string;
  page_count: number;
  page_width_pt: number;
  page_height_pt: number;
  student: Student;
  student_message: string;
  writing_style: WritingStyle;
  status: AnswerStatus;
  layout_status: LayoutStatus;
  fields: Field[];
  issues: Issue[];
  judgements: ItemJudgement[];
  comments: QuestionComment[];
  overall: OverallComment;
  exported: ExportRecord | null;
  updated_at: string;
  legacy: Legacy;
  /** 人がつかんで動かした赤入れ */
  nudges: Nudge[];
  /** 人が「正しい」（○）とした減点の設問の番号 */
  correct: string[];
}
export interface Nudge {
  /** 記号と点・その問の説明・別の空きへ続いた説明 */
  kind: 'mark' | 'text' | 'rest';
  /** mark は指摘の番号、ほかは設問の番号 */
  id: string;
  /** 道具が決めた場所からのずれ（pt） */
  dx: number;
  dy: number;
}
export interface Student {
  name: string;
  course: string;
}
export interface ExportRecord {
  revision: number;
  at: string;
}
export interface Field {
  id: string;
  question_id: string | null;
  role: FieldRole;
  page: number;
  box: Box;
  origin: "auto" | "template" | "manual";
  confirmed: boolean;
  deleted: boolean;
  content: FieldContent | null;
  script: Script | null;
  rows: Row[];
  rows_origin: "rule" | "ink" | "manual" | null;
  auto: AutoField | null;
  edit: FieldEdit | null;
  legacy: Legacy;
}
export interface Row {
  top: LineEq;
  bottom: LineEq;
  text: string | null;
}
export interface AutoField {
  source: "detect" | "template";
  box: Box;
  snap_ref: Box | null;
  confidence: number;
  reasons: string[];
  detector_version: string;
}
export interface FieldEdit {
  op: EditOp;
  box: Box;
  handles: ("left" | "top" | "right" | "bottom")[];
  snapped: boolean;
  at: string;
}
export interface Issue {
  id: string;
  question_id: string;
  item_id: string | null;
  extra_id: string | null;
  section_id: string | null;
  kind: IssueKind;
  category: IssueCategory;
  question_type: QuestionType;
  deduction: number;
  target: Target;
  text: IssueText;
  needs_position_check: boolean;
  legacy: Legacy;
}
export interface Target {
  field_id: string;
  type: "spans" | "field";
  mark: "underline" | "bracket";
  spans: Span[];
  text: string;
  text_source: TextSource | null;
}
export interface Span {
  line: number;
  x0: number;
  x1: number;
  underline_offset: number | null;
  chars: CharRange | null;
  manual: boolean;
}
export interface IssueText {
  error_kind: string;
  corrected: string;
  on_answer: string;
  on_answer_auto: boolean;
  rule: string;
  why: string;
}
export interface ItemJudgement {
  item_id: string;
  result: ItemResult;
  points: number | null;
  blank: boolean;
  legacy: Legacy;
}
export interface QuestionComment {
  question_id: string;
  title: string;
  body: string;
  legacy: Legacy;
}
export interface OverallComment {
  reply: string;
  strengths: string;
  mistakes: string;
  improvement: string;
  next: string;
}

// ---- data/settings.json・data/templates/*.json ----
export interface Settings {
  schema_version: 1;
  grader_surname: string;
  return_form: ReturnForm;
  ocr_enabled: boolean;
}
export interface SheetTemplate {
  schema_version: 1;
  id: string;
  name: string;
  version: number;
  page_count: number;
  made_from_sha256: string;
  page_boxes: Box[][];
  page_skew_deg: number[];
  fields: TemplateField[];
  updated_at: string;
}
export interface TemplateField {
  id: string;
  question_id: string | null;
  role: FieldRole;
  page: number;
  box: Box;
  snap_box: Box | null;
  rows: Row[];
}

// ---- 計算結果（保存しない） ----
export interface Score {
  answer_id: string;
  answer_revision: number;
  total: number;
  max_points: number;
  provisional: boolean;
  ungraded_item_ids: string[];
  questions: QuestionScore[];
  marks: Record<string, string>;
  issue_points: Record<string, string>;
  warnings: string[];
}
export interface QuestionScore {
  question_id: string;
  method: Method;
  max_points: number;
  subtotal: number;
  display: string;
  items: ItemScore[];
}
export interface ItemScore {
  item_id: string;
  result: ItemResult;
  points: number;
  display: string | null;
  discretionary: boolean;
}
export type FocusKey = "overall.reply" | "overall.good" | "overall.weak" | "overall.improve" | "overall.next"
  | "student_name" | "grader_name" | "student_comment"
  | "issue.corrected" | "issue.on_answer" | "issue.why";
export interface Where {
  answer_id: string | null;
  page: number | null;
  question_id: string | null;
  issue_id: string | null;
  field_id: string | null;
  /** カーソルを入れる入力欄（枠にも指摘にも結ばれない物だけ） */
  focus_key?: FocusKey | null;
  /** 下線が重なっている、もう1つの指摘 */
  other_issue_id?: string | null;
}
export interface Check {
  code: string;
  severity: Severity;
  message: string;
  fix: string;
  where: Where;
  /** エンジンの生の文。画面では折りたたんで見せる */
  detail?: string | null;
}
export interface AnswerEnvelope {
  answer: Answer;
  score: Score | null;
  checks: Check[];
  can_undo: boolean;
  can_redo: boolean;
  /** ⌘Z で戻る変更を保存する前の、答案の版。書きかけと、どちらが後かを比べる */
  undo_revision: number | null;
  /** ⇧⌘Z でやり直す変更を、元に戻した時の版 */
  redo_revision: number | null;
}
export interface ApiError {
  code: string;
  message: string;
  fix: string;
  where: Where | null;
  current_revision: number | null;
  /** エンジンの生の文。画面では折りたたんで見せる */
  detail?: string | null;
}

// ---- 一覧・課題・サンプル ----
export interface ProjectSummary {
  id: string;
  name: string;
  created_at: string;
  updated_at: string;
  answer_count: number;
  exported_count: number;
  completed: boolean;
}
export interface SampleInfo {
  id: string;
  label: string;
  assignment_count: number;
  answer_count: number;
  page_count: number;
}
export interface SampleImportRequest {
  writing_style: WritingStyle;
}
export interface AssignmentInput {
  course: string;
  round: number;
  questions: QuestionInput[];
}
export interface QuestionInput {
  id: string;
  title: string;
  max_points: number;
  method: Method;
  question_type: QuestionType;
  prompt: string;
  model_answer: string;
  deduction_cap: number | null;
  sections: SectionInput[];
  items: RubricItemInput[];
  /** 保存してある設問の番号。番号を変えた時に、付けた物を引き継ぐ。省くと、同じ番号の設問とみなす */
  was?: string | null;
}
export interface SectionInput {
  id: string;
  name: string;
  max_points: number;
}
export interface RubricItemInput {
  id: string;
  label: string;
  points: number;
  section_id: string | null;
  /** 保存してある項目の番号 */
  was?: string | null;
}
export interface ProjectCreate {
  name: string;
  assignments: AssignmentInput[];
}
export interface AnswerPatch {
  student?: Student;
  student_message?: string;
  writing_style?: WritingStyle;
}

// ---- 枠 ----
export interface DetectRequest {
  template: "auto" | "none";
  discard_edits: boolean;
}
export interface FieldEditInput {
  id: string | null;
  action: FieldEditAction;
  snap: boolean;
  question_id?: string | null;
  role?: FieldRole;
  page?: number;
  box?: Box;
  handles?: ("left" | "top" | "right" | "bottom")[];
  content?: FieldContent;
  script?: Script;
  rows?: Row[];
}
export interface LayoutPatch {
  edits: FieldEditInput[];
}
export interface LayoutConfirm {
  field_ids: string[] | null;
}
export interface TranscriptInput {
  field_id: string;
  texts: (string | null)[];
}
export interface TemplateCreate {
  name: string;
  project_id: string;
  answer_id: string;
}
export interface TemplateUpdate {
  project_id: string;
  answer_id: string;
  field_ids: string[];
  apply_to_unconfirmed: boolean;
}
export interface ApplyTemplateRequest {
  template_id: string;
}

// ---- スナップ ----
export interface SnapRequest {
  page: number;
  rect: Box;
  start: Point | null;
  end: Point | null;
  unit: "auto" | "word" | "char";
  field_id: string | null;
}
export interface AdjustSpan {
  line: number;
  x0: number;
  x1: number;
}
export interface SnapAdjustRequest {
  field_id: string;
  spans: AdjustSpan[];
  snap_to_ink: boolean;
}
export interface LetterSpan {
  line: number;
  chars: CharRange;
}
/** 打った文の字の番号で、指摘の下線を決め直す */
export interface SnapLettersRequest {
  issue_id: string;
  field_id: string;
  spans: LetterSpan[];
}
export interface TextCandidate {
  text: string;
  source: TextSource;
  score: number;
}
export interface SnapAlternative {
  label: string;
  target: Target;
}
export interface SnapResponse {
  question_id: string | null;
  target: Target | null;
  confidence: Confidence;
  reasons: string[];
  text_candidates: TextCandidate[];
  alternatives: SnapAlternative[];
  units: LineUnits[];
  existing_issue_ids: string[];
}
export interface LineUnits {
  field_id: string;
  line: number;
  script: Script;
  source: "transcript" | "ocr" | "ink";
  units: XRange[];
  atoms: XRange[];
}
/** 手書きの1行を切り抜く左右。解答欄の枠の外まで書いた字も入る */
export interface RowExtent {
  field_id: string;
  line: number;
  x: XRange;
}
export interface PageUnits {
  page: number;
  ocr_pending: boolean;
  lines: LineUnits[];
  extents: RowExtent[];
}

// ---- 指摘・採点・文 ----
export interface IssueCreate {
  id: string;
  question_id: string;
  item_id: string | null;
  section_id: string | null;
  kind: IssueKind;
  category: IssueCategory | null;
  question_type: QuestionType | null;
  deduction: number;
  target: Target;
  text: IssueText;
}
export interface IssuePatch {
  item_id?: string | null;
  section_id?: string | null;
  kind?: IssueKind;
  category?: IssueCategory;
  question_type?: QuestionType;
  deduction?: number;
  target?: Target;
  text?: IssueText;
}
export interface JudgementInput {
  item_id: string;
  result: ItemResult | null;
  points: number | null;
}
export interface JudgementsPut {
  judgements: JudgementInput[];
}
export interface CorrectPut {
  question_ids: string[];
  on: boolean;
  /** 前の版がブラウザに覚えていた ○ の引き継ぎ。元に戻す対象にせず、答案の版も変えない */
  carried?: boolean;
}
export interface CommentInput {
  question_id: string;
  title: string;
  body: string;
}
export interface CommentsPut {
  comments: CommentInput[];
}
export interface OverallMeasure {
  lines: number;
  capacity: number;
  chars: number;
  overflow: boolean;
}

// ---- 本組版・書き出し・通知 ----
export interface Job {
  id: string;
  kind: "detect" | "apply_template" | "ocr";
  answer_id: string;
  status: JobStatus;
  progress: number;
  error: ApiError | null;
}
export interface MarkBox {
  issue_id: string;
  page: number;
  box: Box;
}
/** 続きのページで、設問の頭（題と「あなたの答案」）が刷られた所 */
export interface NextPageAnswer {
  question_id: string;
  page: number;
  title: Box;
  answer: Box | null;
  runs: NextPageRun[];
}
/** 文字で刷った「あなたの答案」の、続いた字。start は打った行の何字目からか、edges は字の境目（字の数 + 1） */
export interface NextPageRun {
  field_id: string;
  line: number;
  start: number;
  y0: number;
  y1: number;
  edges: number[];
}
/** 別紙の最後の「合計得点」の点の数字の場所と、地の色。まだ採点していない設問がある間、画面で隠す */
export interface NextPageTotal {
  page: number;
  box: Box;
  paper: string;
}
export interface ReadLine {
  field_id: string;
  line: number;
  text: string;
}
export interface Build {
  id: string;
  answer_id: string;
  answer_revision: number;
  input_hash: string;
  return_form: ReturnForm;
  status: JobStatus;
  degraded: boolean;
  page_count: number | null;
  needs_transcription: string[];
  checks: Check[];
  marks: Record<string, string>;
  mark_boxes: MarkBox[];
  next_page: NextPageAnswer[];
  next_total: NextPageTotal | null;
  error: ApiError | null;
  created_at: string;
  finished_at: string | null;
}
export interface BuildState {
  current: Build | null;
  last_success: Build | null;
  up_to_date: boolean;
}
export interface ExportTarget {
  answer_id: string;
  revision: number;
}
export interface ExportRequest {
  answers: ExportTarget[];
  format: "pdf" | "zip";
  acknowledge_warnings: boolean;
}
export interface ExportJob {
  id: string;
  status: ExportStatus;
  format: "pdf" | "zip";
  progress: number;
  file_name: string | null;
  checks: Check[];
  error: ApiError | null;
}
export interface Health {
  status: "ok" | "degraded";
  engine_ok: boolean;
  ocr: "ready" | "loading" | "disabled" | "unavailable";
  problems: string[];
  unreadable?: number;
}
export interface AnswerUpdatedEvent {
  type: "answer.updated";
  answer_id: string;
  revision: number;
}
export interface JobUpdatedEvent {
  type: "job.updated";
  job: Job;
}
export interface BuildUpdatedEvent {
  type: "build.updated";
  build: Build;
}
export interface ExportUpdatedEvent {
  type: "export.updated";
  export: ExportJob;
}
export type StudioEvent = AnswerUpdatedEvent | JobUpdatedEvent | BuildUpdatedEvent | ExportUpdatedEvent;

/** 答案の用紙から読んだ、課題の下書き */
export interface SheetReading {
  title: string;
  questions: { id: string; points: number | null }[];
}
