import type { Ink } from '../lib/ink';
import type {
  AnswerEnvelope, AnswerPatch, Answer, ApiError, ApplyTemplateRequest, AssignmentInput, Build, BuildState,
  CommentsPut, CorrectPut, DetectRequest, ExportJob, ExportRequest, Health, IssueCreate, IssuePatch, Job,
  JudgementsPut, LayoutConfirm, LayoutPatch, Nudge, OverallComment, OverallMeasure, PageUnits, Project,
  ProjectCreate, ProjectSummary, SampleImportRequest, SampleInfo, Score, Settings, SheetTemplate,
  SnapAdjustRequest, SnapLettersRequest, SnapRequest, SnapResponse, Target, TemplateCreate, TemplateUpdate, TranscriptInput, SheetReading, ReadLine,
} from '../types/contract';

export const API_BASE = '/api/v1';

/** すべての失敗はこの形にそろえる。status 0 は通信そのものの失敗。 */
export class ApiRequestError extends Error {
  readonly status: number;
  readonly error: ApiError;

  constructor(status: number, error: ApiError) {
    super(error.message);
    this.name = 'ApiRequestError';
    this.status = status;
    this.error = error;
  }

  get isNetwork(): boolean {
    return this.status === 0 || this.status === 502 || this.status === 503 || this.status === 504;
  }

  get isRevisionConflict(): boolean {
    return this.status === 409 && this.error.code === 'REVISION_CONFLICT';
  }
}

export function toApiRequestError(e: unknown): ApiRequestError {
  if (e instanceof ApiRequestError) return e;
  return new ApiRequestError(-1, {
    code: 'CLIENT_ERROR',
    message: '画面の処理で問題が起きました。',
    fix: 'ページを読み込み直してください。',
    where: null,
    current_revision: null,
  });
}

interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  json?: unknown;
  form?: FormData;
  revision?: number;
  signal?: AbortSignal;
}

/** 保存した物を変えない要求（読み取り・語合わせ・組版）。途中で閉じても、何も失わない */
const KEEPS = /\/(read-sheet|check-pdf|answer-key-drafts|snap|adjust|letters|measure|builds|exports)(\?|$)/;
let writing = 0;
/** 返事を待っている、保存した物を変える要求の数 */
export const writingCount = () => writing;

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  if ((options.method ?? 'GET') === 'GET' || KEEPS.test(path)) return send<T>(path, options);
  writing++;
  try {
    return await send<T>(path, options);
  } finally {
    writing--;
  }
}

async function send<T>(path: string, options: RequestOptions): Promise<T> {
  const method = options.method ?? 'GET';
  const headers: Record<string, string> = {};
  if (method !== 'GET') headers['X-Tensaku-Client'] = 'studio';
  if (options.revision !== undefined) headers['If-Match'] = `"${options.revision}"`;
  let body: BodyInit | undefined;
  if (options.form) body = options.form;
  else if (options.json !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(options.json);
  }

  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, { method, headers, body, signal: options.signal });
  } catch (e) {
    if ((e as Error)?.name === 'AbortError') throw e;
    throw new ApiRequestError(0, {
      code: 'NETWORK',
      message: 'サーバーにつながりません。',
      fix: 'Tensaku Studio のサーバーが動いているか確かめてください。入力は残しています。',
      where: null,
      current_revision: null,
    });
  }

  if (!res.ok) {
    let error: ApiError | null = null;
    try {
      const data = await res.json();
      if (data && typeof data.code === 'string') error = data as ApiError;
    } catch {
      error = null;
    }
    throw new ApiRequestError(res.status, error ?? {
      code: `HTTP_${res.status}`,
      message: res.status >= 500 ? 'サーバーで問題が起きました。' : '操作を受け付けられませんでした。',
      fix: 'しばらくしてから、もう一度試してください。',
      where: null,
      current_revision: null,
    });
  }

  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

const enc = encodeURIComponent;
const project = (pid: string) => `/projects/${enc(pid)}`;
const answer = (pid: string, aid: string) => `${project(pid)}/answers/${enc(aid)}`;

