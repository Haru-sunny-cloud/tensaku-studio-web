/** 起動直後の画面。PDF を置く枠が1つ。答案を受け取ったら、同じ列が「課題を作る」画面に変わる */
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { Loader2, PanelLeft, PanelRight } from 'lucide-react';
import { useStudio } from '../store/studioStore';
import { api, urls } from '../api/client';
import { answerToResume, seenPage } from '../store/resume';
import type { ProjectSummary } from '../types/contract';
import { emptyDraft, fillFromSheet, openFor, problemOf, toAssignmentInput, type AssignmentDraft } from '../lib/assignmentDraft';
import { uuid } from '../lib/labels';
import { useLate } from '../lib/late';
import { useAskOnLeave } from '../lib/leaving';
import { splitPanes } from '../lib/panes';
import { AssignmentForm } from './AssignmentForm';
import { DraftKeyPane } from './ReferencePane';
import { ResizeHandle } from './common/ResizeHandle';
import { AnswerKeyRow, FileRow, PdfSlot, pickPdfs } from './common/PdfSlot';
import { Box, BoxRow, Button, IconButton, Notice, Segmented, cx } from '../ui';
import { courseTitle, useSameCourse } from '../lib/sameCourse';
import { useReadable, type Checked } from '../lib/readablePdf';
import { useReceivedPdfs, type ReceivedPdfs } from '../lib/receivedPdfs';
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

/** リンク版の保存の場所と、消えうること（Safari は、7日間開かないサイトの保存を消す） */
const KEPT_HERE = 'このブラウザの中だけに保存します。Safari では7日開かないと消えることがあります。終わった物は書き出してください。';

/** 答案を受け取る前。題と、PDF を置く枠 */
function Start({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Shell>
      <div className="t3-scroll t3-home-scroll">
        <div className="t3-home-col"><div className="t3-home-start"><h1 className="t3-title">{title}</h1>{children}</div>
          <p className="t3-small t3-muted mt-10 text-center">{import.meta.env.VITE_WEB ? KEPT_HERE : '完全ローカル処理・AI不要・外部送信なし'}</p></div>
      </div>
    </Shell>
  );
}

/** 受け取れなかった PDF と、その理由 */
const Unreadable = ({ list }: { list: Checked['bad'] }) => (
  <>{list.map(({ file, why }) => <BoxRow key={file.name} kind="sub"><span role="alert" className="t3-small t3-warn">{file.name}: {why}</span></BoxRow>)}</>
);

