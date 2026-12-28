/**
 * 画面の状態。答案の内容はメモリにだけ置き、localStorage には配置と表示設定だけを残す。
 * 1答案の変更要求は enqueue で1本ずつ順に送る（契約書 §4.5）。
 */
import { create } from 'zustand';
import { api, ApiRequestError, createBuildRequester, toApiRequestError } from '../api/client';
import { whyUnreadable } from '../lib/readablePdf';
import { probeServer, whenServerUp } from '../api/events';
import type {
  Answer, AnswerEnvelope, AnswerPatch, BuildState, CommentInput, ExportJob, ExportRequest, Field,
  FieldEditInput, FieldRole, Health, Issue, IssueCategory, IssueKind, IssuePatch, IssueText,
  ItemResult, LetterSpan, Nudge, OverallComment, PageUnits, Point, Project, ProjectCreate, ProjectSummary, Question,
  SampleInfo, Settings, SheetTemplate, SnapResponse, Target, Box, AssignmentInput,
} from '../types/contract';
import { composeOnAnswer } from '../lib/onAnswer';
import { assignmentOf, answerLabel, deductionLimit, markOf, uuid } from '../lib/labels';
import type { Ink } from '../lib/ink';
import { isOutdated, loadUnsaved, saveUnsaved } from './unsaved';
import { joinFinding } from '../lib/findingText';
import { boxAround, nearestQuestion } from '../lib/outsideField';
import { between } from '../lib/panels';
import { findingLoss, judgedLoss, type JudgementDraft } from '../lib/paperScore';
import { initialSection, needsSection, rememberSection, renumberSections } from '../lib/sectionMemory';
import { newNumbers, renumberDraft, renumberInk, type NewNumbers } from '../lib/newNumbers';
import { loadPlace, watchPlace, type Place } from './lastPlace';
import { answerToResume, questionToResume, rememberSeen, renumberSeen, seenPage } from './resume';
import { dropOldCorrect, loadOldCorrect } from './correct';
import { holdOn, holdWhile, letGo } from '../lib/inOrder';
import { JUMP_TO_QUESTION, changedPlace } from '../lib/changedPlace';

export type CanvasMode = 'annotate' | 'adjust';
export type Theme = 'system' | 'light' | 'dark';
/** 下のパネルに出す物: 指摘の一覧｜直す所｜点の内訳（「…」の中） */
export type BottomTab = 'issues' | 'scores' | 'stops';
export type ModalName = 'settings' | 'upload' | 'assignment' | 'export-pdf' | 'export-zip' | 'help' | null;
export type SaveState = 'idle' | 'saving' | 'saved' | 'error';
/** 'restoring' は戻った直後の送り直し中、'restored' は送り直し終えた知らせを出している間 */
export type Connection = 'online' | 'offline' | 'restoring' | 'restored';

/** パネルの大きさ（px）と、並べ方が変わる窓の幅 */
export const SIZE = {
  left: { reset: 256, min: 208, max: 420 },
  bottom: { reset: 216, min: 140, max: 480 },
} as const;
/** これより狭い窓では、左の一覧を閉じて始める */
export const LEFT_FROM = 1100;

/** 覚えておく並べ方。書き換えは setLayout だけ */
export interface LayoutPrefs {
  /** 利用者が決めた開け閉め。いま出ているかは sidebarOpen */
  leftOpen: boolean;
  leftWidth: number;
  /** 解答解説を答案の右に並べるか（PDF のある課題） */
  referenceOpen: boolean;
  /** 2枚の紙の幅のうち、解答解説の割合 */
  referenceShare: number;
  bottomOpen: boolean;
  bottomHeight: number;
  bottomTab: BottomTab;
  theme: Theme;
}

export const DEFAULT_LAYOUT: LayoutPrefs = {
  leftOpen: true,
  leftWidth: SIZE.left.reset,
  referenceOpen: true,
  referenceShare: 0.5,
  bottomOpen: false,
  bottomHeight: SIZE.bottom.reset,
  bottomTab: 'issues',
  theme: 'system',
};

const LAYOUT_KEY = 'tensaku_studio_v5';
/** 1つ前の版。解答解説は閉じているのが初めだったので、その開け閉めだけは引き継がない */
const V4_LAYOUT_KEY = 'tensaku_studio_v4';
/** 前の版の控え。パネルの大きさの決まりが変わったので、左の一覧とテーマだけを引き継ぐ */
const OLD_LAYOUT_KEYS = ['tensaku_studio_v3', 'tensaku_studio_v2'];

/** 控えが壊れていても画面が崩れないよう、使える値だけを拾う */
function readLayout(saved: Partial<Record<keyof LayoutPrefs, unknown>>): LayoutPrefs {
  const d = DEFAULT_LAYOUT;
  const flag = (v: unknown, or: boolean) => (typeof v === 'boolean' ? v : or);
  const size = <T,>(v: unknown, { min, max }: { min: number; max: number }, or: T) =>
    (typeof v === 'number' && Number.isFinite(v) ? between(Math.round(v), min, max) : or);
  const one = <T extends string>(v: unknown, all: readonly T[], or: T) => (all.includes(v as T) ? (v as T) : or);
  return {
    leftOpen: flag(saved.leftOpen, d.leftOpen),
    leftWidth: size(saved.leftWidth, SIZE.left, d.leftWidth),
    referenceOpen: flag(saved.referenceOpen, d.referenceOpen),
    referenceShare: typeof saved.referenceShare === 'number' && Number.isFinite(saved.referenceShare)
      ? between(saved.referenceShare, 0.1, 0.9) : d.referenceShare,
    bottomOpen: flag(saved.bottomOpen, d.bottomOpen),
    bottomHeight: size(saved.bottomHeight, SIZE.bottom, d.bottomHeight),
    bottomTab: one(saved.bottomTab, ['issues', 'scores', 'stops'], d.bottomTab),
    theme: one(saved.theme, ['system', 'light', 'dark'], d.theme),
  };
}

const load = (key: string) => {
  try {
    return JSON.parse(localStorage.getItem(key) ?? 'null') as Record<string, unknown> | null;
  } catch {
    return null;
  }
};
const save = (key: string, value: unknown) => {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* 保存できなくても画面は動く */
  }
};

function loadLayout(): LayoutPrefs {
  const now = load(LAYOUT_KEY);
  if (now) return readLayout(now);
  const v4 = load(V4_LAYOUT_KEY);
  if (v4) return readLayout({ ...v4, referenceOpen: undefined });
  const old = OLD_LAYOUT_KEYS.map(load).find(Boolean) ?? {};
  return readLayout({ leftOpen: old.leftOpen, leftWidth: old.leftWidth, theme: old.theme });
}

/** 覚えている並べ方から決まる、いまの大きさと開け閉め（どの画面からも s.referenceOpen のように読める） */
const shownSizes = (layout: LayoutPrefs) => ({
  referenceOpen: layout.referenceOpen,
  bottomOpen: layout.bottomOpen,
  leftWidth: layout.leftWidth,
  bottomHeight: layout.bottomHeight,
});

const leftFits = () => window.innerWidth >= LEFT_FROM;

/** 紙の拡大と合わせ方。答案・解答解説・返却PDF・講評の4つで、別々に覚える */
export type PdfViewKey = 'answer' | 'reference';
export interface PdfView {
  mode: 'fitWidth' | 'fitPage' | 'custom';
  /** mode が custom のときの倍率（1 = 100%、0.3〜4） */
  scale: number;
}
const PDF_VIEWS_KEY = 'tensaku_studio_pdf_views';
const PDF_VIEW_KEYS: PdfViewKey[] = ['answer', 'reference'];

function loadPdfViews(): Record<PdfViewKey, PdfView> {
  const saved = load(PDF_VIEWS_KEY) ?? {};
  return Object.fromEntries(PDF_VIEW_KEYS.map((key) => {
    const v = (saved[key] ?? {}) as Partial<PdfView>;
    const scale = typeof v.scale === 'number' && Number.isFinite(v.scale) ? between(v.scale, 0.3, 4) : 1;
    return [key, { mode: v.mode === 'fitPage' || v.mode === 'custom' ? v.mode : 'fitWidth', scale }];
  })) as Record<PdfViewKey, PdfView>;
}

export interface Toast {
  id: string;
  tone: 'info' | 'success' | 'stop' | 'warn';
  message: string;
  detail?: string;
  action?: { label: string; run: () => void };
  /** 「元に戻す」が、いちばん新しい変更を戻すだけの知らせ。次に何か変えたら、違う物を戻してしまうので消す */
  latestOnly?: boolean;
}

/** なぞった直後の、まだ保存していない指摘 */
export interface PendingIssue {
  id: string;
  page: number;
  question_id: string;
  item_id: string | null;
  section_id: string | null;
  kind: IssueKind;
  deduction: number | null;
  target: Target;
  text: IssueText;
  snap: SnapResponse;
  altIndex: number;
  existingIds: string[];
  saving: boolean;
  /** 点を選んで保存を頼んだ（届くまで「未保存」、届いていなければ戻った時に送り直す） */
  chosen?: boolean;
  /** 書きかけから開き直した。別の所をなぞっても、文を持ち出さない */
  resumed?: boolean;
  /** 白紙の欄か、先に × を付けてある所なので、点が自動で入った。説明を書いて離れたら、この点を選んだ点として保存する */
  auto?: boolean;
  /** 枠の外をなぞって、この指摘のために足した枠。何も書かずにやめたら、枠も消す */
  madeFieldId?: string;
  /** 最後に書いた時の、答案の版。元に戻す順番を、保存した変更と比べるのに使う */
  at?: number;
}

/** 保存済みの指摘を開いた直後は、数字キーなどの1打で点を書き換えない */
export interface KeyGuard {
  id: string;
  /** 止めたキーが押された回数（注意書きを光らせる） */
  bumped: number;
  /** なぞって開いたときの「もう1つ追加」 */
  another: (() => void) | null;
  /** J・K で開いた。1つずつ直していく操作なので、数字キーは止めない */
  stepped?: boolean;
}

export const emptyText = (): IssueText => ({
  error_kind: '', corrected: '', on_answer: '', on_answer_auto: true, rule: '', why: '',
});

export const emptyOverall = (): OverallComment => ({
  reply: '', strengths: '', mistakes: '', improvement: '', next: '',
});

/** 枠の外をなぞった直後の、確かめ待ち */
export interface OutsideTrace {
  page: number;
  rect: Box;
  start: Point;
  end: Point;
  unit: 'auto' | 'char';
  question_id: string;
}

interface State {
  booted: boolean;
  offline: ApiRequestError | null;
  health: Health | null;
  settings: Settings | null;
  projects: ProjectSummary[];
  samples: SampleInfo[];
  templates: SheetTemplate[];
  project: Project | null;
  answerId: string | null;
  envelopes: Record<string, AnswerEnvelope>;
  busy: string | null;

  page: number;
  /** 画面ごとの、紙の倍率と合わせ方。使うのは lib/pdfViewport.ts */
  pdfViews: Record<PdfViewKey, PdfView>;
  /** 右のカードに「講評・氏名」を出しているか */
  notesOpen: boolean;
  /** 右のカードで開いている設問（短評・項目の点） */
  cardQuestionId: string | null;
  /** 保存の返事を待つ間の、減点の設問の「正しい」（案件/答案/設問 → 付けた・外した） */
  correctDrafts: Record<string, boolean>;
  /** 設問を開いた回数。指摘を閉じて設問が替わっただけの時は増えない */
  questionAsks: number;
  /** 赤入れを隠して、生徒の字だけを見ているか */
  inkHidden: boolean;
  mode: CanvasMode;
  focus: boolean;
  layout: LayoutPrefs;

  selectedIssueId: string | null;
  pending: PendingIssue | null;
  activeQuestionId: string | null;
  /** 開いている設問が替わるか、同じ設問を押し直すたびに進む。解答解説を、その問へ動かす合図 */
  questionTurn: number;
  selectedFieldId: string | null;
  creatingField: { role: FieldRole; question_id: string | null } | null;
  focusRequest: { target: 'score' | 'corrected'; nonce: number };
  /** 「選び直す」中の指摘。次になぞった範囲で対象を差し替える */
  retargetId: string | null;
  keyGuard: KeyGuard | null;
  /** 保存の返事を待つ間の指摘の種類（紙と編集欄に先に反映する） */
  kindDrafts: Record<string, IssueKind>;
  /** 保存の返事を待つ間の、項目の判定（得点欄の所に先に反映する） */
  judgementDrafts: Record<string, JudgementDraft>;

  units: Record<string, PageUnits>;
  /** 答案ごとの、まだ保存できていない新しい指摘（書きかけ・未保存）。閉じても紙に残す */
  unsavedDrafts: Record<string, PendingIssue[]>;
  issueDrafts: Record<string, IssueText>;
  commentDrafts: Record<string, CommentInput>;
  overallDrafts: Record<string, OverallComment>;
  answerDrafts: Record<string, AnswerPatch>;
  transcriptDrafts: Record<string, (string | null)[]>;

  saveState: SaveState;
  /** 保存先が書き込みを断っている（full は空きがない）。stopped は、リンク版の作業役が止まった。ふだんは null */
  storage: 'full' | 'failed' | 'stopped' | null;
  inflight: number;
  connection: Connection;
  /** つなぎ直した回数。通知（SSE）の張り直しに使う */
  reconnects: number;
  /** 枠探しの本当の進み（0〜1・答案ごと）。リンク版だけが、ページごと・行ごとに送ってくる */
  layoutShare: Record<string, number>;
  toasts: Toast[];
  modal: ModalName;
  builds: Record<string, BuildState>;
  buildError: Record<string, string>;
  /** 答案の紙に重ねる、返却PDFと同じ赤入れ。id は組版の番号 */
  inks: Record<string, { id: string; ink: Ink }>;
  /** 最後に組版を頼んだ時の、答案の版 */
  builtRevisions: Record<string, number>;
  /** 新しい絵を待っている、続きのページの数 */
  pagesLoading: number;
  exportJob: ExportJob | null;

  /** 左の一覧がいま出ているか（狭い窓では、覚えている開け閉めと違うことがある） */
  sidebarOpen: boolean;
  /** 解答解説を並べている。この間は一覧をしまって始め、開け閉めはその場だけの物にする */
  sidebarPaired: boolean;
  leftWidth: number;
  /** 解答解説を並べるか（PDF のある課題）。いま出ているかは isReferenceOpen */
  referenceOpen: boolean;
  /** PDF のない課題で、入れる所を開いているか。覚えない */
  attachOpen: boolean;
  bottomOpen: boolean;
  bottomHeight: number;
  /** なぞった範囲を吸着中。この間は数字キーを効かせない */
  isSnapping: boolean;
  /** 枠の外をなぞった所。「問◯の答案として指摘しますか？」を出す */
  outside: OutsideTrace | null;
  /** 解答解説を入れ直した時刻（課題ごと）。ページ画像を取り直すのに使う */
  answerKeyStamps: Record<string, number>;
  /** サイドバーで答案一覧を開いている案件 */
  expandedProjectIds: Record<string, boolean>;
  /** 展開した案件の中身（開いている案件も同じ内容が入る） */
  projectDetails: Record<string, Project>;
}