export const api = {
  // ---- 全体 ----
  health: () => request<Health>('/health'),
  getSettings: () => request<Settings>('/settings'),
  putSettings: (s: Settings) => request<Settings>('/settings', { method: 'PUT', json: s }),

  // ---- 案件・課題 ----
  listProjects: () => request<ProjectSummary[]>('/projects'),
  createProject: (body: ProjectCreate) => request<Project>('/projects', { method: 'POST', json: body }),
  getProject: (pid: string) => request<Project>(project(pid)),
  renameProject: (pid: string, revision: number, name: string) =>
    request<Project>(project(pid), { method: 'PATCH', revision, json: { name } }),
  setCompleted: (pid: string, completed: boolean) => request<Project>(`${project(pid)}/completed`, { method: 'PUT', json: { completed } }),
  deleteProject: (pid: string) => request<void>(`${project(pid)}?confirm=true`, { method: 'DELETE' }),
  addAssignment: (pid: string, revision: number, body: AssignmentInput) =>
    request<Project>(`${project(pid)}/assignments`, { method: 'POST', revision, json: body }),
  updateAssignment: (pid: string, asid: string, revision: number, body: AssignmentInput) =>
    request<Project>(`${project(pid)}/assignments/${enc(asid)}`, { method: 'PUT', revision, json: body }),
  uploadAnswerKey: (pid: string, asid: string, revision: number, file: File) => {
    const form = new FormData();
    form.append('file', file);
    return request<Project>(`${project(pid)}/assignments/${enc(asid)}/answer-key-pdf`, { method: 'POST', revision, form });
  },

  /** 課題を作る前に、答案の用紙から講座名・設問番号・配点を読む。何も保存されない */
  readSheet: (file: File, ticket: string) => {
    const form = new FormData();
    form.append('file', file);
    return request<SheetReading>(`/read-sheet?ticket=${encodeURIComponent(ticket)}`, { method: 'POST', form });
  },

  /** 用紙の読み取りの進み。数えられない時は null */
  readSheetProgress: (ticket: string) => request<{ done: number | null; total: number | null }>(`/read-sheet/progress?ticket=${encodeURIComponent(ticket)}`),

  /** 受け取れる PDF か。だめなら、理由を投げる。受け取れるなら、答案か解答解説か */
  checkPdf: (file: File, answerSheet: boolean) => {
    const form = new FormData();
    form.append('file', file);
    return request<{ kind: 'answer' | 'scan' | 'answer_key' | 'unsure' }>(`/check-pdf?answer_sheet=${answerSheet}`, { method: 'POST', form });
  },

  /** 課題を作っている間だけ、解答解説を横に出すために預ける。案件には入らない */
  draftKey: (file: File) => {
    const form = new FormData();
    form.append('file', file);
    return request<{ id: string; page_count: number }>('/answer-key-drafts', { method: 'POST', form });
  },

  // ---- 答案 ----
  uploadAnswers: (pid: string, assignmentId: string, files: File[]) => {
    const form = new FormData();
    form.append('assignment_id', assignmentId);
    for (const f of files) form.append('files', f);
    return request<Answer[]>(`${project(pid)}/answers`, { method: 'POST', form });
  },
  getAnswer: (pid: string, aid: string) => request<AnswerEnvelope>(answer(pid, aid)),
  patchAnswer: (pid: string, aid: string, revision: number, body: AnswerPatch) =>
    request<AnswerEnvelope>(answer(pid, aid), { method: 'PATCH', revision, json: body }),
  deleteAnswer: (pid: string, aid: string, revision: number) =>
    request<void>(answer(pid, aid), { method: 'DELETE', revision }),
  undo: (pid: string, aid: string, revision: number) =>
    request<AnswerEnvelope>(`${answer(pid, aid)}/undo`, { method: 'POST', revision }),
  redo: (pid: string, aid: string, revision: number) =>
    request<AnswerEnvelope>(`${answer(pid, aid)}/redo`, { method: 'POST', revision }),

  // ---- サンプル ----
  listSamples: () => request<SampleInfo[]>('/samples'),
  importSample: (sampleId: string, body: SampleImportRequest) =>
    request<Project>(`/samples/${enc(sampleId)}/import`, { method: 'POST', json: body }),

  // ---- 枠・行・用紙の型 ----
  detectLayout: (pid: string, aid: string, revision: number, body: DetectRequest) =>
    request<Job>(`${answer(pid, aid)}/layout/detect`, { method: 'POST', revision, json: body }),
  patchLayout: (pid: string, aid: string, revision: number, body: LayoutPatch) =>
    request<AnswerEnvelope>(`${answer(pid, aid)}/layout`, { method: 'PATCH', revision, json: body }),
  confirmLayout: (pid: string, aid: string, revision: number, body: LayoutConfirm) =>
    request<AnswerEnvelope>(`${answer(pid, aid)}/layout/confirm`, { method: 'POST', revision, json: body }),
  discardField: (pid: string, aid: string, revision: number, body: { field_id: string }) =>
    request<AnswerEnvelope>(`${answer(pid, aid)}/layout/discard-field`, { method: 'POST', revision, json: body }),
  putTranscript: (pid: string, aid: string, revision: number, body: TranscriptInput) =>
    request<AnswerEnvelope>(`${answer(pid, aid)}/transcript`, { method: 'PUT', revision, json: body }),
  applyTemplate: (pid: string, aid: string, revision: number, body: ApplyTemplateRequest) =>
    request<Job>(`${answer(pid, aid)}/layout/apply-template`, { method: 'POST', revision, json: body }),
  listTemplates: () => request<SheetTemplate[]>('/templates'),
  createTemplate: (body: TemplateCreate) => request<SheetTemplate>('/templates', { method: 'POST', json: body }),
  updateTemplate: (tid: string, body: TemplateUpdate) =>
    request<SheetTemplate>(`/templates/${enc(tid)}/update`, { method: 'POST', json: body }),
  deleteTemplate: (tid: string) => request<void>(`/templates/${enc(tid)}`, { method: 'DELETE' }),
  getJob: (pid: string, jobId: string) => request<Job>(`${project(pid)}/jobs/${enc(jobId)}`),

  // ---- スナップ・指摘・採点・文 ----
  getUnits: (pid: string, aid: string, page: number) =>
    request<PageUnits>(`${answer(pid, aid)}/units?page=${page}`),
  readQuestion: (pid: string, aid: string, questionId: string) =>
    request<ReadLine[]>(`${answer(pid, aid)}/reading?question_id=${enc(questionId)}`),
  snap: (pid: string, aid: string, body: SnapRequest, signal?: AbortSignal) =>
    request<SnapResponse>(`${answer(pid, aid)}/snap`, { method: 'POST', json: body, signal }),
  snapAdjust: (pid: string, aid: string, body: SnapAdjustRequest) =>
    request<SnapResponse>(`${answer(pid, aid)}/snap/adjust`, { method: 'POST', json: body }),
  snapLetters: (pid: string, aid: string, body: SnapLettersRequest) =>
    request<Target>(`${answer(pid, aid)}/snap/letters`, { method: 'POST', json: body }),
  createIssue: (pid: string, aid: string, revision: number, body: IssueCreate) =>
    request<AnswerEnvelope>(`${answer(pid, aid)}/issues`, { method: 'POST', revision, json: body }),
  patchIssue: (pid: string, aid: string, revision: number, iid: string, body: IssuePatch) =>
    request<AnswerEnvelope>(`${answer(pid, aid)}/issues/${enc(iid)}`, { method: 'PATCH', revision, json: body }),
  deleteIssue: (pid: string, aid: string, revision: number, iid: string) =>
    request<AnswerEnvelope>(`${answer(pid, aid)}/issues/${enc(iid)}`, { method: 'DELETE', revision }),
  putJudgements: (pid: string, aid: string, revision: number, body: JudgementsPut) =>
    request<AnswerEnvelope>(`${answer(pid, aid)}/judgements`, { method: 'PUT', revision, json: body }),
  putCorrect: (pid: string, aid: string, revision: number, body: CorrectPut) =>
    request<AnswerEnvelope>(`${answer(pid, aid)}/correct`, { method: 'PUT', revision, json: body }),
  putComments: (pid: string, aid: string, revision: number, body: CommentsPut) =>
    request<AnswerEnvelope>(`${answer(pid, aid)}/comments`, { method: 'PUT', revision, json: body }),
  putOverall: (pid: string, aid: string, revision: number, body: OverallComment) =>
    request<AnswerEnvelope>(`${answer(pid, aid)}/overall`, { method: 'PUT', revision, json: body }),
  putNudge: (pid: string, aid: string, revision: number, body: Nudge) =>
    request<AnswerEnvelope>(`${answer(pid, aid)}/nudge`, { method: 'PUT', revision, json: body }),
  measureOverall: (pid: string, aid: string, body: OverallComment) =>
    request<OverallMeasure>(`${answer(pid, aid)}/overall/measure`, { method: 'POST', json: body }),
  getScore: (pid: string, aid: string) => request<Score>(`${answer(pid, aid)}/score`),

  answerKeyPlaces: (pid: string, asid: string) =>
    request<Record<string, { page: number; y: number; basis: { page: number; y: number } | null }>>(`${project(pid)}/assignments/${enc(asid)}/answer-key-places`),

  // ---- 本組版・書き出し ----
  requestBuild: (pid: string, aid: string) => request<Build>(`${answer(pid, aid)}/builds`, { method: 'POST' }),
  latestBuild: (pid: string, aid: string) => request<BuildState>(`${answer(pid, aid)}/builds/latest`),
  getBuild: (pid: string, aid: string, bid: string) => request<Build>(`${answer(pid, aid)}/builds/${enc(bid)}`),
  buildInk: (pid: string, aid: string, bid: string) => request<Ink>(`${answer(pid, aid)}/builds/${enc(bid)}/ink`),
  createExport: (pid: string, body: ExportRequest) =>
    request<ExportJob>(`${project(pid)}/exports`, { method: 'POST', json: body }),
  getExport: (pid: string, eid: string) => request<ExportJob>(`${project(pid)}/exports/${enc(eid)}`),
};

