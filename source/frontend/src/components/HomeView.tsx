/** 起動直後の画面。PDF を置く枠が1つ。答案を受け取ったら、同じ列が「課題を作る」画面に変わる */
import { useEffect, useLayoutEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { Loader2, PanelLeft, PanelRight } from 'lucide-react';
import { useStudio } from '../store/studioStore';
import { api, urls } from '../api/client';
import { answerToResume, seenPage } from '../store/resume';
import type { ProjectSummary } from '../types/contract';
import { draftFromSheet, emptyDraft, isUntouched, problemOf, toAssignmentInput, type AssignmentDraft } from '../lib/assignmentDraft';
import { splitPanes } from '../lib/panes';
import { AssignmentForm } from './AssignmentForm';
import { DraftKeyPane } from './ReferencePane';
import { ResizeHandle } from './common/ResizeHandle';
import { AnswerKeyRow, FileRow, PdfSlot, looksLikeAnswerKey, pickPdfs } from './common/PdfSlot';
import { Box, BoxRow, Button, IconButton } from '../ui';
import { shortTime } from '../lib/time';
import { CourseName } from './common/CourseName';

const TOGGLE = 'px-2! text-[12px]! [&>svg]:size-3.5! [&>svg]:stroke-2!';
const toggleClass = (on: boolean) => `${TOGGLE} ${on ? 'bg-(--t3-hover)! text-(--t3-ink)!' : 'text-(--t3-muted-on-gray)! hover:text-(--t3-ink)!'}`;
const MAC = /Mac/.test(navigator.platform);

/** 上の帯（52px）と、その下の中身 */
function Shell({ title, tools, children }: { title?: string; tools?: ReactNode; children: ReactNode }) {
  const sidebarOpen = useStudio((s) => s.sidebarOpen);
  const toggleSidebar = useStudio((s) => s.toggleSidebar);
  return (
    <div className="flex h-full flex-col">
      <header className={`flex h-13 shrink-0 items-center gap-1 pr-3 ${sidebarOpen ? 'pl-5' : 'pl-3'}`}>
        {!sidebarOpen && (
          <IconButton label="一覧を開く" shortcut={MAC ? '⌘B' : 'Ctrl B'} onClick={() => toggleSidebar(true)}><PanelLeft aria-hidden /></IconButton>
        )}
        {title && <h1 className="t3-box-title flex-1">{title}</h1>}
        {tools}
      </header>
      {children}
    </div>
  );
}

/** 答案を受け取る前。題と、PDF を置く枠 */
function Start({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Shell>
      <div className="t3-scroll t3-home-scroll">
        <div className="t3-home-col"><div className="t3-home-start"><h1 className="t3-title">{title}</h1>{children}</div>
          <p className="t3-small t3-muted mt-10 text-center">完全ローカル処理・AI不要・外部送信なし</p></div>
      </div>
    </Shell>
  );
}

/** 課題を作る画面。採点に欠かせないことだけを尋ねる */
function CreateAssignment({ draft, onDraft, files, answerKey, error, reading, onKey, onRemoveAnswers, onCancel }: {
  draft: AssignmentDraft; onDraft: (next: AssignmentDraft) => void;
  files: File[]; answerKey: File | null; error: string; reading: boolean;
  onKey: (list: FileList | null) => void; onRemoveAnswers: () => void; onCancel: () => void;
}) {
  const busy = useStudio((s) => s.busy);
  const problem = problemOf(draft);
  // 配点や採点のしかたを決めながら、横で解答解説を見る
  const [keyOpen, setKeyOpen] = useState(true);
  const [active, setActive] = useState<string | null>(null);
  const share = useStudio((s) => s.layout.referenceShare);
  const setLayout = useStudio((s) => s.setLayout);
  const row = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const el = row.current;
    if (!el) return;
    const measure = () => setWidth(el.clientWidth);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  const panes = splitPanes(width, share, false);

  const start = async (e: FormEvent) => {
    e.preventDefault();
    if (problem || busy) return;
    const s = useStudio.getState();
    const known = new Set(s.projects.map((p) => p.id));
    const assignment = toAssignmentInput(draft);
    const ok = await s.createProject({ name: `${assignment.course} 第${assignment.round}回`, assignments: [assignment] }, files, answerKey);
    // 案件はできたが PDF を渡せなかったとき、押し直しで同じ案件を増やさない
    if (!ok && useStudio.getState().projects.some((p) => !known.has(p.id))) {
      s.toast({ tone: 'warn', message: '案件は作れましたが、PDF を取り込めませんでした。', detail: '左の課題の「…」から「答案を足す」を選んでください。' });
      onCancel();
    }
  };

  return (
    <Shell title="新しい添削" tools={answerKey && (
      <Button size="small" variant="ghost" aria-pressed={keyOpen} className={toggleClass(keyOpen)} onClick={() => setKeyOpen(!keyOpen)}>
        <PanelRight aria-hidden />解答解説
      </Button>
    )}>
      <div ref={row} className="flex min-h-0 flex-1">
      <form className="flex min-w-0 flex-1 flex-col" onSubmit={(e) => void start(e)}>
        <div className="t3-scroll t3-home-scroll">
          <div className="t3-home-col">
            <AssignmentForm draft={draft} onChange={onDraft} onQuestion={setActive} files={
              <>
                <FileRow name={files[0].name} title={files.map((f) => f.name).join('\n')} removeLabel="答案を外す" disabled={!!busy} onRemove={onRemoveAnswers}
                  note={`${files.length > 1 ? `ほか${files.length - 1}件・` : ''}${files.length}人分`} />
                <AnswerKeyRow file={answerKey} disabled={!!busy} onFiles={onKey} onRemove={() => onKey(null)} />
                {error && <BoxRow kind="sub"><span role="alert" className="t3-small t3-warn">{error}</span></BoxRow>}
              </>
            } />
          </div>
        </div>
        {/* 入力が長くなっても、下まで送らずに押せる */}
        <footer className="t3-home-foot">
          <div>
            <span role="status" className="t3-small t3-muted min-w-0 flex-1 truncate">{busy ?? (reading ? '答案から設問を読んでいます…' : problem) ?? ''}</span>
            <Button variant="ghost" disabled={!!busy} onClick={onCancel}>やめる</Button>
            <Button type="submit" variant="primary" disabled={!!problem || !!busy}>
              {busy && <Loader2 aria-hidden className="animate-spin" />}添削を始める
            </Button>
          </div>
        </footer>
      </form>
      {answerKey && keyOpen && width > 0 && (
        <>
          <ResizeHandle axis="x" direction={-1} label="解答解説の幅" value={panes.key} min={panes.min} max={panes.max} reset={panes.half}
            onChange={(v) => setLayout({ referenceShare: v === panes.half ? 0.5 : v / panes.both })} />
          <aside aria-label="解答解説" className="flex shrink-0 flex-col" style={{ width: panes.key }}>
            <DraftKeyPane file={answerKey} active={active} ids={draft.questions.map((q) => q.id.trim()).filter(Boolean)} />
          </aside>
        </>
      )}
      </div>
    </Shell>
  );
}

/** 途中の課題1つ。最後に見ていたページを、そのまま小さく見せる */
function ResumeCard({ project: p }: { project: ProjectSummary }) {
  const resume = useStudio((s) => s.resumeProject);
  const [page, setPage] = useState<string | null>(null);
  useEffect(() => {
    let alive = true;
    api.getProject(p.id).then((project) => {
      const a = project.answers.find((x) => x.id === answerToResume(p.id, project.answers));
      if (alive && a) setPage(urls.page(p.id, a.id, Math.min(seenPage(p.id, a.id) ?? 1, a.page_count), 72, a.normalized_sha256));
    }).catch(() => undefined); // 絵が出ないだけなので知らせない
    return () => { alive = false; };
  }, [p.id, p.updated_at]);
  return (
    <button type="button" className="t3-resume" onClick={() => void resume(p.id)}>
      <CourseName name={p.name} className="font-medium" />
      <span className="t3-small t3-muted t3-num">{shortTime(new Date(p.updated_at))}・{p.answer_count}件中{p.exported_count}件 書き出し済み</span>
      <span className="t3-resume-page">{page && <img src={page} alt="" loading="lazy" draggable={false} />}</span>
    </button>
  );
}

/** 途中の課題。押すと、最後に見ていた答案の同じページが開く */
function Resume() {
  const projects = useStudio((s) => s.projects);
  const going = projects.filter((p) => !p.completed && p.answer_count > 0).slice(0, 4);
  if (!going.length) return null;
  return (
    <section className="mt-10">
      <h2 className="t3-small t3-muted m-0 pb-2.5 font-medium">続きから</h2>
      <div className="t3-resumes">{going.map((p) => <ResumeCard key={p.id} project={p} />)}</div>
    </section>
  );
}

export function HomeView() {
  const booted = useStudio((s) => s.booted);
  const offline = useStudio((s) => s.offline);
  const init = useStudio((s) => s.init);
  const samples = useStudio((s) => s.samples);
  const importSample = useStudio((s) => s.importSample);
  const busy = useStudio((s) => s.busy);
  const modalOpen = useStudio((s) => s.modal !== null);
  const [files, setFiles] = useState<File[]>([]);
  const [answerKey, setAnswerKey] = useState<File | null>(null);
  // 答案を外して選び直しても、書いた物が残るように、ここで持つ
  const [draft, setDraft] = useState(emptyDraft);
  const [over, setOver] = useState(false);
  const [error, setError] = useState('');
  const receiving = booted && !offline && !busy && !modalOpen;

  /** 受け取った PDF だけを返す。だめな物があれば知らせる */
  const take = (list: FileList) => {
    const { pdfs, rejected } = pickPdfs(list);
    setOver(false);
    setError(rejected && !pdfs.length ? 'PDF（1つ50MBまで）を選んでください' : '');
    if (rejected && pdfs.length) useStudio.getState().toast({ tone: 'warn', message: `${rejected}件は取り込めません。`, detail: 'PDF（1つ50MBまで）だけを受け取りました。' });
    return pdfs;
  };
  const acceptKey = (list: FileList | null) => {
    if (!list) {
      setAnswerKey(null);
      setError('');
      return;
    }
    const pdfs = take(list);
    if (pdfs.length) setAnswerKey(pdfs[0]);
  };
  /** 名前に「解説」があれば解答解説、ほかは答案。全部に「解説」が付く時は、課題の名前とみて答案にする */
  const acceptAnywhere = (list: FileList) => {
    const pdfs = take(list);
    const keys = pdfs.filter((f) => looksLikeAnswerKey(f.name));
    if (keys.length > 1 && keys.length === pdfs.length) {
      setFiles(pdfs);
      return;
    }
    const answers = pdfs.filter((f) => !looksLikeAnswerKey(f.name));
    if (keys.length) setAnswerKey(keys[0]);
    if (answers.length) setFiles(answers);
    if (keys.length > 1) useStudio.getState().toast({ tone: 'warn', message: '解答解説は1つだけ受け取りました。', detail: keys[0].name });
  };
  // 答案を受け取ったら、講座名・設問番号・配点を用紙から読んで入れておく。人が書き始めていたら、上書きしない
  const [reading, setReading] = useState(false);
  const sheet = files[0];
  useEffect(() => {
    if (!sheet) return;
    let alive = true;
    setReading(true);
    api.readSheet(sheet)
      .then((got) => { if (alive && got.questions.length) setDraft((d) => (isUntouched(d) ? draftFromSheet(got) : d)); })
      .catch(() => undefined) // 読めなければ、手で入れる
      .finally(() => { if (alive) setReading(false); });
    return () => { alive = false; setReading(false); };
  }, [sheet]);
  const cancel = () => {
    setFiles([]);
    setAnswerKey(null);
    setDraft(emptyDraft());
    setError('');
  };

  // 狙いを付けなくて済むよう、窓のどこに落としても受け取る
  const acceptRef = useRef(acceptAnywhere);
  acceptRef.current = acceptAnywhere;
  useEffect(() => {
    if (!receiving) { setOver(false); return; }
    const hasFiles = (e: DragEvent) => !!e.dataTransfer?.types.includes('Files');
    const onOver = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      // App の落下よけが先に 'none' を立てるので、受け取ると言い直す（言わないと drop が来ない）
      e.dataTransfer!.dropEffect = 'copy';
      setOver(true);
    };
    const onLeave = (e: DragEvent) => { if (!e.relatedTarget) setOver(false); };
    const onDrop = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      setOver(false);
      acceptRef.current(e.dataTransfer!.files);
    };
    window.addEventListener('dragover', onOver);
    window.addEventListener('dragleave', onLeave);
    window.addEventListener('drop', onDrop);
    return () => {
      window.removeEventListener('dragover', onOver);
      window.removeEventListener('dragleave', onLeave);
      window.removeEventListener('drop', onDrop);
    };
  }, [receiving]);

  if (offline) {
    return (
      <Start title="つながりませんでした">
        <p className="t3-muted">{offline.error.message} {offline.error.fix}</p>
        <Button className="mt-4" onClick={() => void init()}>もう一度つなぐ</Button>
      </Start>
    );
  }

  if (files.length) {
    return (
      <CreateAssignment draft={draft} onDraft={setDraft} files={files} answerKey={answerKey} error={error} reading={reading}
        onKey={acceptKey} onRemoveAnswers={() => { setFiles([]); setError(''); }} onCancel={cancel} />
    );
  }

  return (
    <Start title="新しい添削">
      <PdfSlot label="PDF をここに置く" hint="答案と解答解説を一緒に置けます。押して選ぶこともできます" multiple
        disabled={!booted || !!busy} over={over} onFiles={acceptAnywhere} />
      <p role="status" className={error ? 't3-small t3-warn mt-2' : undefined}>{error}</p>
      {answerKey && (
        <Box className="mt-3">
          <FileRow name={answerKey.name} note="解答解説" disabled={!!busy} onRemove={() => acceptKey(null)}>
            <Button size="small" variant="ghost" disabled={!!busy} onClick={() => { setFiles([answerKey]); setAnswerKey(null); }}>答案にする</Button>
          </FileRow>
        </Box>
      )}
      <Resume />
      {samples.length > 0 && (
        <Button size="small" variant="ghost" disabled={!!busy} className="mt-3 -ml-[11px]" onClick={() => void importSample(samples[0].id)}>
          {busy ? <><Loader2 aria-hidden className="animate-spin" />{busy}</> : 'サンプル答案で操作を体験してみる'}
        </Button>
      )}
    </Start>
  );
}