interface Actions {
  init(): Promise<void>;
  refreshProjects(): Promise<void>;
  /** 案件を読むだけ。答案は開かない（ホーム画面のまま） */
  openProject(pid: string): Promise<void>;
  refreshProject(): Promise<void>;
  /** pid を渡すと、別の案件の答案をホームを挟まずに開ける */
  openAnswer(aid: string, pid?: string): Promise<void>;
  /** 続きから開く。最後に見ていた答案の、同じページ */
  resumeProject(pid: string): Promise<void>;
  goHome(): void;
  toggleSidebar(open?: boolean): void;
  /** 解答解説を並べ始めた時に左の一覧をしまい、やめた時に戻す。覚えている開け閉めは変えない */
  pairSidebar(on: boolean): void;
  /** 解答解説を開け閉めする */
  toggleReference(open?: boolean): void;
  /** 下のパネルを開け閉めする。tab を渡すと、その中身で開く */
  toggleBottom(open?: boolean, tab?: BottomTab): void;
  /** 窓の幅が変わったとき */
  fitWindow(): void;
  toggleProjectExpand(id: string): void;
  refreshAnswer(aid?: string): Promise<void>;
  importSample(sampleId: string): Promise<void>;
  createProject(body: ProjectCreate, files: File[], answerKey?: File | null): Promise<boolean>;
  addAssignment(body: AssignmentInput, files: File[], answerKey?: File | null): Promise<boolean>;
  addAnswers(assignmentId: string, files: File[], answerKey?: File | null): Promise<boolean>;
  /** 解答解説の PDF を課題に登録する（差し替えも同じ） */
  uploadAnswerKey(assignmentId: string, file: File): Promise<boolean>;
  /** 枠の外をなぞった所に枠を作り、そのまま指摘の欄を開く */
  pointOutside(): Promise<void>;
  setOutsideQuestion(questionId: string): void;
  dismissOutside(): void;
  /** 作った後の課題を直す。点と確認が変わるので、手元の答案も取り直す */
  /** 直せなければ、その理由を返す（直した窓の中に出す） */
  updateAssignment(assignmentId: string, body: AssignmentInput): Promise<string | null>;
  deleteProject(): Promise<void>;
  deleteAnswer(aid: string): Promise<void>;

  setPage(page: number): void;
  setPdfView(key: PdfViewKey, view: PdfView): void;
  openNotes(open: boolean): void;
  openQuestion(id: string | null): void;
  /** 減点の設問を「正しい」とする・取り消す */
  markCorrect(questionId: string, on: boolean): void;
  toggleInk(hidden?: boolean): void;
  setMode(mode: CanvasMode): void;
  toggleFocus(on?: boolean): void;
  setLayout(patch: Partial<LayoutPrefs>): void;
  resetLayout(): void;
  setModal(modal: ModalName): void;
  toast(t: Omit<Toast, 'id'>): void;
  dismissToast(id: string): void;
  fail(e: unknown): void;
  /** 見張りが、サーバーが切れた・戻ったを知らせる */
  setServerUp(up: boolean): void;

  loadUnits(page: number, force?: boolean): Promise<void>;
  /** なぞった・押した範囲を語に合わせる。1語だけなら、そこにある指摘を開く。2語以上は、重なっていても新しい指摘。another なら、1語でも新しい指摘 */
  snapSelection(args: { page: number; rect: Box; start: Point; end: Point; unit: 'auto' | 'char'; another?: boolean }): Promise<void>;
  startWholeField(fieldId: string): void;
  cycleAlternative(): void;
  chooseAlternative(index: number): void;
  setRetarget(id: string | null): void;
  setPendingTargetText(text: string): void;
  addAnotherOnPending(): void;
  adjustTarget(issueId: string, target: Target, snapToInk: boolean): Promise<void>;
  /** 別紙に文で刷る答案の、下線の範囲を字で決める。紙の答案の下線は動かない */
  /** 打った文の中の範囲へ、指摘の下線を動かす。保存できなければ false */
  underlineText(issueId: string, fieldId: string, spans: LetterSpan[]): Promise<boolean>;
  selectIssue(id: string | null, jump?: boolean): void;
  bumpKeyGuard(): void;
  unlockKeys(): void;
  stepIssue(delta: number): void;
  stepQuestion(delta: number): void;
  stepAnswer(delta: number): void;
  setActiveQuestion(id: string, jump?: boolean): void;

  chooseDeduction(deduction: number): void;
  chooseNoDeduction(): void;
  setKind(kind: IssueKind): void;
  setItem(itemId: string | null): void;
  setSection(sectionId: string | null): void;
  patchSelected(patch: IssuePatch): Promise<boolean>;
  setText(patch: Partial<IssueText>): void;
  /**
   * 指摘から離れる。次をなぞる・余白・×・Esc・⌘Enter・答案や画面の切り替えは、すべてこれを通る。
   * 空なら消し、何か書いてあれば、点がなくても書きかけとして紙に残す。
   */
  leaveFinding(): void;
  /** 紙の上の書きかけを開き直す */
  openDraft(id: string): void;
  deleteIssue(id?: string): void;
  undo(): void;
  redo(): void;
  setJudgement(itemId: string, result: ItemResult | null, points: number | null): void;

  setComment(questionId: string, patch: Partial<CommentInput>): void;
  /** 選んだ設問の短評に、同じ文を1回の保存で入れる。知らせの「元に戻す」で、入れた設問だけを元に戻す */
  fillComments(questionIds: string[], body: string): void;
  setOverall(patch: Partial<OverallComment>): void;
  setAnswerInfo(patch: AnswerPatch): void;
  /** 紙の赤入れをつかんで動かした。dx・dy は、道具が決めた場所からのずれ（pt） */
  moveInk(nudge: Nudge): void;
  setTranscript(field: Field, index: number, value: string): void;
  flushDrafts(): Promise<boolean>;

  selectField(id: string | null): void;
  setCreatingField(value: State['creatingField']): void;
  /** 枠の外をなぞって足した枠を、指摘を書かずにやめたので消す */
  discardField(pid: string, aid: string, fieldId: string): void;
  editLayout(edits: FieldEditInput[]): Promise<boolean>;
  confirmLayout(fieldIds: string[] | null): Promise<void>;
  detectLayout(discardEdits: boolean): Promise<void>;
  loadTemplates(): Promise<void>;
  applyTemplate(templateId: string): Promise<void>;
  saveTemplate(name: string): Promise<void>;

  requestBuild(): Promise<void>;
  refreshBuild(): Promise<void>;
  loadInk(): Promise<void>;
  startExport(body: ExportRequest): Promise<void>;
  refreshExport(): Promise<void>;
  saveSettings(settings: Settings): Promise<boolean>;

  /* ---- 画面担当との共通の呼び名（中身は右の既存アクションと同じ） ---- */
  uploadProject(body: ProjectCreate, files: File[]): Promise<boolean>; // createProject
  createIssue(): void;                                                 // 点が決まった pending を保存
  saveText(patch: Partial<IssueText>): void;                           // setText
  saveComment(questionId: string, patch: Partial<CommentInput>): void; // setComment
  saveGeneralComment(patch: Partial<OverallComment>): void;            // setOverall
  exportPdf(body: ExportRequest): Promise<void>;                       // startExport
  updateSettings(settings: Settings): Promise<boolean>;                // saveSettings
}

export type Studio = State & Actions;

export const keyOf = (pid: string, aid: string) => `${pid}/${aid}`;

/** 閉じても残すだけの中身（文か点）があるか */
export const hasContent = (p: PendingIssue) =>
  p.saving || (!!p.chosen && p.deduction !== null) || p.kind !== '通常' || p.target.text_source === 'manual' || !!joinFinding(p.kind, p.text).trim();

/** 点が決まって、まだ届いていない指摘も、ある物として足した答案。押した順どおりに、次の点を決めるため */
export const withWaiting = (answer: Answer, drafts: PendingIssue[] | undefined): Answer => {
  const waiting = (drafts ?? []).filter((d) => d.chosen && d.deduction !== null && !answer.issues.some((i) => i.id === d.id));
  return waiting.length ? { ...answer, issues: [...answer.issues, ...waiting as unknown as Issue[]] } : answer;
};

type Drafts = Record<string, PendingIssue[]>;
const withoutDraft = (map: Drafts, key: string, id: string): Drafts => {
  const list = (map[key] ?? []).filter((d) => d.id !== id);
  return list.length ? { ...map, [key]: list } : omit(map, key);
};
const withDraft = (map: Drafts, key: string, draft: PendingIssue): Drafts => {
  const list = map[key] ?? [];
  return { ...map, [key]: list.some((d) => d.id === draft.id) ? list.map((d) => (d.id === draft.id ? draft : d)) : [...list, draft] };
};

/** なぞった範囲に入る語が1つだけか。語の区切りが分からなければ、1つとみなす */
const isOneWord = (target: Target, snap: SnapResponse, page: PageUnits | undefined) => {
  if (target.type === 'field') return true;
  const lines = snap.units.length ? snap.units : page?.lines ?? [];
  return target.spans.reduce((n, span) => {
    const line = lines.find((l) => l.field_id === target.field_id && l.line === span.line);
    return n + Math.max(1, line?.units.filter(([x0, x1]) => (x0 + x1) / 2 > span.x0 && (x0 + x1) / 2 < span.x1).length ?? 1);
  }, 0) <= 1;
};

/* ---- 画面の外に置く控え（描き直しに関係しない物） ---- */
const queues = new Map<string, Promise<unknown>>();
const debounced = new Map<string, { timer: number; run: () => Promise<unknown> }>();
const buildRequester = createBuildRequester(1500);
let booting: Promise<void> | null = null;
let savedTimer: number | undefined;
/** 画面を移るたびに進める。遅れて届いた読み込みや吸着の結果を捨てる */
let openSeq = 0;
let snapSeq = 0;
let connectionSeq = 0;
let restoredTimer: number | undefined;
/** サーバーの保存先（パソコンのディスク）が断っている間 true。書けたら、帯をしまう */
let diskFull = false;
/** サーバーの失敗で届かなかった要求 → 答案。「もう一度」で、した順に送り直す。同じ答案の後の操作が届いたら、古い方は送らない */
const unsent = new Map<() => void, string>();
/** ○ を付けた・外した、最後の要求 */
const correctSent = new Map<string, object>();
/** いま送っている新しい指摘（二重に送らない。書き出しの前などは、終わるまで待つ） */
const creating = new Map<string, Promise<void>>();
/** 答案ごとの、サーバーの履歴に入らない操作（点のない書きかけを消した・元に戻した）。at はその時の答案の版 */
interface DraftStep { at: number; draft: PendingIssue; removed: boolean }
const draftUndo = new Map<string, DraftStep[]>();
const draftRedo = new Map<string, DraftStep[]>();
const pushStep = (map: Map<string, DraftStep[]>, key: string, step: DraftStep) => map.set(key, [...(map.get(key) ?? []), step]);
const dropStep = (map: Map<string, DraftStep[]>, key: string, step: DraftStep) => map.set(key, (map.get(key) ?? []).filter((x) => x !== step));
/** いま消している、使わなかった枠 */
let discarding: Promise<unknown> | null = null;
/** 書いてから消した指摘（「元に戻す」で戻れるので、足した枠は消さない） */
const keptFields = new Set<string>();

function debounce(key: string, wait: number, run: () => Promise<unknown>) {
  const old = debounced.get(key);
  if (old) window.clearTimeout(old.timer);
  const timer = window.setTimeout(() => {
    debounced.delete(key);
    void run();
  }, wait);
  debounced.set(key, { timer, run });
}

function cancelDebounce(key: string) {
  const old = debounced.get(key);
  if (old) window.clearTimeout(old.timer);
  debounced.delete(key);
}

const sleep = (ms: number) => new Promise((r) => window.setTimeout(r, ms));
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
const omit = <T,>(map: Record<string, T>, key: string): Record<string, T> => {
  const next = { ...map };
  delete next[key];
  return next;
};