/** <img> や <a> にそのまま渡す URL */
export const urls = {
  page: (pid: string, aid: string, n: number, dpi: 72 | 144 | 200, version: string) =>
    `${API_BASE}${answer(pid, aid)}/pages/${n}.png?dpi=${dpi}&v=${enc(version.slice(0, 12))}`,
  returnPdf: (pid: string, aid: string, bid: string) =>
    `${API_BASE}${answer(pid, aid)}/builds/${enc(bid)}/return.pdf`,
  buildPage: (pid: string, aid: string, bid: string, n: number, dpi: 72 | 144 | 200) =>
    `${API_BASE}${answer(pid, aid)}/builds/${enc(bid)}/pages/${n}.png?dpi=${dpi}`,
  exportDownload: (pid: string, eid: string) => `${API_BASE}${project(pid)}/exports/${enc(eid)}/download`,
  events: (pid: string) => `${API_BASE}${project(pid)}/events`,
  draftKeyPage: (key: string, n: number, dpi: 72 | 144 | 200) => `${API_BASE}/answer-key-drafts/${enc(key)}/pages/${n}?dpi=${dpi}`,
  answerKeyPage: (pid: string, asid: string, n: number, dpi: 72 | 144 | 200, version: string) =>
    `${API_BASE}${project(pid)}/assignments/${enc(asid)}/answer-key-pages/${n}?dpi=${dpi}&v=${enc(version)}`,
};

/**
 * 本組版の依頼を間引く。最後の保存から delay ミリ秒だけ待って1回送る。
 * 同じ鍵で呼び直すと前の予約は取り消す。書き続けて予約が延び続けても、初めの予約から limit ミリ秒で送る。
 */
export function createBuildRequester(delay = 1500, limit = 2500) {
  const timers = new Map<string, number>();
  const since = new Map<string, number>();
  return {
    schedule(key: string, run: () => void, wait = delay) {
      this.cancel(key);
      const first = since.get(key) ?? Date.now();
      since.set(key, first);
      timers.set(key, window.setTimeout(() => {
        timers.delete(key);
        since.delete(key);
        run();
      }, Math.min(wait, Math.max(0, first + limit - Date.now()))));
    },
    cancel(key: string) {
      const t = timers.get(key);
      if (t !== undefined) window.clearTimeout(t);
      timers.delete(key);
    },
  };
}