/** 課題を作る画面。採点に欠かせないことだけを尋ねる */
function CreateAssignment({ draft, onDraft, pdfs, error, reading, share: readShare, missed, checked, onKey, onCancel }: {
  draft: AssignmentDraft; onDraft: (next: AssignmentDraft) => void;
  pdfs: ReceivedPdfs; error: string; reading: boolean; share: number | null; missed: boolean; checked: Checked | null;
  onKey: (list: FileList) => void; onCancel: () => void;
}) {
  const { answers: files, answerKey } = pdfs;
  const busy = useStudio((s) => s.busy);
  const noAnswers = !!checked && !checked.good.length;
  const keyFiles = useMemo(() => (answerKey ? [answerKey] : []), [answerKey]);
  const badKey = useReadable(keyFiles, false)?.bad ?? [];
  const taken = checked?.good.length ?? files.length;
  const open = openFor(draft);
  /** 仮の「第1回」のまま、読み終わる前に始めない */
  const unread = reading && open.round;
  const readingLate = useLate(reading);
  const projects = useStudio((s) => s.projects);
  const same = useSameCourse(projects, draft.course, draft.round, !unread && !busy);
  const [apart, setApart] = useState(false);
  /** 今ある講座に足す。設問と配点は、その講座の物を使う */
  const joined = same && !apart ? same : null;
  const problem = pdfs.sorting ? '' : noAnswers ? '読める答案の PDF を入れてください。' : joined ? null : problemOf(draft);
  // 配点や採点のしかたを決めながら、横で解答解説を見る
  const [keyOpen, setKeyOpen] = useState(true);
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
    if (problem !== null || busy || unread) return;
    const s = useStudio.getState();
    if (joined) {
      await s.openProject(joined.project.id);
      if (useStudio.getState().project?.id === joined.project.id) await s.addAnswers(joined.assignment.id, checked?.good ?? files, badKey.length ? null : answerKey);
      return;
    }
    const known = new Set(s.projects.map((p) => p.id));
    const assignment = toAssignmentInput(draft);
    const ok = await s.createProject({ name: courseTitle(assignment.course, assignment.round), assignments: [assignment] }, checked?.good ?? files, badKey.length ? null : answerKey);
    // 案件はできたが PDF を渡せなかったとき、押し直しで同じ案件を増やさない
    if (!ok && useStudio.getState().projects.some((p) => !known.has(p.id))) {
      s.toast({ tone: 'warn', message: '講座は作れましたが、PDF を取り込めませんでした。', detail: '左の講座を開いて、「答案を足す」を押してください。' });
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
            <AssignmentForm draft={draft} onChange={onDraft} missed={missed && open.questions} guessed={!missed && !reading} reading={reading ? { ...open, late: readingLate } : undefined}
              joined={!!joined} place={same && (
                <BoxRow>
                  <span className="t3-box-key">入れ先</span>
                  <Segmented label="入れ先" value={joined ? 'join' : 'apart'} onChange={(v) => setApart(v === 'apart')}
                    options={[{ value: 'join', label: '今ある講座に足す' }, { value: 'apart', label: '別に作る' }]} />
                  <span className="t3-small t3-muted t3-num">答案 {same.project.answers.length}件</span>
                </BoxRow>
              )} files={
              <>
                {files.length > 1 && <FileRow name="答案" note={`${taken}人分`} removeLabel="答案を外す" disabled={!!busy} waiting={!!busy} onRemove={() => pdfs.remove(files)} />}
                <div className={files.length > 1 ? 't3-files' : undefined}>
                  {files.map((f, i) => (
                    <FileRow key={`${f.name}-${i}`} name={f.name} note={files.length === 1 && taken ? '1人分' : undefined} unsure={pdfs.isUnsure(f)}
                      removeLabel={files.length === 1 ? '答案を外す' : undefined} disabled={!!busy} waiting={!!busy && files.length === 1}
                      onTurn={() => pdfs.turn(f)} onRemove={() => pdfs.remove([f])} />
                  ))}
                </div>
                <Unreadable list={checked?.bad ?? []} />
                <AnswerKeyRow file={answerKey} disabled={!!busy} waiting={!!busy} onFiles={onKey}
                  unsure={!!answerKey && pdfs.isUnsure(answerKey)} onTurn={() => answerKey && pdfs.turn(answerKey)} onRemove={() => answerKey && pdfs.remove([answerKey])}
                  hint={joined?.assignment.answer_key_pdf ? '登録済み（置くと差し替えます）' : undefined} />
                <Unreadable list={badKey} />
                {error && <BoxRow kind="sub"><span role="alert" className="t3-small t3-warn">{error}</span></BoxRow>}
              </>
            } />
          </div>
        </div>
        {/* 入力が長くなっても、下まで送らずに押せる */}
        <footer className="t3-home-foot">
          <div>
            <span role="status" className="t3-small t3-muted min-w-0 flex-1 truncate">{busy ?? (reading ? `答案から設問を読んでいます…${readShare === null ? '' : ` ${Math.floor(readShare * 100)}%`}` : problem) ?? ''}</span>
            <Button variant="ghost" disabled={!!busy} onClick={onCancel}>やめる</Button>
            <Button type="submit" variant="primary" disabled={problem !== null || !!busy || unread}>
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
            <DraftKeyPane file={answerKey} />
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
  const [seen, setSeen] = useState(false);
  const waiting = useLate(!seen);
  useEffect(() => {
    let alive = true;
    api.getProject(p.id).then((project) => {
      const a = project.answers.find((x) => x.id === answerToResume(p.id, project.answers));
      if (alive && a) setPage(urls.page(p.id, a.id, Math.min(seenPage(p.id, a.id) ?? 1, a.page_count), 72, a.normalized_sha256));
      else if (alive) setSeen(true);
    }).catch(() => { if (alive) setSeen(true); }); // 絵が出ないだけなので知らせない
    return () => { alive = false; };
  }, [p.id, p.updated_at]);
  return (
    <button type="button" className="t3-resume" onClick={() => void resume(p.id)}>
      <CourseName name={p.name} className="font-medium" />
      <span className="t3-small t3-muted t3-num">{shortTime(new Date(p.updated_at))}・{p.answer_count}件中{p.exported_count}件 書き出し済み</span>
      <span className={cx('t3-resume-page t3-on-paper', waiting && 't3-reading')}>{page && <img src={page} alt="" loading="lazy" draggable={false} onLoad={() => setSeen(true)} onError={() => setSeen(true)} />}</span>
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

const keyLeft = (kept: File) => useStudio.getState().toast({ tone: 'warn', message: '解答解説は1つだけ受け取りました。', detail: kept.name });

export function HomeView() {
  const booted = useStudio((s) => s.booted);
  const offline = useStudio((s) => s.offline);
  const unreadable = useStudio((s) => s.health?.unreadable ?? 0);
  const init = useStudio((s) => s.init);
  const samples = useStudio((s) => s.samples);
  const importSample = useStudio((s) => s.importSample);
  const busy = useStudio((s) => s.busy);
  const modalOpen = useStudio((s) => s.modal !== null);
  const pdfs = useReceivedPdfs(keyLeft);
  const { answers: files, answerKey } = pdfs;
  const sorting = useLate(pdfs.sorting);
  // 答案を外して選び直しても、書いた物が残るように、ここで持つ
  const [draft, setDraft] = useState(emptyDraft);
  const [over, setOver] = useState(false);
  const [error, setError] = useState('');
  useAskOnLeave(files.length > 0);
  const receiving = booted && !offline && !busy && !modalOpen;

  /** 受け取った PDF だけを返す。だめな物があれば知らせる */
  const take = (list: FileList) => {
    const { pdfs: good, rejected } = pickPdfs(list);
    setOver(false);
    setError(rejected && !good.length ? 'PDF（1つ50MBまで）を選んでください' : '');
    if (rejected && good.length) useStudio.getState().toast({ tone: 'warn', message: `${rejected}件は取り込めません。`, detail: 'PDF（1つ50MBまで）だけを受け取りました。' });
    return good;
  };
  const acceptKey = (list: FileList) => pdfs.add(take(list).slice(0, 1), 'key');
  const acceptAnywhere = (list: FileList) => pdfs.add(take(list));
  // 答案を受け取ったら、講座名・設問番号・配点を用紙から読んで入れておく。人が書いた所は、上書きしない
  const checked = useReadable(files);
  const lastSheet = useRef<File>(undefined);
  // 答案を足して確かめ直している間も、読んでいる用紙はそのまま
  const sheet = checked ? checked.good[0] : files.find((f) => f === lastSheet.current);
  lastSheet.current = sheet;
  const nextSheet = useRef<File>(undefined);
  nextSheet.current = checked?.good[1];
  const doubt = useRef(pdfs.doubt);
  doubt.current = pdfs.doubt;
  /** 読み終えた用紙。読み取れなければ missed */
  const [read, setRead] = useState<{ sheet: File; missed: boolean } | null>(null);
  const [progress, setProgress] = useState<{ sheet: File; share: number } | null>(null);
  const reading = !!files.length && (!checked || (!!sheet && read?.sheet !== sheet));
  useEffect(() => {
    if (!sheet) return;
    let alive = true;
    const ticket = uuid();
    const asking = window.setInterval(() => void api.readSheetProgress(ticket)
      .then(({ done, total }) => { if (alive && done !== null && total) setProgress({ sheet, share: done / total }); })
      .catch(() => undefined), 700);        // 進みが出ないだけなので知らせない
    api.readSheet(sheet, ticket).then(async (got) => {
      // 1つ目から読めない時は、答案でない物が先に来たのかもしれない。次の1つで読めたら、1つ目を確かめてもらう
      const next = got.questions.length ? undefined : nextSheet.current;
      if (next && alive) {
        const other = await api.readSheet(next, ticket);
        if (alive && other.questions.length) {
          got = other;
          doubt.current(sheet);
        }
      }
      if (!alive) return;
      if (got.questions.length) setDraft((d) => fillFromSheet(d, got));
      setRead({ sheet, missed: !got.questions.length });
    }).catch(() => { if (alive) setRead({ sheet, missed: true }); })
      .finally(() => window.clearInterval(asking));
    return () => { alive = false; window.clearInterval(asking); };
  }, [sheet]);
  const cancel = () => {
    pdfs.clear();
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
      <CreateAssignment draft={draft} onDraft={setDraft} pdfs={pdfs} error={error} reading={reading} share={progress && progress.sheet === sheet ? progress.share : null} missed={!reading && !!read?.missed} checked={checked}
        onKey={acceptKey} onCancel={cancel} />
    );
  }

  return (
    <Start title="新しい添削">
      <PdfSlot label={sorting ? '取り込み中…' : 'PDF をここに置く'} hint="答案と解答解説を一緒に置けます。押して選ぶこともできます" multiple
        disabled={!booted || !!busy} over={over} onFiles={acceptAnywhere} />
      <p role="status" className={error ? 't3-small t3-warn mt-2' : undefined}>{error}</p>
      {answerKey && (
        <Box className="mt-3">
          <FileRow name={answerKey.name} note="解答解説" disabled={!!busy} onRemove={() => pdfs.remove([answerKey])}>
            <Button size="small" variant="ghost" disabled={!!busy} onClick={() => pdfs.turn(answerKey)}>答案にする</Button>
          </FileRow>
        </Box>
      )}
      {unreadable > 0 && <Notice className="mt-6">開けない講座が{unreadable}つあります。消えてはいません。ページを読み込み直してください。</Notice>}
      <Resume />
      {samples.length > 0 && (
        <Button size="small" variant="ghost" disabled={!!busy} className="mt-3 -ml-[11px]" onClick={() => void importSample(samples[0].id)}>
          {busy ? <><Loader2 aria-hidden className="animate-spin" />{busy}</> : 'サンプル答案で操作を体験してみる'}
        </Button>
      )}
    </Start>
  );
}