export const useStudio = create<Studio>()((set, get) => {
  /* ---- 内部の道具 ---- */
  const current = () => {
    const { project, answerId, envelopes } = get();
    if (!project || !answerId) return null;
    const key = keyOf(project.id, answerId);
    const env = envelopes[key];
    if (!env) return null;
    const assignment = assignmentOf(project, env.answer);
    return { pid: project.id, aid: answerId, key, env, answer: env.answer, assignment };
  };

  const questionOf = (questionId: string): Question | undefined =>
    current()?.assignment?.questions.find((q) => q.id === questionId);

  const applyEnvelope = (pid: string, env: AnswerEnvelope) => {
    const key = keyOf(pid, env.answer.id);
    set((s) => {
      const old = s.envelopes[key];
      if (old && old.answer.revision > env.answer.revision) return {};
      const project = s.project && s.project.id === pid
        ? { ...s.project, answers: s.project.answers.map((a) => (a.id === env.answer.id ? env.answer : a)) }
        : s.project;
      const isCurrent = s.project?.id === pid && s.answerId === env.answer.id;
      const gone = isCurrent && s.selectedIssueId && !env.answer.issues.some((i) => i.id === s.selectedIssueId);
      return {
        envelopes: { ...s.envelopes, [key]: env },
        project,
        ...(gone ? { selectedIssueId: null } : {}),
      };
    });
  };

  const fetchAnswer = async (pid: string, aid: string) => {
    const env = await api.getAnswer(pid, aid);
    applyEnvelope(pid, env);
    return env;
  };

  const beginSave = () => {
    window.clearTimeout(savedTimer);
    set((s) => ({ inflight: s.inflight + 1, saveState: s.saveState === 'error' ? 'error' : 'saving' }));
  };

  const endSave = (ok: boolean) => {
    if (ok && diskFull) {
      diskFull = false;
      set({ storage: null });
    }
    set((s) => {
      const inflight = Math.max(0, s.inflight - 1);
      if (!ok) return { inflight, saveState: 'error' };
      // 前に失敗した文がまだ残っていれば、後の1つが保存できても「保存できた」とは言わない
      const left = s.saveState === 'error' && (unsent.size > 0
        || [s.issueDrafts, s.commentDrafts, s.overallDrafts, s.answerDrafts, s.transcriptDrafts].some((d) => Object.keys(d).length > 0));
      return { inflight, saveState: left ? 'error' : inflight > 0 ? 'saving' : 'saved' };
    });
  };

  /**
   * 1答案の変更要求を順番に送る。サーバーが止まっている間は順番を保ったまま待ち、戻ったら自分で送り直す。
   * 版の衝突は取り直して知らせる。repeatable は、2度送っても結果が変わらない要求。
   */
  const enqueue = (
    pid: string,
    aid: string,
    op: (revision: number) => Promise<AnswerEnvelope | void>,
    repeatable = true,
    again?: () => void,
  ): Promise<boolean> => {
    const key = keyOf(pid, aid);
    if (repeatable) {
      draftRedo.delete(key);
      if (get().toasts.some((t) => t.latestOnly)) set((s) => ({ toasts: s.toasts.filter((t) => !t.latestOnly) }));
    }
    const run = async (): Promise<boolean> => {
      beginSave();
      // 通信が切れた要求は、返事だけが届かず反映されていることがある
      let lostReply = false;
      for (let attempt = 0; ; attempt++) {
        try {
          const env = get().envelopes[key] ?? (await fetchAnswer(pid, aid));
          const result = await op(env.answer.revision);
          if (result) applyEnvelope(pid, result);
          for (const [resend, of] of unsent) if (of === key) unsent.delete(resend);
          endSave(true);
          return true;
        } catch (e) {
          const err = toApiRequestError(e);
          if (err.error.code === 'STORAGE_FAILED') {
            // 書ける所ができるまで、順番のまま待ってやり直す。その間は帯で言う
            diskFull = true;
            lostReply = true;
            set({ storage: err.error.fix.includes('空き') ? 'full' : 'failed' });
            letGo();       // 書けるまで返事は来ない。待たせた操作を捨てずに進める
            await sleep(3000);
            attempt = -1;
            continue;
          }
          if (err.isNetwork) {
            lostReply = true;
            if (!(await probeServer())) {
              await whenServerUp();
              attempt = -1;
              continue;
            }
            if (attempt < 3) {
              await sleep(800 * 2 ** attempt);
              continue;
            }
          }
          if (err.isRevisionConflict && lostReply && repeatable) {
            lostReply = false;
            if (await fetchAnswer(pid, aid).then(() => true, () => false)) continue;
          }
          endSave(false);
          const resend = () => { unsent.delete(resend); (again ?? (() => void enqueue(pid, aid, op, repeatable)))(); };
          const retry = { label: 'もう一度保存', run: resend };
          if (err.isRevisionConflict) {
            await fetchAnswer(pid, aid).catch(() => undefined);
            get().toast({
              tone: 'warn',
              message: '別の場所で答案が更新されていました。最新の内容を読み込みました。',
              detail: '入力した内容は残しています。',
              action: retry,
            });
          } else if (err.isNetwork) {
            get().toast({ tone: 'stop', message: err.error.message, detail: err.error.fix, action: retry });
          } else if (err.status >= 500) {
            if (repeatable) unsent.set(resend, key);
            get().toast({ tone: 'stop', message: err.error.message, detail: err.error.fix, action: retry });
          } else {
            get().fail(err);
          }
          return false;
        }
      }
    };
    const next = (queues.get(key) ?? Promise.resolve()).then(run, run);
    queues.set(key, next);
    return next;
  };

  /** 打ったばかりで、まだ送っていない文を先に送る。後から押した物が、元に戻す順番で先にならないように */
  const sendTyped = () => {
    const waiting = [...debounced.values()];
    for (const d of waiting) window.clearTimeout(d.timer);
    debounced.clear();
    waiting.forEach((d) => void d.run());
  };

  const sendIssueText = (pid: string, aid: string, issueId: string) => {
    const draftKey = `${keyOf(pid, aid)}/${issueId}`;
    return enqueue(pid, aid, async (revision) => {
      const draft = get().issueDrafts[draftKey];
      if (!draft) return;
      if (!get().envelopes[keyOf(pid, aid)]?.answer.issues.some((i) => i.id === issueId)) {
        set((s) => ({ issueDrafts: omit(s.issueDrafts, draftKey) }));
        return;
      }
      const result = await api.patchIssue(pid, aid, revision, issueId, { text: draft });
      // 先に新しい内容を入れる（下書きを先に捨てると、一瞬だけ古い値が入力欄に戻る）
      applyEnvelope(pid, result);
      set((s) => (same(s.issueDrafts[draftKey], draft) ? { issueDrafts: omit(s.issueDrafts, draftKey) } : {}));
    });
  };

  /** 短評の書きかけを、1回の保存で送る */
  const sendComments = (pid: string, aid: string, questionIds: string[]) => enqueue(pid, aid, async (revision) => {
    const sent = questionIds.flatMap((id) => {
      const draftKey = `${keyOf(pid, aid)}/${id}`;
      const draft = get().commentDrafts[draftKey];
      return draft ? [{ draftKey, draft }] : [];
    });
    if (!sent.length) return;
    const comments = sent.map(({ draft }) => ({
      ...draft, title: draft.title.trim() || questionOf(draft.question_id)?.title || draft.question_id,
    }));
    const result = await api.putComments(pid, aid, revision, { comments });
    // 先に新しい内容を入れる（下書きを先に捨てると、一瞬だけ古い値が入力欄に戻る）
    applyEnvelope(pid, result);
    set((s) => ({
      commentDrafts: sent.reduce((map, { draftKey, draft }) => (same(map[draftKey], draft) ? omit(map, draftKey) : map), s.commentDrafts),
    }));
  });
  const sendComment = (pid: string, aid: string, questionId: string) => sendComments(pid, aid, [questionId]);

  const sendOverall = (pid: string, aid: string) => {
    const key = keyOf(pid, aid);
    return enqueue(pid, aid, async (revision) => {
      const draft = get().overallDrafts[key];
      if (!draft) return;
      const result = await api.putOverall(pid, aid, revision, draft);
      // 先に新しい内容を入れる（下書きを先に捨てると、一瞬だけ古い値が入力欄に戻る）
      applyEnvelope(pid, result);
      set((s) => (same(s.overallDrafts[key], draft) ? { overallDrafts: omit(s.overallDrafts, key) } : {}));
    });
  };

  const sendAnswerInfo = (pid: string, aid: string) => {
    const key = keyOf(pid, aid);
    return enqueue(pid, aid, async (revision) => {
      const draft = get().answerDrafts[key];
      if (!draft) return;
      const result = await api.patchAnswer(pid, aid, revision, draft);
      // 先に新しい内容を入れる（下書きを先に捨てると、一瞬だけ古い値が入力欄に戻る）
      applyEnvelope(pid, result);
      set((s) => (same(s.answerDrafts[key], draft) ? { answerDrafts: omit(s.answerDrafts, key) } : {}));
    });
  };

  const sendTranscript = (pid: string, aid: string, fieldId: string) => {
    const draftKey = `${keyOf(pid, aid)}/${fieldId}`;
    return enqueue(pid, aid, async (revision) => {
      const draft = get().transcriptDrafts[draftKey];
      if (!draft) return;
      const result = await api.putTranscript(pid, aid, revision, { field_id: fieldId, texts: draft });
      applyEnvelope(pid, result);
      set((s) => ({
        transcriptDrafts: same(s.transcriptDrafts[draftKey], draft)
          ? omit(s.transcriptDrafts, draftKey)
          : s.transcriptDrafts,
        units: {},
      }));
    });
  };

  const selectedIssue = (): Issue | null => {
    const c = current();
    const id = get().selectedIssueId;
    return c?.answer.issues.find((i) => i.id === id) ?? null;
  };

  const markDraft = (key: string, id: string, patch: Partial<PendingIssue>) => {
    set((st) => {
      const draft = st.unsavedDrafts[key]?.find((d) => d.id === id);
      return {
        ...(draft ? { unsavedDrafts: withDraft(st.unsavedDrafts, key, { ...draft, ...patch }) } : {}),
        ...(st.pending?.id === id ? { pending: { ...st.pending, ...patch } } : {}),
      };
    });
  };

  const printed = (text: IssueText): IssueText => (text.on_answer_auto
    ? { ...text, on_answer: composeOnAnswer(text.error_kind, text.corrected) }
    : text);

  /**
   * 控えにある新しい指摘を作る。中身はいつも控えから読むので、閉じても、開き直して直しても、そのまま届く。
   * 送る前に控えが消されたら作らない。送った後に消されたら、作った指摘を消す。
   */
  const saveDraft = (pid: string, aid: string, id: string) => {
    const key = keyOf(pid, aid);
    const find = () => get().unsavedDrafts[key]?.find((d) => d.id === id);
    const onServer = () => get().envelopes[key]?.answer.issues.find((i) => i.id === id);
    const first = find();
    if (creating.has(id) || !first || first.deduction === null) return;
    markDraft(key, id, { saving: true, chosen: true });
    let sent: PendingIssue | null = null;
    sendTyped();
    const create = enqueue(pid, aid, async (revision) => {
      // 前の送信が届いていたら、作り直さない（直した分は、このあとの差分で送る）
      if (onServer()) return;
      const d = find();
      if (!d || d.deduction === null) return;
      sent = d;
      return api.createIssue(pid, aid, revision, {
        id: d.id,
        question_id: d.question_id,
        item_id: d.item_id,
        section_id: d.item_id ? null : d.section_id,
        kind: d.kind,
        category: null,
        question_type: null,
        deduction: d.deduction,
        target: d.target,
        text: printed(d.text),
      });
    }, true, () => saveDraft(pid, aid, id));

    creating.set(id, create.then(async (ok) => {
      const server = onServer();
      if (!ok || !server) {
        creating.delete(id);
        markDraft(key, id, { saving: false });
        return;
      }
      // 再読み込みの前に届いていた分は、対象を書き換えない（控えは対象の語句を持たないため）
      let last: PendingIssue | null = sent ?? (find() ? {
        ...find()!, text: server.text, item_id: server.item_id,
        section_id: server.section_id, kind: server.kind, deduction: server.deduction,
      } : null);
      // 送っている間に直した分を続けて送る
      for (let now = find(); now && last; now = find()) {
        const patch: IssuePatch = {};
        if (!same(now.text, last.text)) patch.text = printed(now.text);
        if (!same(now.target, last.target)) patch.target = now.target;
        if (now.item_id !== last.item_id) patch.item_id = now.item_id;
        if (now.item_id !== last.item_id || now.section_id !== last.section_id) {
          patch.section_id = now.item_id ? null : now.section_id;
        }
        if (now.deduction !== null) {
          if (now.kind !== last.kind) {
            patch.kind = now.kind;
            if (last.kind === '減点なし') patch.category = '途中から誤り';
            if (now.kind === '減点なし') patch.category = questionOf(now.question_id)?.method === '減点' ? '減点なし' : '別解で正解';
          }
          if (now.deduction !== last.deduction) patch.deduction = now.deduction;
        }
        if (!Object.keys(patch).length) break;
        last = now;
        if (!(await enqueue(pid, aid, (revision) => api.patchIssue(pid, aid, revision, id, patch)))) {
          // 指摘はできているので、届かなかった文は指摘の下書きとして残す
          const text = printed(now.text);
          set((st) => ({ issueDrafts: { ...st.issueDrafts, [`${key}/${id}`]: text } }));
          break;
        }
      }
      if (!find()) {
        await enqueue(pid, aid, async (revision) => (onServer() ? api.deleteIssue(pid, aid, revision, id) : undefined));
      }
      creating.delete(id);
      // 開いたままなら、作ったばかりの指摘を数字キーでそのまま直せる
      set((st) => ({
        unsavedDrafts: withoutDraft(st.unsavedDrafts, key, id),
        ...(st.pending?.id === id
          ? { pending: null, ...(onServer() ? { selectedIssueId: id } : {}) }
          : {}),
      }));
    }));
  };

  /** 点が決まった未保存の指摘を作る */
  const createPending = () => {
    const c = current();
    const p = get().pending;
    if (!c || !p || p.deduction === null || creating.has(p.id)) return;
    const question = questionOf(p.question_id);
    if (question && question.method !== '減点' && !p.item_id) {
      get().toast({ tone: 'warn', message: '先に「基準の項目」を選んでください。' });
      return;
    }
    if (askSection(p.question_id, p.item_id, p.section_id)) return;
    // 先に控えへ入れる（点を選んだ印を付けると、控えに写る）
    set({ pending: { ...p, saving: true, chosen: true } });
    saveDraft(c.pid, c.aid, p.id);
  };

  /** 送れていない指摘を送り直す（再読み込みの後・つなぎ直した後） */
  const resumeDrafts = () => {
    for (const [key, list] of Object.entries(get().unsavedDrafts)) {
      const [pid, aid] = key.split('/');
      // 白紙の欄で自動で入った点も、書いてあれば選んだ点として送る
      for (const d of list) if ((d.chosen || d.auto) && d.deduction !== null) saveDraft(pid, aid, d.id);
    }
  };

  const patchIssueById = (id: string, patch: IssuePatch): Promise<boolean> => {
    const c = current();
    if (!c) return Promise.resolve(false);
    sendTyped();
    return enqueue(c.pid, c.aid, (revision) => api.patchIssue(c.pid, c.aid, revision, id, patch));
  };

  /** 区分を選ぶまでは点を付けない */
  const askSection = (questionId: string, itemId: string | null, sectionId: string | null): boolean => {
    if (!needsSection(questionOf(questionId), current()?.answer, itemId, sectionId)) return false;
    get().toast({ tone: 'warn', message: '先に区分を選んでください。' });
    return true;
  };

  /** 配点を超える点は、送る前に理由を知らせて止める */
  const overLimit = (questionId: string, itemId: string | null, sectionId: string | null, deduction: number): boolean => {
    const question = questionOf(questionId);
    if (!question) return false;
    const limit = deductionLimit(question, itemId, sectionId);
    if (deduction <= limit) return false;
    const section = question.items.some((i) => i.id === itemId) ? null : question.sections.find((x) => x.id === sectionId);
    get().toast({ tone: 'warn', message: `引けるのは${limit}点までです。`, detail: section ? `「${section.name}」の配点は${section.max_points}点です。` : undefined });
    return true;
  };

  /**
   * 白紙の欄に自動で入れる点。設問が丸ごと白紙なら設問の満点、1つの区分の欄だけが白紙ならその区分の満点。
   * 区分や項目がまだ決まらない間は入れない（紙に出る点と得点を食い違わせない）。
   */
  const blankPoints = (question: Question, answer: Answer, itemId: string | null, sectionId: string | null): number | null => {
    const own = answer.fields.filter((f) => f.role === 'answer' && !f.deleted && f.question_id === question.id);
    if (own.length > 0 && own.every((f) => f.content === '空欄')) return question.max_points;
    if (question.method !== '減点') return question.items.find((i) => i.id === itemId)?.points ?? null;
    if (needsSection(question, answer, itemId, sectionId)) return null;
    return deductionLimit(question, itemId, sectionId);
  };

  /** 得点欄で × や途中の点を付けてある項目の、失った点 */
  const lossOf = (key: string, question: Question | undefined, answer: Answer, itemId: string | null): number | null => {
    const item = question?.items.find((i) => i.id === itemId);
    const lost = judgedLoss(item, get().judgementDrafts[`${key}/${itemId}`] ?? answer.judgements.find((j) => j.item_id === itemId));
    // 2件目からは、まだ引いていない分。もう全部引いてあれば同じ点（二重には引かれない）
    return lost === null ? null : lost - findingLoss(question!, item!, answer) || lost;
  };

  /** 自動で入った点のまま、説明などを書いて離れる時。その点を選んだ点として保存する */
  const keepAutoPoints = (pid: string, aid: string, p: PendingIssue) => {
    if (!p.auto || p.chosen || p.deduction === null || !hasContent(p)) return;
    if (!get().unsavedDrafts[keyOf(pid, aid)]?.some((d) => d.id === p.id)) return;
    saveDraft(pid, aid, p.id);
  };

  const isBlankField = (answer: Answer, p: PendingIssue) =>
    answer.fields.find((f) => f.id === p.target.field_id)?.content === '空欄';

  const pendingFromSnap = (page: number, snap: SnapResponse, target: Target): PendingIssue | null => {
    const c = current();
    if (!c) return null;
    const field = c.answer.fields.find((f) => f.id === target.field_id);
    const questionId = snap.question_id ?? field?.question_id ?? null;
    if (!questionId) {
      get().toast({ tone: 'warn', message: 'この欄はどの設問か分かりません。', detail: '左の一覧の「…」→「枠を直す」で設問を選んでください。' });
      return null;
    }
    const question = c.assignment?.questions.find((q) => q.id === questionId);
    // まだ届いていない指摘も、紙にある物として数える
    const answer = withWaiting(c.answer, get().unsavedDrafts[c.key]);
    const used = new Set(answer.issues.map((i) => i.item_id));
    const free = question?.items.filter((i) => !used.has(i.id)) ?? [];
    // まだ点のない項目。得点欄や右の欄で、先に点だけ付けた項目は除く
    const open = free.filter((i) => !(get().judgementDrafts[`${c.key}/${i.id}`] ?? c.answer.judgements.find((j) => j.item_id === i.id))?.result);
    // 先に × を付けてある項目が1つだけなら、その説明を書くつもりとみなす
    const wrong = question?.method === '減点' ? [] : free.filter((i) => lossOf(c.key, question, answer, i.id) !== null);
    const blank = !!question && field?.content === '空欄';
    const own = c.answer.fields.filter((f) => f.role === 'answer' && !f.deleted && f.question_id === questionId);
    // 設問が丸ごと白紙なら、サーバーが先頭の項目で満点を引く
    const whole = blank && own.every((f) => f.content === '空欄');
    // まだ使っていない項目が1つだけ（項目が1つの設問では、2か所目も同じ項目）なら、選ぶ手間を省く
    const itemId = whole ? question.items[0]?.id ?? null
      : question && question.method !== '減点'
        ? (question.items.length === 1 ? question.items[0].id : free.length === 1 ? free[0].id : wrong.length === 1 ? wrong[0].id : !wrong.length && open.length === 1 ? open[0].id : null)
        : null;
    const sectionId = question ? initialSection(c.pid, c.answer, question, field) : null;
    // 説明を書かずに離れたら指摘は残らず、付けてある × がそのまま残る
    const judged = blank || question?.method === '減点' ? null : lossOf(c.key, question, answer, itemId);
    return {
      id: uuid(),
      page,
      question_id: questionId,
      item_id: itemId,
      section_id: sectionId,
      kind: '通常',
      deduction: blank ? blankPoints(question, c.answer, itemId, sectionId) : judged,
      target,
      text: emptyText(),
      snap,
      altIndex: -1,
      existingIds: snap.existing_issue_ids,
      saving: false,
      ...(blank || judged !== null ? { auto: true } : {}),
    };
  };

  const afterLayoutChange = (ok: boolean) => {
    if (ok) set({ units: {} });
    return ok;
  };

  /** 開いている答案に紐づく状態を空にする。吸着の途中の結果も捨てる */
  const leaveAnswer = () => {
    snapSeq++;
    get().leaveFinding();
    return {
      retargetId: null,
      page: 1,
      selectedIssueId: null,
      pending: null,
      selectedFieldId: null,
      creatingField: null,
      keyGuard: null,
      activeQuestionId: null,
      mode: 'annotate' as const,
      notesOpen: false,
      cardQuestionId: null,
      inkHidden: false,
      units: {},
      isSnapping: false,
      outside: null,
    };
  };

  const showProject = (project: Project) =>
    set((s) => ({
      ...leaveAnswer(),
      project,
      answerId: null,
      exportJob: null,
      expandedProjectIds: { ...s.expandedProjectIds, [project.id]: true },
    }));

  /** 読み込むだけで、答案は開かない。開くのは利用者の操作を受けた側 */
  const loadProjectInto = async (pid: string) => {
    const seq = ++openSeq;
    const project = await api.getProject(pid);
    if (seq !== openSeq) return null;
    showProject(project);
    return project;
  };

  /** 利用者が取り込みを頼んだ直後だけ、1件目を開く */
  const openImported = async (pid: string, preferredAnswer?: string) => {
    const project = await loadProjectInto(pid);
    const first = project?.answers.find((a) => a.id === preferredAnswer) ?? project?.answers[0];
    if (first) await get().openAnswer(first.id);
  };

  /** 解答解説の PDF を登録する。失敗は投げる */
  const putAnswerKey = async (pid: string, assignmentId: string, file: File) => {
    const revision = get().project?.id === pid ? get().project!.revision : (await api.getProject(pid)).revision;
    const next = await api.uploadAnswerKey(pid, assignmentId, revision, file);
    set((s) => ({
      ...(s.project?.id === pid ? { project: next } : {}),
      answerKeyStamps: { ...s.answerKeyStamps, [assignmentId]: Date.now() },
    }));
  };

  /** 取り込みの途中の登録。読めなくても、答案の取り込みは続ける */
  const tryAnswerKey = async (pid: string, assignmentId: string, file: File | null | undefined) => {
    if (!file) return;
    set({ busy: '解答解説を取り込んでいます…' });
    try {
      await putAnswerKey(pid, assignmentId, file);
    } catch (e) {
      const err = toApiRequestError(e);
      get().toast({
        tone: 'warn',
        message: '解答解説の PDF は取り込めませんでした。',
        detail: `${err.error.message} 右上の「解答解説」から入れ直せます。`,
      });
    }
  };

  /** 受け取れない答案があれば、案件や課題を作る前に止める */
  const refuseUnreadable = async (files: File[]) => {
    for (const file of files) {
      const why = await whyUnreadable(file);
      if (why) throw new ApiRequestError(422, { code: 'PDF_INVALID', message: `${file.name}: ${why}`, fix: '', where: null, current_revision: null });
    }
  };

  const uploadInto = async (pid: string, assignmentId: string, files: File[]) => {
    set({ busy: '答案を取り込んでいます…' });
    const added = await api.uploadAnswers(pid, assignmentId, files);
    await get().refreshProjects();
    await openImported(pid, added[0]?.id);
    get().toast({ tone: 'success', message: `${added.length}件の答案を足しました。`, detail: '解答欄の枠を検出しています。' });
  };

  /** 再読み込み前の控えを片付けて送る。消えた答案の分は捨て、伏せて残した対象の語句は読み直す */
  const restoreUnsaved = async () => {
    const s = get();
    const keys = new Set([s.unsavedDrafts, s.issueDrafts, s.commentDrafts, s.overallDrafts]
      .flatMap((m) => Object.keys(m).map((k) => k.split('/').slice(0, 2).join('/'))));
    const found = new Map<string, Project | null>();
    for (const key of keys) {
      const [pid, aid] = key.split('/');
      if (!found.has(pid)) {
        if (!s.projects.some((p) => p.id === pid)) {
          if (s.health?.unreadable) continue;       // 消えたのでなく、読めないだけかもしれない
          found.set(pid, null);
        }
        else {
          const project = await api.getProject(pid).catch(() => undefined);
          if (project === undefined) continue;
          found.set(pid, project);
        }
      }
      const answer = found.get(pid)?.answers.find((a) => a.id === aid);
      if (!answer) dropDrafts(key);
      else {
        for (const map of ['issueDrafts', 'commentDrafts', 'overallDrafts'] as const) {
          for (const k of Object.keys(get()[map])) {
            if ((k !== key && !k.startsWith(`${key}/`)) || !isOutdated(k, answer)) continue;
            set((st) => ({ [map]: omit(st[map] as Record<string, unknown>, k) }));
            get().toast({ tone: 'warn', message: '後から書き直した文があるので、前の書きかけは入れませんでした。' });
          }
        }
        // 点を選んでいない控えが、もう指摘になっていれば片付ける
        for (const d of get().unsavedDrafts[key] ?? []) {
          if (!d.chosen && answer.issues.some((i) => i.id === d.id)) {
            set((st) => ({ unsavedDrafts: withoutDraft(st.unsavedDrafts, key, d.id) }));
          }
        }
      }
    }
    for (const [key, list] of Object.entries(get().unsavedDrafts)) {
      const [pid, aid] = key.split('/');
      for (const d of list) {
        if (d.target.text || d.target.type !== 'spans' || !d.target.spans.length) continue;
        const res = await api.snapAdjust(pid, aid, {
          field_id: d.target.field_id,
          spans: d.target.spans.map(({ line, x0, x1 }) => ({ line, x0, x1 })),
          snap_to_ink: false,
        }).catch(() => null);
        if (!res?.target) continue;
        const now = get().unsavedDrafts[key]?.find((x) => x.id === d.id);
        if (now && !now.target.text) {
          markDraft(key, d.id, { target: { ...now.target, text: res.target.text, text_source: res.target.text_source } });
        }
      }
    }
    await get().flushDrafts();
  };

  /** 再読み込みの前に開いていた答案・画面・ページへ戻す。案件か答案がもう無ければ、ホームのまま */
  const reopen = async (place: Place | null, project: Project | null) => {
    if (place && project?.answers.some((a) => a.id === place.aid)) {
      showProject(project);
      await get().openAnswer(place.aid);
      if (get().project?.id === place.pid && get().answerId === place.aid) {
        get().setPage(place.page);
      }
    }
    watchPlace(useStudio);
    useStudio.subscribe((s, old) => {
      if (s.page === old.page && s.answerId === old.answerId && s.activeQuestionId === old.activeQuestionId) return;
      // 設問が決まるのは、開き終えた時。それまでの仮のページは控えない
      if (s.project && s.answerId && s.activeQuestionId) rememberSeen(s.project.id, s.answerId, s.page, s.activeQuestionId);
    });
  };

  const boot = async () => {
    set({ offline: null });
    const place = loadPlace();
    try {
      const [projects, samples, settings, health, last] = await Promise.all([
        api.listProjects(),
        api.listSamples().catch(() => [] as SampleInfo[]),
        api.getSettings().catch(() => null),
        api.health().catch(() => null),
        place ? api.getProject(place.pid).catch(() => null) : null,
      ]);
      // 起動はホーム。答案を開くのは、同じ窓の再読み込みで、開いていた所へ戻るときだけ
      set({ projects, samples, settings, health, booted: true });
      void carryCorrect(projects);
      void reopen(place, last);
      void restoreUnsaved();
    } catch (e) {
      set({ booted: true, offline: toApiRequestError(e) });
    }
  };

  /** 前の版がこのブラウザに覚えていた ○ を、答案のデータへ移す。答案がもうなければ捨て、届かなければ次の起動でまた試す */
  const carryCorrect = async (projects: ProjectSummary[]) => {
    const found = new Map<string, Project | null | undefined>();
    for (const [key, ids] of Object.entries(loadOldCorrect())) {
      const [pid, aid] = key.split('/');
      if (!found.has(pid)) found.set(pid, projects.some((p) => p.id === pid) ? await api.getProject(pid).catch(() => undefined) : null);
      const project = found.get(pid);
      if (project === undefined) continue;
      const answer = project?.answers.find((a) => a.id === aid);
      const own = assignmentOf(project, answer)?.questions.filter((q) => q.method === '減点' && ids.includes(q.id)).map((q) => q.id) ?? [];
      if (answer && own.length) {
        const env = await api.putCorrect(pid, aid, answer.revision, { question_ids: own, on: true, carried: true }).catch(() => null);
        if (!env) continue;
        applyEnvelope(pid, env);
      }
      dropOldCorrect(key);
    }
  };

  /** 変わった設問へ動いて見せる。講評・氏名だけが変わった時は、その欄を開く */
  const showQuestion = (questionId: string) => {
    get().setActiveQuestion(questionId);
    // 講評の欄が開いたままだと、右の欄だけ、戻った設問が見えない
    if (get().notesOpen) set({ notesOpen: false, cardQuestionId: questionId });
    window.dispatchEvent(new CustomEvent(JUMP_TO_QUESTION, { detail: questionId }));
  };
  const showChange = (key: string, before: Answer) => {
    const c = current();
    if (c?.key !== key) return;
    const place = changedPlace(before, c.answer, c.assignment?.questions ?? []);
    const active = get().activeQuestionId;
    const id = active && place.questions.includes(active) ? active : place.questions[0];
    if (id) showQuestion(id);
    else if (place.notes && !get().notesOpen) get().openNotes(true);
  };

  /** いま元に戻せる・やり直せる、サーバーの履歴にない操作のうち、いちばん新しい物。点のない書きかけは、書いたこと自体が1つの操作 */
  const latestDraftStep = (key: string, way: 'undo' | 'redo'): DraftStep | undefined => {
    const onServer = (id: string) => !!get().envelopes[key]?.answer.issues.some((i) => i.id === id);
    const steps = ((way === 'undo' ? draftUndo : draftRedo).get(key) ?? []).filter((x) => !onServer(x.draft.id));
    const written = way === 'undo'
      ? (get().unsavedDrafts[key] ?? []).filter((d) => !creating.has(d.id) && !onServer(d.id)).map((draft): DraftStep => ({ at: draft.at ?? -1, draft, removed: false }))
      : [];
    return [...written, ...steps].reduce<DraftStep | undefined>((a, b) => (!a || b.at >= a.at ? b : a), undefined);
  };

  /** 書きかけを出す・しまう。way の向きに1つ進み、反対の向きに積む */
  const stepDraft = (key: string, way: 'undo' | 'redo', step: DraftStep, at: number) => {
    const put = step.removed === (way === 'undo');
    dropStep(way === 'undo' ? draftUndo : draftRedo, key, step);
    // 消したのを戻した時は、書いた時の順番のまま。やり直した時は、いま書いた物とみなす
    if (put) set((s) => ({ unsavedDrafts: withDraft(s.unsavedDrafts, key, { ...step.draft, saving: false, resumed: true, ...(way === 'redo' ? { at } : {}) }) }));
    else {
      keptFields.add(step.draft.id);
      set((s) => ({ unsavedDrafts: withoutDraft(s.unsavedDrafts, key, step.draft.id) }));
    }
    // やり直して出した書きかけは、それ自体が「元に戻せる物」なので、積まない
    if (way === 'undo') pushStep(draftRedo, key, { ...step, at });
    else if (!put) pushStep(draftUndo, key, { ...step, at });
  };

  /** 元に戻す・やり直す。書きかけとサーバーの履歴を、した順にたどる。続けて押されても1つずつ順に決める */
  const step = async (way: 'undo' | 'redo') => {
    const c = current();
    if (!c) return;
    // 語を合わせている間・なぞっただけ・枠の外の確かめ待ちなら、それをやめるだけ。前にした物は戻さない
    const { isSnapping, outside, pending } = get();
    if (way === 'undo' && (isSnapping || outside || (pending && !hasContent(pending)))) {
      snapSeq++;
      set({ isSnapping: false, outside: null });
      get().leaveFinding();
      return;
    }
    get().leaveFinding();
    set((s) => ({ toasts: s.toasts.filter((t) => t.action?.label !== '元に戻す') }));
    await get().flushDrafts();
    let before: Answer | null = null;
    let drafted: string | null = null;
    await enqueue(c.pid, c.aid, async (revision) => {
      const env = get().envelopes[c.key]!;
      const at = (way === 'undo' ? env.undo_revision : env.redo_revision) ?? null;
      const own = latestDraftStep(c.key, way);
      if (own && (at === null || own.at > at)) {
        stepDraft(c.key, way, own, revision);
        drafted = own.draft.question_id;
        return;
      }
      if (at === null) return;
      before = env.answer;
      return api[way](c.pid, c.aid, revision);
    }, false);
    set({ units: {} });
    if (before) showChange(c.key, before);
    else if (drafted && current()?.key === c.key) showQuestion(drafted);
  };

  const openNow = async (aid: string, pid?: string) => {
    const seq = ++openSeq;
    let project = get().project;
    if (pid && pid !== project?.id) {
      await get().flushDrafts();
      try {
        project = await api.getProject(pid);
      } catch (e) {
        get().fail(e);
        return;
      }
      if (seq !== openSeq) return;
      showProject(project);
    }
    if (!project) return;
    const projectId = project.id;
    const seen = seenPage(projectId, aid);
    if (get().answerId && get().answerId !== aid) void get().flushDrafts();
    set((s) => ({
      ...leaveAnswer(),
      answerId: aid,
      expandedProjectIds: { ...s.expandedProjectIds, [projectId]: true },
    }));
    try {
      const env = await fetchAnswer(projectId, aid);
      // 答案の番号は案件ごとに重なるので、案件も合わせて見る
      if (get().answerId !== aid || get().project?.id !== projectId) return;
      const assignment = assignmentOf(get().project, env.answer);
      const firstField = env.answer.fields
        .filter((f) => f.role === 'answer' && !f.deleted)
        .sort((a, b) => a.page - b.page || a.box[1] - b.box[1])[0];
      set({
        activeQuestionId: questionToResume(projectId, aid, seen, env.answer.fields, assignment?.questions.map((q) => q.id) ?? []),
        page: seen !== null && seen <= env.answer.page_count ? seen : firstField?.page ?? 1,
      });
    } catch (e) {
      get().fail(e);
    }
  };

  /** 指摘を、紙の記号の順に移る */
  const moveIssue = (delta: number) => {
    const c = current();
    if (!c || !c.answer.issues.length) return;
    const marks = c.env.score;
    const list = [...c.answer.issues].sort((a, b) =>
      markOf(marks, a).localeCompare(markOf(marks, b), 'ja'));
    const at = list.findIndex((i) => i.id === get().selectedIssueId);
    const next = at < 0 ? (delta > 0 ? 0 : list.length - 1) : (at + delta + list.length) % list.length;
    // J / K はキーで順に直していく操作なので、数字キーを止めない
    get().selectIssue(list[next].id);
    set({ keyGuard: { id: list[next].id, bumped: 0, another: null, stepped: true } });
  };

  /** 設問の番号が変わったら、この画面だけにある物（書きかけ・開いている設問・覚えている区分）も新しい番号へ移す */
  const renumber = (pid: string, assignmentId: string, keys: string[], to: NewNumbers, body: AssignmentInput) => {
    const moved = <T,>(map: Record<string, T>, name: (id: string) => string | null, change: (v: T, id: string) => T = (v) => v) =>
      Object.fromEntries(Object.entries(map).flatMap(([k, v]) => {
        const key = keys.find((x) => k.startsWith(`${x}/`));
        if (!key) return [[k, v]];
        const id = name(k.slice(key.length + 1));
        return id ? [[`${key}/${id}`, change(v, id)]] : [];
      }));
    const drafts = (list: PendingIssue[]) => list.flatMap((d) => renumberDraft(d, to, body) ?? []);
    for (const map of [draftUndo, draftRedo]) {
      for (const key of keys) {
        const steps = map.get(key);
        if (steps) map.set(key, steps.flatMap((x) => { const draft = renumberDraft(x.draft, to, body); return draft ? [{ ...x, draft }] : []; }));
      }
    }
    renumberSections(pid, assignmentId, to.question);
    renumberSeen(pid, keys.map((k) => k.slice(pid.length + 1)), to.question);
    set((s) => ({
      unsavedDrafts: Object.fromEntries(Object.entries(s.unsavedDrafts).map(([k, list]) => [k, keys.includes(k) ? drafts(list) : list])),
      commentDrafts: moved(s.commentDrafts, to.question, (v, id) => ({ ...v, question_id: id })),
      correctDrafts: moved(s.correctDrafts, to.question),
      judgementDrafts: moved(s.judgementDrafts, to.item),
      inks: Object.fromEntries(Object.entries(s.inks).map(([k, x]) => [k, keys.includes(k) ? { ...x, ink: renumberInk(x.ink, to) } : x])),
      ...(s.answerId && keys.includes(keyOf(pid, s.answerId)) ? {
        pending: s.pending && renumberDraft(s.pending, to, body),
        activeQuestionId: s.activeQuestionId && to.question(s.activeQuestionId),
        cardQuestionId: s.cardQuestionId && to.question(s.cardQuestionId),
      } : {}),
    }));
  };

  /** 課題を直した後の、開いている書きかけ。選び直しになった項目・区分と、自動で入る点を、引いた時と同じ決まりで入れ直す */
  const refreshPending = () => {
    const p = get().pending;
    if (!p || p.chosen) return;
    const again = pendingFromSnap(p.page, p.snap, p.target);
    if (!again) return;
    set({ pending: {
      ...p, item_id: p.item_id ?? again.item_id, section_id: p.section_id ?? again.section_id,
      ...(p.madeFieldId ? {} : { deduction: again.deduction, auto: again.auto }),
    } });
  };

  /** 消した案件・答案の書きかけは送らない */
  const dropDrafts = (prefix: string) => {
    const keep = <T,>(map: Record<string, T>) =>
      Object.fromEntries(Object.entries(map).filter(([k]) => k !== prefix && !k.startsWith(`${prefix}/`)));
    set((s) => ({
      unsavedDrafts: keep(s.unsavedDrafts),
      issueDrafts: keep(s.issueDrafts),
      commentDrafts: keep(s.commentDrafts),
      overallDrafts: keep(s.overallDrafts),
      answerDrafts: keep(s.answerDrafts),
      transcriptDrafts: keep(s.transcriptDrafts),
    }));
  };

  const initialLayout = loadLayout();
  let wasWide = leftFits();
  const restored = loadUnsaved();

  return {
    booted: false,
    offline: null,
    health: null,
    settings: null,
    projects: [],
    samples: [],
    templates: [],
    project: null,
    answerId: null,
    envelopes: {},
    busy: null,
    page: 1,
    pdfViews: loadPdfViews(),
    notesOpen: false,
    cardQuestionId: null,
    correctDrafts: {},
    questionAsks: 0,
    inkHidden: false,
    mode: 'annotate',
    focus: false,
    layout: initialLayout,
    ...shownSizes(initialLayout),
    sidebarOpen: initialLayout.leftOpen && leftFits(),
    sidebarPaired: false,
    attachOpen: false,
    isSnapping: false,
    outside: null,
    answerKeyStamps: {},
    expandedProjectIds: {},
    projectDetails: {},
    selectedIssueId: null,
    pending: null,
    activeQuestionId: null,
    questionTurn: 0,
    selectedFieldId: null,
    creatingField: null,
    focusRequest: { target: 'score', nonce: 0 },
    retargetId: null,
    keyGuard: null,
    kindDrafts: {},
    judgementDrafts: {},
    units: {},
    unsavedDrafts: restored.unsavedDrafts,
    issueDrafts: restored.issueDrafts,
    commentDrafts: restored.commentDrafts,
    overallDrafts: restored.overallDrafts,
    answerDrafts: {},
    transcriptDrafts: {},
    saveState: 'idle',
    storage: null,
    inflight: 0,
    connection: 'online',
    reconnects: 0,
    layoutShare: {},
    toasts: [],
    modal: null,
    builds: {},
    buildError: {},
    inks: {},
    builtRevisions: {},
    pagesLoading: 0,
    exportJob: null,

    init() {
      booting ??= boot().finally(() => { booting = null; });
      return booting;
    },

    async refreshProjects() {
      try {
        set({ projects: await api.listProjects() });
      } catch (e) {
        get().fail(e);
      }
    },


    async openProject(pid) {
      const seq = ++openSeq;
      await get().flushDrafts();
      if (seq !== openSeq) return;
      try {
        await loadProjectInto(pid);
      } catch (e) {
        get().fail(e);
      }
    },

    async resumeProject(pid) {
      if (get().project?.id !== pid) await get().openProject(pid);
      const project = get().project;
      const aid = project?.id === pid ? answerToResume(pid, project.answers) : null;
      if (aid && get().answerId !== aid) await get().openAnswer(aid);
    },

    goHome() {
      openSeq++;
      // 書きかけは案件・答案ごとの控えなので、画面を移った後に送っても混ざらない
      void get().flushDrafts();
      set({ ...leaveAnswer(), answerId: null, exportJob: null });
    },

    toggleSidebar(open) {
      const s = get();
      const next = open ?? !s.sidebarOpen;
      // 狭い窓と、解答解説を並べている間の開け閉めは、その場だけの物。覚えている開け閉めは変えない
      if (s.sidebarPaired || window.innerWidth < LEFT_FROM) set({ sidebarOpen: next });
      else get().setLayout({ leftOpen: next });
    },

    toggleReference(open) {
      const next = open ?? !isReferenceOpen(get());
      if (openAssignment(get())?.answer_key_pdf) get().setLayout({ referenceOpen: next });
      else set({ attachOpen: next });
    },

    pairSidebar(on) {
      if (on !== get().sidebarPaired) set({ sidebarPaired: on, sidebarOpen: !on && get().layout.leftOpen && leftFits() });
    },

    toggleBottom(open, tab) {
      get().setLayout({ bottomOpen: open ?? !get().bottomOpen, ...(tab ? { bottomTab: tab } : {}) });
    },

    fitWindow() {
      const { layout } = get();
      const wide = leftFits();
      if (wide !== wasWide) {
        wasWide = wide;
        if (!get().sidebarPaired) set({ sidebarOpen: layout.leftOpen && wide });
      }
      set(shownSizes(layout));
    },

    toggleProjectExpand(id) {
      const open = !get().expandedProjectIds[id];
      set((s) => ({ expandedProjectIds: { ...s.expandedProjectIds, [id]: open } }));
      if (!open || get().project?.id === id) return;
      api.getProject(id)
        .then((p) => set((s) => ({ projectDetails: { ...s.projectDetails, [id]: p } })))
        .catch((e) => get().fail(e));
    },

    async refreshProject() {
      const pid = get().project?.id;
      if (!pid) return;
      try {
        const project = await api.getProject(pid);
        if (get().project?.id === pid) set({ project });
      } catch (e) {
        get().fail(e);
      }
    },

    async openAnswer(aid, pid) {
      const release = holdOn();      // 開くまでに押したキーは、開いた答案に効く
      try {
        await openNow(aid, pid);
      } finally {
        release();
      }
    },

    async refreshAnswer(aid) {
      const { project, answerId } = get();
      const id = aid ?? answerId;
      if (!project || !id) return;
      try {
        await fetchAnswer(project.id, id);
      } catch (e) {
        get().fail(e);
      }
    },

    async importSample(sampleId) {
      set({ busy: 'サンプルを読み込んでいます…' });
      try {
        await get().flushDrafts();
        const project = await api.importSample(sampleId, { writing_style: '短め' });
        await get().refreshProjects();
        await openImported(project.id);
        set({ modal: null });
        get().toast({ tone: 'success', message: 'サンプルを読み込みました。', detail: '直したい語を、ざっくりなぞってください。' });
      } catch (e) {
        get().fail(e);
      } finally {
        set({ busy: null });
      }
    },

    async createProject(body, files, answerKey) {
      set({ busy: '講座を作っています…' });
      let made = '';
      try {
        await refuseUnreadable(files);
        const project = await api.createProject(body);
        made = project.id;
        const assignment = project.assignments[0];
        if (assignment) await tryAnswerKey(project.id, assignment.id, answerKey);
        if (files.length && assignment) await uploadInto(project.id, assignment.id, files);
        else {
          await get().refreshProjects();
          await openImported(project.id);
        }
        return true;
      } catch (e) {
        // 答案を渡せなかった時は、空の案件を残さない
        if (made && files.length) {
          await api.getProject(made).then((p) => (p.answers.length ? undefined : api.deleteProject(made))).catch(() => undefined);
        }
        await get().refreshProjects();
        get().fail(e);
        return false;
      } finally {
        set({ busy: null });
      }
    },

    async addAssignment(body, files, answerKey) {
      const project = get().project;
      if (!project) return false;
      set({ busy: '課題を足しています…' });
      try {
        await refuseUnreadable(files);
        const next = await api.addAssignment(project.id, project.revision, body);
        const added = next.assignments.find((a) => !project.assignments.some((b) => b.id === a.id));
        set({ project: next });
        if (added) await tryAnswerKey(project.id, added.id, answerKey);
        if (files.length && added) await uploadInto(project.id, added.id, files);
        return true;
      } catch (e) {
        await get().refreshProject();
        get().fail(e);
        return false;
      } finally {
        set({ busy: null });
      }
    },

    async addAnswers(assignmentId, files, answerKey) {
      const project = get().project;
      if (!project || !files.length) return false;
      set({ busy: 'PDF を取り込んでいます…' });
      try {
        await tryAnswerKey(project.id, assignmentId, answerKey);
        await uploadInto(project.id, assignmentId, files);
        return true;
      } catch (e) {
        get().fail(e);
        return false;
      } finally {
        set({ busy: null });
      }
    },

    async updateAssignment(assignmentId, body) {
      const pid = get().project?.id;
      if (!pid) return null;
      set({ busy: '保存しています…' });
      try {
        await get().flushDrafts();
        const project = get().project;
        const old = project?.assignments.find((a) => a.id === assignmentId);
        if (!project || !old || project.id !== pid) return null;
        const to = newNumbers(old, body);
        const keys = project.answers.filter((a) => a.assignment_id === assignmentId).map((a) => keyOf(pid, a.id));
        const lost = keys.flatMap((k) => get().unsavedDrafts[k] ?? []).find((d) => !to.question(d.question_id));
        if (lost) return `問${lost.question_id}は消せません。書きかけの指摘が付いています。その指摘を先に消してください。`;
        const next = await api.updateAssignment(pid, assignmentId, project.revision, body);
        renumber(pid, assignmentId, keys, to, body);
        if (get().project?.id !== pid) return null;
        set({ project: next, units: {} });
        await Promise.all(next.answers
          .filter((a) => a.assignment_id === assignmentId && get().envelopes[keyOf(pid, a.id)])
          .map((a) => fetchAnswer(pid, a.id).catch(() => undefined)));
        const c = current();
        if (c?.assignment && !c.assignment.questions.some((q) => q.id === get().activeQuestionId)) {
          set({ activeQuestionId: c.assignment.questions[0]?.id ?? null });
        }
        refreshPending();
        get().toast({ tone: 'success', message: '設問と配点を直しました。' });
        return null;
      } catch (e) {
        await get().refreshProject();
        const { message, fix } = toApiRequestError(e).error;
        return [message, fix].filter(Boolean).join(' ');
      } finally {
        set({ busy: null });
      }
    },

    async uploadAnswerKey(assignmentId, file) {
      const pid = get().project?.id;
      if (!pid) return false;
      set({ busy: '解答解説を取り込んでいます…' });
      try {
        await putAnswerKey(pid, assignmentId, file);
        // 入れたばかりの解答解説は、すぐ並べて見せる
        get().setLayout({ referenceOpen: true });
        return true;
      } catch (e) {
        await get().refreshProject();
        get().fail(e);
        return false;
      } finally {
        set({ busy: null });
      }
    },

    setOutsideQuestion(questionId) {
      set((s) => (s.outside ? { outside: { ...s.outside, question_id: questionId } } : {}));
    },

    dismissOutside() {
      set({ outside: null });
    },

    async pointOutside() {
      const trace = get().outside;
      const c = current();
      if (!trace || !c) return;
      const seq = ++snapSeq;
      const still = () => seq === snapSeq && get().project?.id === c.pid && get().answerId === c.aid;
      set({ outside: null, isSnapping: true });
      try {
        const before = new Set(c.answer.fields.map((f) => f.id));
        const made = await get().editLayout([{
          id: null, action: 'create', snap: false, role: 'answer', question_id: trace.question_id, page: trace.page,
          box: boxAround(c.answer.fields, trace.page, trace.rect), content: '文', script: 'mixed',
        }]);
        const field = made ? current()?.answer.fields.find((f) => !before.has(f.id) && !f.deleted) : undefined;
        if (!field || !still()) return;
        // いま押して確かめた枠なので、確定の印を付ける
        await enqueue(c.pid, c.aid, (revision) => api.confirmLayout(c.pid, c.aid, revision, { field_ids: [field.id] }));
        const snap = await api.snap(c.pid, c.aid, {
          page: trace.page, rect: trace.rect, start: trace.start, end: trace.end, unit: trace.unit, field_id: field.id,
        });
        if (!still()) return;
        const target: Target = snap.target ?? { field_id: field.id, type: 'field', mark: 'bracket', spans: [], text: '', text_source: null };
        const next = pendingFromSnap(trace.page, { ...snap, question_id: trace.question_id }, target);
        if (!next) return;
        // 作ったばかりの枠は「空欄」ではないので、点は人が選ぶ
        next.deduction = null;
        next.auto = false;
        next.madeFieldId = field.id;
        set((s) => ({
          pending: next,
          notesOpen: false,
          selectedIssueId: null,
          activeQuestionId: next.question_id,
          focusRequest: { target: 'score', nonce: s.focusRequest.nonce + 1 },
        }));
      } catch (e) {
        get().fail(e);
      } finally {
        if (seq === snapSeq) set({ isSnapping: false });
      }
    },

    async deleteProject() {
      const project = get().project;
      if (!project) return;
      try {
        await api.deleteProject(project.id);
        dropDrafts(project.id);
        openSeq++;
        set((s) => ({
          ...leaveAnswer(),
          project: null,
          answerId: null,
          exportJob: null,
          expandedProjectIds: omit(s.expandedProjectIds, project.id),
          projectDetails: omit(s.projectDetails, project.id),
        }));
        await get().refreshProjects();
      } catch (e) {
        get().fail(e);
      }
    },

    async deleteAnswer(aid) {
      const project = get().project;
      const answer = project?.answers.find((a) => a.id === aid);
      if (!project || !answer) return;
      const revision = get().envelopes[keyOf(project.id, aid)]?.answer.revision ?? answer.revision;
      try {
        await api.deleteAnswer(project.id, aid, revision);
        dropDrafts(keyOf(project.id, aid));
        set((s) => ({ envelopes: omit(s.envelopes, keyOf(project.id, aid)) }));
        // 開いていた答案を消したらホームへ。ほかの答案は開き直さない
        if (get().project?.id === project.id && get().answerId === aid) get().goHome();
        await get().refreshProject();
        await get().refreshProjects();
      } catch (e) {
        get().fail(e);
      }
    },

    setPage(page) {
      const c = current();
      const max = c?.answer.page_count ?? 1;
      set({ page: Math.min(max, Math.max(1, page)), outside: null });
    },

    setPdfView(key, view) {
      const pdfViews = { ...get().pdfViews, [key]: view };
      save(PDF_VIEWS_KEY, pdfViews);
      set({ pdfViews });
    },

    openNotes(open) {
      if (open) get().leaveFinding();
      set({ notesOpen: open, outside: null, ...(open ? { mode: 'annotate' as const } : {}) });
      if (!open) void get().flushDrafts();
    },

    openQuestion(id) {
      if (id) get().leaveFinding();
      set((s) => ({ cardQuestionId: id, ...(id ? { notesOpen: false, mode: 'annotate' as const, questionAsks: s.questionAsks + 1 } : {}) }));
      if (id) get().setActiveQuestion(id);
    },

    markCorrect(questionId, on) {
      const c = current();
      if (!c) return;
      const draftKey = `${c.key}/${questionId}`;
      sendTyped();
      set((s) => ({ correctDrafts: { ...s.correctDrafts, [draftKey]: on } }));
      const sent = {};
      correctSent.set(draftKey, sent);
      void enqueue(c.pid, c.aid, (revision) => api.putCorrect(c.pid, c.aid, revision, { question_ids: [questionId], on })).then(() => {
        // 続けて押し直した分があれば、その返事を待つ
        if (correctSent.get(draftKey) !== sent) return;
        correctSent.delete(draftKey);
        set((s) => ({ correctDrafts: omit(s.correctDrafts, draftKey) }));
      });
    },

    toggleInk(hidden) {
      set((s) => ({ inkHidden: hidden ?? !s.inkHidden }));
    },

    setMode(mode) {
      get().leaveFinding();
      set({
        mode,
        selectedFieldId: null,
        creatingField: null,
        outside: null,
        notesOpen: false,
      });
      if (mode === 'adjust') void get().loadTemplates();
    },

    toggleFocus(on) {
      set((s) => ({ focus: on ?? !s.focus }));
    },

    setLayout(patch) {
      const layout = { ...get().layout, ...patch };
      save(LAYOUT_KEY, layout);
      set({
        layout,
        ...shownSizes(layout),
        ...(patch.leftOpen === undefined ? {} : { sidebarOpen: patch.leftOpen }),
      });
    },

    resetLayout() {
      const { theme } = get().layout;
      get().setLayout({ ...DEFAULT_LAYOUT, theme });
      for (const key of PDF_VIEW_KEYS) get().setPdfView(key, { mode: 'fitWidth', scale: 1 });
      set({ focus: false });
    },

    setModal(modal) {
      set({ modal, ...(modal?.startsWith('export') ? { exportJob: null } : {}) });
    },

    toast(t) {
      if (t.tone === 'success' && get().storage) return;       // 残っていない物を、できたと言わない
      // 画面に出すのは1つ（6秒）。止まった知らせは、あとから来た軽い知らせで消さない
      set((s) => ({ toasts: [...s.toasts.filter((x) => x.tone === 'stop' && x.message !== t.message), { ...t, id: uuid() }] }));
    },

    dismissToast(id) {
      set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) }));
    },

    fail(e) {
      const err = toApiRequestError(e);
      get().toast({ tone: 'stop', message: err.error.message, detail: err.error.fix });
    },

    setServerUp(up) {
      const seq = ++connectionSeq;
      window.clearTimeout(restoredTimer);
      if (!up) {
        set({ connection: 'offline' });
        letGo();
        return;
      }
      if (get().connection !== 'offline') return;
      set((s) => ({ connection: 'restoring', reconnects: s.reconnects + 1 }));
      void (async () => {
        if (get().offline) await get().init();
        // 止まっている間の書きかけを送り切ってから、最新を取り直す
        await get().flushDrafts();
        await get().refreshProjects();
        await get().refreshProject();
        await get().refreshAnswer();
        await get().refreshExport();
        if (seq !== connectionSeq) return;
        const s = get();
        const unsent = [s.issueDrafts, s.commentDrafts, s.overallDrafts, s.answerDrafts, s.transcriptDrafts]
          .some((d) => Object.keys(d).length > 0)
          || Object.values(s.unsavedDrafts).some((list) => list.some((d) => d.chosen));
        if (unsent || s.saveState === 'error') {
          set({ connection: 'online' });
          return;
        }
        set({ connection: 'restored' });
        restoredTimer = window.setTimeout(() => set({ connection: 'online' }), 4000);
      })();
    },

    async loadUnits(page, force) {
      const c = current();
      if (!c) return;
      const key = `${c.key}/${page}`;
      if (!force && get().units[key]) return;
      try {
        const units = await api.getUnits(c.pid, c.aid, page);
        set((s) => ({ units: { ...s.units, [key]: units } }));
        if (units.ocr_pending && !force) window.setTimeout(() => void get().loadUnits(page, true), 4000);
      } catch {
        /* 点灯できないだけなので知らせない。選択は snap が行う */
      }
    },

    async snapSelection({ page, rect, start, end, unit, another }) {
      const c = current();
      if (!c) return;
      if (c.answer.layout_status === 'detecting') {
        get().toast({ tone: 'info', message: '枠を検出しています。終わるまでお待ちください。' });
        return;
      }
      const seq = ++snapSeq;
      set({ isSnapping: true, outside: null });
      try {
        await discarding;      // 前の指摘を離れて消える枠に、付けない
        const snap = await api.snap(c.pid, c.aid, { page, rect, start, end, unit, field_id: null });
        if (seq !== snapSeq || get().project?.id !== c.pid || get().answerId !== c.aid) return;
        const retargetId = get().retargetId;
        if (retargetId) {
          if (!snap.target) {
            get().toast({ tone: 'info', message: '解答欄の中の語をなぞってください。' });
            return;
          }
          set({ retargetId: null });
          void patchIssueById(retargetId, { target: snap.target });
          return;
        }
        if (!another && snap.existing_issue_ids.length && (!snap.target || isOneWord(snap.target, snap, get().units[`${c.key}/${page}`]))) {
          const id = snap.existing_issue_ids[0];
          get().selectIssue(id, false);
          const target = snap.target;
          if (target) {
            set({
              keyGuard: {
                id,
                bumped: 0,
                another: () => {
                  const next = pendingFromSnap(page, { ...snap, existing_issue_ids: [] }, target);
                  if (!next) return;
                  set((st) => ({
                    pending: next,
                    notesOpen: false,
                    selectedIssueId: null,
                    focusRequest: { target: 'score', nonce: st.focusRequest.nonce + 1 },
                  }));
                },
              },
            });
          }
          return;
        }
        // 前の指摘は、ここで離れる（書いてあれば、元の語に付いたまま紙に残る）
        get().leaveFinding();
        if (!snap.target) {
          const click = rect[0] === rect[2] && rect[1] === rect[3];
          if (click) return;
          // 枠の外でも弾かない。どの設問の答案かを1回だけ確かめる
          const questionId = nearestQuestion(c.answer.fields, page, rect)
            ?? get().activeQuestionId ?? c.assignment?.questions[0]?.id;
          if (questionId) set({ outside: { page, rect, start, end, unit, question_id: questionId } });
          return;
        }
        const next = pendingFromSnap(page, snap, snap.target);
        if (!next) return;
        set((s) => ({
          pending: next,
          notesOpen: false,
          selectedIssueId: null,
          activeQuestionId: next.question_id,
          // 点が先に付いている所でも、なぞった後の最初の数字は点。文は、字を打てばそのまま入る
          focusRequest: { target: 'score', nonce: s.focusRequest.nonce + 1 },
        }));
        if (snap.reasons.includes('multi_field')) {
          get().toast({ tone: 'info', message: '1つの指摘は1つの欄までです。', detail: '重なりの大きい欄を選びました。' });
        }
      } catch (e) {
        get().fail(e);
      } finally {
        // 後から始めた吸着があれば、そちらが終わるまで立てたままにする
        if (seq === snapSeq) set({ isSnapping: false });
      }
    },

    startWholeField(fieldId) {
      const c = current();
      const field = c?.answer.fields.find((f) => f.id === fieldId);
      if (!c || !field) return;
      const target: Target = { field_id: fieldId, type: 'field', mark: 'bracket', spans: [], text: '', text_source: null };
      const snap: SnapResponse = {
        question_id: field.question_id, target, confidence: 'high', reasons: [],
        text_candidates: [], alternatives: [], units: [], existing_issue_ids: [],
      };
      const next = pendingFromSnap(field.page, snap, target);
      if (!next) return;
      get().leaveFinding();
      set((s) => ({
        pending: next,
        notesOpen: false,
        selectedIssueId: null,
        page: field.page,
        activeQuestionId: next.question_id,
        focusRequest: { target: 'score', nonce: s.focusRequest.nonce + 1 },
      }));
    },

    cycleAlternative() {
      const p = get().pending;
      if (!p || !p.snap.alternatives.length || !p.snap.target) return;
      const next = p.altIndex + 1 >= p.snap.alternatives.length ? -1 : p.altIndex + 1;
      const target = next === -1 ? p.snap.target : p.snap.alternatives[next].target;
      set({ pending: { ...p, altIndex: next, target } });
    },

    chooseAlternative(index) {
      const p = get().pending;
      if (!p || !p.snap.target) return;
      const target = index < 0 ? p.snap.target : p.snap.alternatives[index]?.target;
      if (target) set({ pending: { ...p, altIndex: index, target } });
    },

    setRetarget(id) {
      set({ retargetId: id });
    },

    setPendingTargetText(text) {
      const p = get().pending;
      if (p) set({ pending: { ...p, target: { ...p.target, text, text_source: text ? 'manual' : null } } });
    },

    addAnotherOnPending() {
      const p = get().pending;
      if (p) set({ pending: { ...p, existingIds: [] } });
    },

    async adjustTarget(issueId, target, snapToInk) {
      const c = current();
      if (!c) return;
      const p = get().pending;
      const issue = c.answer.issues.find((i) => i.id === issueId);
      const before = p?.id === issueId ? p.target : issue?.target;
      if (!before) return;
      try {
        const res = await api.snapAdjust(c.pid, c.aid, {
          field_id: target.field_id,
          spans: target.spans.map(({ line, x0, x1 }) => ({ line, x0, x1 })),
          snap_to_ink: snapToInk,
        });
        const next = res.target;
        if (!next) return;
        const merged: Target = { ...next, mark: before.mark };
        const latest = get().pending;
        if (latest?.id === issueId) set({ pending: { ...latest, target: merged } });
        else if (get().unsavedDrafts[c.key]?.some((d) => d.id === issueId)) markDraft(c.key, issueId, { target: merged });
        else await patchIssueById(issueId, { target: merged });       // 届くまで、紙は動かした形で待つ
      } catch (e) {
        get().fail(e);
      }
    },

    async underlineText(issueId, fieldId, spans) {
      await get().flushDrafts();        // 打った文を先に送る。字の番号は、保存した文で数える
      const c = current();
      const before = c?.answer.issues.find((i) => i.id === issueId)?.target;
      if (!c || !before) return false;
      try {
        const target = await api.snapLetters(c.pid, c.aid, { issue_id: issueId, field_id: fieldId, spans });
        if (get().retargetId === issueId) set({ retargetId: null });
        return await patchIssueById(issueId, { target: { ...target, mark: before.mark } });
      } catch (e) {
        get().fail(e);
        return false;
      }
    },

    selectIssue(id, jump = true) {
      const c = current();
      // 作っている途中の指摘は、続けて打った文がまだ控えにしかない。届いた分を開くと、その文を消してしまう
      if (c && id && creating.has(id) && get().unsavedDrafts[c.key]?.some((d) => d.id === id)) { get().openDraft(id); return; }
      const prev = get().selectedIssueId;
      if (c && prev && prev !== id) {
        const draftKey = `${c.key}/${prev}`;
        if (get().issueDrafts[draftKey]) {
          cancelDebounce(`text:${draftKey}`);
          void sendIssueText(c.pid, c.aid, prev);
        }
      }
      const leaving = get().pending;
      if (c && leaving && leaving.id !== id) keepAutoPoints(c.pid, c.aid, leaving);
      const issue = c?.answer.issues.find((i) => i.id === id);
      const page = issue ? c?.answer.fields.find((f) => f.id === issue.target.field_id)?.page : undefined;
      // 閉じたら、いま書いた指摘の設問へ。右の欄に前に開いた設問を残すと、短評を違う設問に書いてしまう
      const left = id ? null : leaving?.question_id ?? c?.answer.issues.find((i) => i.id === prev)?.question_id;
      set({
        selectedIssueId: id,
        pending: null,
        ...(left ? { cardQuestionId: left } : {}),
        retargetId: null,
        keyGuard: id ? { id, bumped: 0, another: null } : null,
        ...(id ? { notesOpen: false } : {}),
        ...(issue ? { activeQuestionId: issue.question_id } : {}),
        ...(jump && page ? { page } : {}),
      });
    },

    stepIssue(delta) {
      // 作っている・消している指摘があれば、届いてから、紙の記号の順に移る
      const now = current();
      if (now && get().connection !== 'offline' && (creating.size || (get().inflight && now.answer.issues.length))) {
        void holdWhile(get().flushDrafts().then(() => { if (current()?.key === now.key) moveIssue(delta); }));
        return;
      }
      moveIssue(delta);
    },

    bumpKeyGuard() {
      const g = get().keyGuard;
      if (g) set({ keyGuard: { ...g, bumped: g.bumped + 1 } });
    },

    unlockKeys() {
      set({ keyGuard: null });
    },

    stepQuestion(delta) {
      const c = current();
      const qs = c?.assignment?.questions ?? [];
      if (!qs.length) return;
      const at = qs.findIndex((q) => q.id === get().activeQuestionId);
      get().setActiveQuestion(qs[(at + delta + qs.length) % qs.length].id);
    },

    stepAnswer(delta) {
      const { project, answerId } = get();
      if (!project || !answerId) return;
      const at = project.answers.findIndex((a) => a.id === answerId);
      const next = project.answers[at + delta];
      if (next) void get().openAnswer(next.id);
    },

    setActiveQuestion(id, jump = true) {
      const c = current();
      const field = c?.answer.fields.find((f) => f.role === 'answer' && !f.deleted && f.question_id === id);
      get().leaveFinding();
      set((s) => ({
        activeQuestionId: id,
        // 右で設問が開いていれば一緒に替える。違う設問に短評を書かせない
        ...(s.cardQuestionId ? { cardQuestionId: id } : {}),
        ...(jump && field ? { page: field.page } : {}),
      }));
    },

    chooseDeduction(deduction) {
      const p = get().pending;
      if (p) {
        if (askSection(p.question_id, p.item_id, p.section_id)) return;
        if (overLimit(p.question_id, p.item_id, p.section_id, deduction)) return;
        const kind: IssueKind = p.kind === '減点なし' ? '通常' : p.kind;
        set((s) => ({
          pending: { ...p, deduction, kind },
          focusRequest: { target: 'corrected', nonce: s.focusRequest.nonce + 1 },
        }));
        createPending();
        return;
      }
      const issue = selectedIssue();
      if (!issue) return;
      set({ keyGuard: null });
      if (issue.category !== '白紙' && overLimit(issue.question_id, issue.item_id, issue.section_id, deduction)) return;
      if (issue.deduction === deduction && issue.kind !== '減点なし') {
        set((s) => ({ focusRequest: { target: 'corrected', nonce: s.focusRequest.nonce + 1 } }));
        return;
      }
      const patch: IssuePatch = { deduction };
      if (issue.kind === '減点なし') {
        patch.kind = '通常';
        patch.category = '途中から誤り';
      }
      patchIssueById(issue.id, patch);
      set((s) => ({ focusRequest: { target: 'corrected', nonce: s.focusRequest.nonce + 1 } }));
    },

    chooseNoDeduction() {
      const p = get().pending;
      if (p) {
        if (askSection(p.question_id, p.item_id, p.section_id)) return;
        set({ pending: { ...p, deduction: 0, kind: '減点なし' } });
        createPending();
        return;
      }
      const issue = selectedIssue();
      if (!issue) return;
      set({ keyGuard: null });
      const category: IssueCategory = questionOf(issue.question_id)?.method === '減点' ? '減点なし' : '別解で正解';
      patchIssueById(issue.id, { kind: '減点なし', deduction: 0, category });
    },

    setKind(kind) {
      if (kind === '減点なし') {
        get().chooseNoDeduction();
        return;
      }
      const p = get().pending;
      if (p) {
        const deduction = p.kind === '減点なし' ? null : p.deduction;
        set({ pending: { ...p, kind, deduction } });
        return;
      }
      const c = current();
      const issue = selectedIssue();
      if (!c || !issue) return;
      const draftKey = `${c.key}/${issue.id}`;
      if ((get().kindDrafts[draftKey] ?? issue.kind) === kind) return;
      set((s) => ({ keyGuard: null, kindDrafts: { ...s.kindDrafts, [draftKey]: kind } }));
      void enqueue(c.pid, c.aid, async (revision) => {
        // 前の切り替えが反映された後の内容を見て決める
        const latest = get().envelopes[c.key]?.answer.issues.find((i) => i.id === issue.id);
        if (!latest) return;
        const patch: IssuePatch = { kind };
        if (latest.kind === '減点なし') {
          patch.category = '途中から誤り';
          if (kind !== '判読できない') patch.deduction = Math.max(1, latest.deduction);
        } else if (kind !== '判読できない' && latest.deduction === 0) {
          patch.deduction = 1;
        }
        return api.patchIssue(c.pid, c.aid, revision, issue.id, patch);
      }).then(() => {
        set((s) => (s.kindDrafts[draftKey] === kind ? { kindDrafts: omit(s.kindDrafts, draftKey) } : {}));
      });
    },

    setItem(itemId) {
      const p = get().pending;
      if (p) {
        // 項目が決まったら、点のキーがそのまま効くようにする
        const cur = current();
        const q = questionOf(p.question_id);
        const auto = p.auto && !p.chosen && cur && q ? { deduction: isBlankField(cur.answer, p) ? blankPoints(q, cur.answer, itemId, p.section_id) : lossOf(cur.key, q, cur.answer, itemId) } : {};
        set((s) => ({
          pending: { ...p, item_id: itemId, ...auto },
          focusRequest: { target: 'score', nonce: s.focusRequest.nonce + 1 },
        }));
        return;
      }
      const issue = selectedIssue();
      const c = current();
      if (c && issue) {
        const question = questionOf(issue.question_id);
        const field = c.answer.fields.find((f) => f.id === issue.target.field_id);
        patchIssueById(issue.id, {
          item_id: itemId,
          // 保存済みの指摘は区分なしで送れないので、どちらもなければ先頭
          section_id: itemId || !question ? null
            : question.items.find((i) => i.id === issue.item_id)?.section_id
              ?? initialSection(c.pid, c.answer, question, field)
              ?? question.sections[0]?.id ?? null,
        });
      }
    },

    setSection(sectionId) {
      const p = get().pending;
      const issueNow = p ? null : selectedIssue();
      // 選んだ区分の配点を超える点は付けられない
      const questionId = p?.question_id ?? issueNow?.question_id;
      const deduction = p ? p.deduction : issueNow?.deduction;
      const c = current();
      const question = questionId ? questionOf(questionId) : undefined;
      // 区分を初めて選ぶときは断らない。先に入っていた点が区分の配点を超えるなら、点を選び直してもらう
      const first = !!p && needsSection(question, c?.answer, p.item_id, p.section_id);
      const follows = !!p?.auto && !p.chosen;       // 自動で入った点は、下で区分の満点に合わせ直す
      if (!first && !follows && questionId && deduction && issueNow?.category !== '白紙' && overLimit(questionId, null, sectionId, deduction)) return;
      const fieldId = p?.target.field_id ?? issueNow?.target.field_id;
      const field = c?.answer.fields.find((f) => f.id === fieldId);
      if (c && field && questionId && sectionId) {
        rememberSection(c.pid, c.answer.assignment_id, questionId, field, sectionId);
      }
      if (p) {
        const over = first && !!question && !!p.deduction && p.deduction > deductionLimit(question, null, sectionId);
        // 白紙の欄で自動で入る点は、選んだ区分の満点に合わせる
        const auto = p.auto && !p.chosen && c && question
          ? { deduction: blankPoints(question, c.answer, p.item_id, sectionId) } : {};
        set({ pending: { ...p, section_id: sectionId, ...(over ? { deduction: null } : {}), ...auto } });
        return;
      }
      const issue = selectedIssue();
      if (issue) patchIssueById(issue.id, { section_id: sectionId });
    },

    patchSelected(patch) {
      const issue = selectedIssue();
      return issue ? patchIssueById(issue.id, patch) : Promise.resolve(false);
    },

    setText(patch) {
      const p = get().pending;
      const apply = (base: IssueText): IssueText => {
        const next = { ...base, ...patch };
        if (next.on_answer_auto) next.on_answer = composeOnAnswer(next.error_kind, next.corrected);
        return next;
      };
      if (get().keyGuard) set({ keyGuard: null });      // 書き始めたら、見ているだけではない
      if (p) {
        set({ pending: { ...p, text: apply(p.text) } });
        return;
      }
      const c = current();
      const issue = selectedIssue();
      if (!c || !issue) return;
      const draftKey = `${c.key}/${issue.id}`;
      const base = get().issueDrafts[draftKey] ?? issue.text;
      set((s) => ({ issueDrafts: { ...s.issueDrafts, [draftKey]: apply(base) } }));
      debounce(`text:${draftKey}`, 300, () => sendIssueText(c.pid, c.aid, issue.id));
    },

    leaveFinding() {
      // 書きかけの中身は、書くたびに控え（unsavedDrafts）へ写してある。ここでは欄を閉じるだけ
      if (get().pending || get().selectedIssueId || get().retargetId) get().selectIssue(null);
    },

    openDraft(id) {
      const c = current();
      const draft = c && get().unsavedDrafts[c.key]?.find((d) => d.id === id);
      if (!c || !draft) return;
      if (get().pending?.id === id) return;
      if (!creating.has(id) && c.answer.issues.some((i) => i.id === id)) {
        get().selectIssue(id, false);
        return;
      }
      (document.activeElement as HTMLElement | null)?.blur();
      // 開いていた指摘の書きかけは、ここで送る
      get().selectIssue(null);
      set((s) => ({
        pending: { ...draft, resumed: true },
        // 点の決まった指摘は、送っている間も、届いた後と同じに、見ているだけとして開く
        keyGuard: draft.chosen ? { id, bumped: 0, another: null } : null,
        notesOpen: false,
        mode: 'annotate',
        activeQuestionId: draft.question_id,
        page: draft.page,
        ...(draft.deduction === null ? { focusRequest: { target: 'score' as const, nonce: s.focusRequest.nonce + 1 } } : {}),
      }));
    },

    deleteIssue(id) {
      const c = current();
      const p = get().pending;
      if (!id && p) {
        if (!c) return;
        const kept = hasContent(p);
        // 「元に戻す」で指摘が戻れるように、書いてあった指摘の枠は残す
        if (kept) keptFields.add(p.id);
        const writtenAt = get().unsavedDrafts[c.key]?.find((d) => d.id === p.id)?.at;
        // 送っている途中なら、作る・消すがサーバーの履歴に入る
        const gone: DraftStep | null = kept && !p.saving && !creating.has(p.id) ? { at: c.answer.revision, draft: { ...p, at: writtenAt }, removed: true } : null;
        if (gone) pushStep(draftUndo, c.key, gone);
        set((s) => ({ pending: null, cardQuestionId: p.question_id, unsavedDrafts: withoutDraft(s.unsavedDrafts, c.key, p.id) }));
        if (kept) {
          get().toast({
            tone: 'info',
            message: '指摘を消しました',
            action: {
              label: '元に戻す',
              run: () => {
                if (gone) dropStep(draftUndo, c.key, gone);
                set((s) => ({ unsavedDrafts: withDraft(s.unsavedDrafts, c.key, { ...p, saving: false, resumed: true, at: writtenAt }) }));
                if (p.chosen) saveDraft(c.pid, c.aid, p.id);
              },
            },
          });
        }
        return;
      }
      const issueId = id ?? get().selectedIssueId;
      const issue = c?.answer.issues.find((i) => i.id === issueId);
      if (!c || !issue) return;
      const mark = markOf(c.env.score, issue) || '指摘';
      const draftKey = `${c.key}/${issue.id}`;
      cancelDebounce(`text:${draftKey}`);
      set((s) => ({ selectedIssueId: null, ...(issueId === s.selectedIssueId ? { cardQuestionId: issue.question_id } : {}), issueDrafts: omit(s.issueDrafts, draftKey) }));
      sendTyped();
      let from: number | null = null;
      void enqueue(c.pid, c.aid, async (revision) => {
        if (!get().envelopes[c.key]?.answer.issues.some((i) => i.id === issue.id)) return;
        from = revision;
        return api.deleteIssue(c.pid, c.aid, revision, issue.id);
      }).then((ok) => {
        if (ok) {
          // すぐ後にほかの変更が続いていたら、「元に戻す」はこの指摘ではなく、その変更を戻してしまう
          const last = get().envelopes[c.key]?.undo_revision === from;
          get().toast({
            tone: 'info',
            message: '指摘を消しました',
            ...(last ? { latestOnly: true, action: { label: '元に戻す', run: () => get().undo() } } : {}),
          });
        }
      });
    },

    undo() {
      void holdWhile(step('undo'));
    },

    redo() {
      void holdWhile(step('redo'));
    },

    setJudgement(itemId, result, points) {
      const c = current();
      if (!c) return;
      const draftKey = `${c.key}/${itemId}`;
      const draft: JudgementDraft = { result, points };
      sendTyped();
      set((s) => ({ judgementDrafts: { ...s.judgementDrafts, [draftKey]: draft } }));
      void enqueue(c.pid, c.aid, (revision) =>
        api.putJudgements(c.pid, c.aid, revision, { judgements: [{ item_id: itemId, result, points }] }))
        .then(() => set((s) => (s.judgementDrafts[draftKey] === draft ? { judgementDrafts: omit(s.judgementDrafts, draftKey) } : {})));
    },

    setComment(questionId, patch) {
      const c = current();
      if (!c) return;
      const draftKey = `${c.key}/${questionId}`;
      const saved = c.answer.comments.find((x) => x.question_id === questionId);
      const base: CommentInput = get().commentDrafts[draftKey] ?? {
        question_id: questionId,
        title: saved?.title ?? questionOf(questionId)?.title ?? questionId,
        body: saved?.body ?? '',
      };
      set((s) => ({ commentDrafts: { ...s.commentDrafts, [draftKey]: { ...base, ...patch } } }));
      debounce(`comment:${draftKey}`, 500, () => sendComment(c.pid, c.aid, questionId));
    },

    fillComments(questionIds, body) {
      const c = current();
      if (!c || !questionIds.length) return;
      const { pid, aid, key } = c;
      /** 書きかけがなければ保存済みの物。答案を移った後の「元に戻す」でも、元の答案を見る */
      const now = (id: string): CommentInput => {
        const saved = get().envelopes[key]?.answer.comments.find((x) => x.question_id === id);
        return get().commentDrafts[`${key}/${id}`]
          ?? { question_id: id, title: saved?.title ?? questionOf(id)?.title ?? id, body: saved?.body ?? '' };
      };
      const put = (list: CommentInput[]) => {
        if (!list.length) return;
        set((s) => ({ commentDrafts: { ...s.commentDrafts, ...Object.fromEntries(list.map((d) => [`${key}/${d.question_id}`, d])) } }));
        void sendComments(pid, aid, list.map((d) => d.question_id));
      };
      const before = questionIds.map(now);
      put(before.map((d) => ({ ...d, body })));
      get().toast({
        tone: 'success', message: `${before.length}問に入れました。`,
        // 入れた後に書き直した短評は、そのまま残す
        action: { label: '元に戻す', run: () => put(before.filter((d) => now(d.question_id).body === body)) },
      });
    },

    setOverall(patch) {
      const c = current();
      if (!c) return;
      const base = get().overallDrafts[c.key] ?? c.answer.overall;
      set((s) => ({ overallDrafts: { ...s.overallDrafts, [c.key]: { ...emptyOverall(), ...base, ...patch } } }));
      debounce(`overall:${c.key}`, 500, () => sendOverall(c.pid, c.aid));
    },

    setAnswerInfo(patch) {
      const c = current();
      if (!c) return;
      set((s) => ({ answerDrafts: { ...s.answerDrafts, [c.key]: { ...s.answerDrafts[c.key], ...patch } } }));
      debounce(`info:${c.key}`, 600, () => sendAnswerInfo(c.pid, c.aid));
    },

    moveInk(nudge) {
      const c = current();
      if (!c) return;
      sendTyped();
      const env = get().envelopes[c.key];
      const nudges = env.answer.nudges.filter((n) => n.kind !== nudge.kind || n.id !== nudge.id);
      if (nudge.dx || nudge.dy) nudges.push(nudge);
      // 紙の上では、返事を待たずに動いたままにする
      set((s) => ({ envelopes: { ...s.envelopes, [c.key]: { ...env, answer: { ...env.answer, nudges } } } }));
      void enqueue(c.pid, c.aid, (revision) => api.putNudge(c.pid, c.aid, revision, nudge)).then((ok) => { if (!ok) void get().refreshAnswer(); });
    },

    setTranscript(field, index, value) {
      const c = current();
      if (!c) return;
      const draftKey = `${c.key}/${field.id}`;
      const base = get().transcriptDrafts[draftKey] ?? field.rows.map((r) => r.text);
      const next = base.map((t, i) => (i === index ? (value === '' ? null : value) : t));
      set((s) => ({ transcriptDrafts: { ...s.transcriptDrafts, [draftKey]: next } }));
      debounce(`transcript:${draftKey}`, 700, () => sendTranscript(c.pid, c.aid, field.id));
    },

    /** 間引き中の入力をすぐ送り、送り終わるまで待つ */
    async flushDrafts() {
      sendTyped();
      [...unsent.keys()].forEach((resend) => resend());
      const each = (map: Record<string, unknown>, send: (pid: string, aid: string, rest: string) => unknown) => {
        for (const key of Object.keys(map)) {
          const [pid, aid, ...rest] = key.split('/');
          void send(pid, aid, rest.join('/'));
        }
      };
      const s = get();
      each(s.issueDrafts, sendIssueText);
      each(s.commentDrafts, sendComment);
      each(s.overallDrafts, sendOverall);
      each(s.answerDrafts, sendAnswerInfo);
      each(s.transcriptDrafts, sendTranscript);
      resumeDrafts();
      await Promise.all([...creating.values()]);
      const results = await Promise.all([...queues.values()]);
      return results.every((r) => r !== false);
    },

    selectField(id) {
      set({ selectedFieldId: id });
    },

    setCreatingField(value) {
      set({ creatingField: value, selectedFieldId: null });
    },

    discardField(pid, aid, fieldId) {
      discarding = holdWhile(enqueue(pid, aid, (revision) => api.discardField(pid, aid, revision, { field_id: fieldId }).catch((e) => {
        const err = toApiRequestError(e);
        // 指摘が付いた枠などは消さない決まりなので、断られても知らせない
        if (err.isNetwork || err.isRevisionConflict) throw e;
      })).then((ok) => { if (ok) set({ units: {} }); }));
    },

    async editLayout(edits) {
      const c = current();
      if (!c) return false;
      sendTyped();
      const ok = await enqueue(c.pid, c.aid, (revision) => api.patchLayout(c.pid, c.aid, revision, { edits }));
      return afterLayoutChange(ok);
    },

    async confirmLayout(fieldIds) {
      const c = current();
      if (!c) return;
      sendTyped();
      const ok = await enqueue(c.pid, c.aid, (revision) =>
        api.confirmLayout(c.pid, c.aid, revision, { field_ids: fieldIds }));
      if (afterLayoutChange(ok)) get().toast({ tone: 'success', message: '枠を確かめました。' });
    },

    async detectLayout(discardEdits) {
      const c = current();
      if (!c) return;
      await enqueue(c.pid, c.aid, async (revision) => {
        await api.detectLayout(c.pid, c.aid, revision, { template: 'auto', discard_edits: discardEdits });
        await fetchAnswer(c.pid, c.aid);
      });
    },

    async loadTemplates() {
      try {
        set({ templates: await api.listTemplates() });
      } catch {
        set({ templates: [] });
      }
    },

    async applyTemplate(templateId) {
      const c = current();
      if (!c) return;
      const ok = await enqueue(c.pid, c.aid, async (revision) => {
        await api.applyTemplate(c.pid, c.aid, revision, { template_id: templateId });
        await fetchAnswer(c.pid, c.aid);
      });
      if (afterLayoutChange(ok)) get().toast({ tone: 'info', message: '用紙の型を適用しています。' });
    },

    async saveTemplate(name) {
      const c = current();
      if (!c) return;
      try {
        await api.createTemplate({ name, project_id: c.pid, answer_id: c.aid });
        await get().loadTemplates();
        get().toast({ tone: 'success', message: '用紙の型として保存しました。' });
      } catch (e) {
        get().fail(e);
      }
    },

    async requestBuild() {
      const c = current();
      if (!c) return;
      try {
        const revision = c.answer.revision;
        const build = await api.requestBuild(c.pid, c.aid);
        set((s) => {
          const old = s.builds[c.key];
          return {
            builds: {
              ...s.builds,
              [c.key]: {
                current: build,
                last_success: build.status === 'succeeded' ? build : old?.last_success ?? null,
                up_to_date: build.status === 'succeeded',
              },
            },
            buildError: omit(s.buildError, c.key),
            builtRevisions: { ...s.builtRevisions, [c.key]: revision },
          };
        });
        await get().refreshBuild();
      } catch (e) {
        const err = toApiRequestError(e);
        set((s) => ({ buildError: { ...s.buildError, [c.key]: `${err.error.message} ${err.error.fix}` } }));
      }
    },

    async refreshBuild() {
      const c = current();
      if (!c) return;
      try {
        const state = await api.latestBuild(c.pid, c.aid);
        set((s) => ({ builds: { ...s.builds, [c.key]: state } }));
      } catch {
        /* 次の見直しでまた取る */
      }
    },

    async loadInk() {
      const c = current();
      const id = c && get().builds[c.key]?.last_success?.id;
      if (!c || !id || get().inks[c.key]?.id === id) return;
      try {
        const ink = await api.buildInk(c.pid, c.aid, id);
        // 待つ間に、もっと新しい組版ができていれば、そちらに任せる
        if (get().builds[c.key]?.last_success?.id === id) set((s) => ({ inks: { ...s.inks, [c.key]: { id, ink } } }));
      } catch {
        /* 次の組版でまた取る。それまでは前の赤入れを出しておく */
      }
    },

    async startExport(body) {
      const pid = get().project?.id;
      if (!pid) return;
      try {
        set({ exportJob: await api.createExport(pid, body) });
      } catch (e) {
        const err = toApiRequestError(e);
        if (err.isRevisionConflict) {
          await get().refreshProject();
          await get().refreshAnswer();
          get().toast({ tone: 'warn', message: '答案が更新されていました。', detail: 'もう一度書き出してください。' });
        } else get().fail(err);
      }
    },

    async refreshExport() {
      const { project, exportJob } = get();
      if (!project || !exportJob) return;
      try {
        const job = await api.getExport(project.id, exportJob.id);
        set({ exportJob: job });
        if (job.status === 'succeeded') {
          await get().refreshProject();
          await get().refreshAnswer();
          await get().refreshProjects();
        }
      } catch (e) {
        // サーバーを起動し直すと、途中だった書き出しは無くなる。押し直せる状態に戻す
        if (toApiRequestError(e).status === 404 && get().exportJob?.id === exportJob.id) set({ exportJob: null });
        /* ほかは次の見直しでまた取る */
      }
    },

    async saveSettings(settings) {
      try {
        let saved: Settings;
        for (;;) {
          try {
            saved = await api.putSettings(settings);
            break;
          } catch (e) {
            // 止まっている間は待って、戻ったら送り直す
            if (!toApiRequestError(e).isNetwork || (await probeServer())) throw e;
            await whenServerUp();
          }
        }
        set({ settings: saved, units: {} });
        set({ health: await api.health().catch(() => get().health) });
        get().toast({ tone: 'success', message: '設定を保存しました。' });
        // 姓と返却の形は、開いている答案の「直す所」と紙の赤入れにも出る
        if (get().answerId) void get().refreshAnswer().then(() => get().requestBuild());
        return true;
      } catch (e) {
        get().fail(e);
        return false;
      }
    },

    uploadProject: (body, files) => get().createProject(body, files),
    createIssue: () => createPending(),
    saveText: (patch) => get().setText(patch),
    saveComment: (questionId, patch) => get().setComment(questionId, patch),
    saveGeneralComment: (patch) => get().setOverall(patch),
    exportPdf: (body) => get().startExport(body),
    updateSettings: (settings) => get().saveSettings(settings),
  };
});

/* どの道から設問や答案が替わっても、解答解説を動かす合図を出す */
useStudio.subscribe((s, prev) => {
  if (s.activeQuestionId !== prev.activeQuestionId || s.answerId !== prev.answerId) useStudio.setState({ questionTurn: s.questionTurn + 1 });
});

/* 開いている指摘に文か点がある間は、控えに写す。閉じても、答案を移っても、控えは残る */
useStudio.subscribe((s, prev) => {
  const p = s.pending;
  if (!p || p === prev.pending || !s.project || !s.answerId) return;
  const key = keyOf(s.project.id, s.answerId);
  if (hasContent(p)) {
    // 開いただけでは、書いた順番を変えない
    const old = s.unsavedDrafts[key]?.find((d) => d.id === p.id);
    const body = (d: PendingIssue) => [d.text, d.target, d.kind, d.deduction, d.item_id, d.section_id];
    const at = old && same(body(old), body(p)) ? old.at : s.envelopes[key]?.answer.revision;
    useStudio.setState({ unsavedDrafts: withDraft(s.unsavedDrafts, key, { ...p, at }) });
  }
  else if (s.unsavedDrafts[key]?.some((d) => d.id === p.id)) {
    useStudio.setState({ unsavedDrafts: withoutDraft(s.unsavedDrafts, key, p.id) });
  }
});

/* 枠の外をなぞって「指摘する」を押したあと、何も書かずにやめたら、足した枠も消す */
useStudio.subscribe((s, prev) => {
  const p = prev.pending;
  if (!p?.madeFieldId || s.pending?.id === p.id || !prev.project || !prev.answerId) return;
  const key = keyOf(prev.project.id, prev.answerId);
  const fieldId = p.madeFieldId;
  if (keptFields.has(p.id) || creating.has(p.id)) return;
  if (s.unsavedDrafts[key]?.some((d) => d.id === p.id || d.target.field_id === fieldId)) return;
  if (s.envelopes[key]?.answer.issues.some((i) => i.id === p.id || i.target.field_id === fieldId)) return;
  s.discardField(prev.project.id, prev.answerId, fieldId);
});

useStudio.subscribe((s, prev) => {
  if (s.unsavedDrafts !== prev.unsavedDrafts || s.issueDrafts !== prev.issueDrafts
    // 上の購読が控えを足した後の、最新を書く
    || s.commentDrafts !== prev.commentDrafts || s.overallDrafts !== prev.overallDrafts) saveUnsaved(useStudio.getState());
});

/* 開いている案件の変化（書き出しの印など）を、サイドバー用の控えにも映す */
useStudio.subscribe((s, prev) => {
  const p = s.project;
  if (p && p !== prev.project && s.projectDetails[p.id] !== p) {
    useStudio.setState({ projectDetails: { ...s.projectDetails, [p.id]: p } });
  }
});

export { buildRequester, answerLabel };

/* ---- よく使う購読 ---- */
/** 開いている答案の課題。答案の中身を読み込んでいる間も分かる */
export const openAssignment = (s: Studio) => {
  const answer = s.project?.answers.find((a) => a.id === s.answerId);
  return answer ? s.project?.assignments.find((a) => a.id === answer.assignment_id) : undefined;
};
/** 解答解説を答案の横に出すか。PDF のない課題では、入れる所を開いた時だけ */
export const isReferenceOpen = (s: Studio): boolean => {
  const assignment = openAssignment(s);
  return !!assignment && (assignment.answer_key_pdf ? s.referenceOpen : s.attachOpen);
};

export function useCurrent() {
  const project = useStudio((s) => s.project);
  const answerId = useStudio((s) => s.answerId);
  const env = useStudio((s) => (s.project && s.answerId ? s.envelopes[keyOf(s.project.id, s.answerId)] : undefined));
  const answer: Answer | null = env?.answer ?? null;
  const assignment = assignmentOf(project, answer);
  const key = project && answerId ? keyOf(project.id, answerId) : '';
  return { project, answerId, env: env ?? null, answer, assignment, score: env?.score ?? null, key };
}
