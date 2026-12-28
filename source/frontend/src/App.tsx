import { useEffect, useLayoutEffect, useRef } from 'react';
import { Check, CircleAlert, TriangleAlert } from 'lucide-react';
import { subscribeEvents, watchServer } from './api/events';
import { SIZE, isReferenceOpen, keyOf, useStudio } from './store/studioStore';
import { useShortcuts } from './lib/shortcuts';
import { useWindowSize } from './lib/viewport';
import { NARROW, between } from './lib/panels';
import { LANE, LANE_FROM, PAPER_MIN, splitPanes } from './lib/panes';
import type { StudioEvent } from './types/contract';
import { TopBar } from './components/TopBar';
import { LeftSidebar } from './components/LeftSidebar';
import { AnswerCanvas } from './components/AnswerCanvas';
import { HomeView } from './components/HomeView';
import { SettingsModal } from './components/SettingsModal';
import { UploadModal } from './components/UploadModal';
import { AssignmentModal } from './components/AssignmentModal';
import { ExportDialog } from './components/ExportDialog';
import { HelpModal } from './components/HelpModal';
import { ReferencePane } from './components/ReferencePane';
import { TotalStrip, WorkCard } from './components/WorkCard';
import { BottomPanel } from './components/BottomPanel';
import { ResizeHandle } from './components/common/ResizeHandle';
import { Toast } from './ui';

/** 下のパネルを出しても、紙の側に残す高さ（上の帯 52 ＋ PDFの帯 40 ＋ 紙 200） */
const PAPER_HEIGHT = 292;

/** 受け取り手のない場所にファイルを落としても、画面が PDF に置き換わらないようにする */
function useDropGuard() {
  useEffect(() => {
    const isFile = (e: DragEvent) => !!e.dataTransfer?.types.includes('Files');
    const over = (e: DragEvent) => {
      if (e.defaultPrevented || !isFile(e)) return;
      e.preventDefault();
      e.dataTransfer!.dropEffect = 'none';
    };
    const drop = (e: DragEvent) => { if (isFile(e)) e.preventDefault(); };
    window.addEventListener('dragover', over);
    window.addEventListener('drop', drop);
    return () => {
      window.removeEventListener('dragover', over);
      window.removeEventListener('drop', drop);
    };
  }, []);
}

function useTheme() {
  const theme = useStudio((s) => s.layout.theme);
  useEffect(() => {
    const media = window.matchMedia('(prefers-color-scheme: dark)');
    const apply = () => {
      const dark = theme === 'dark' || (theme === 'system' && media.matches);
      document.documentElement.dataset.theme = dark ? 'dark' : 'light';
    };
    apply();
    media.addEventListener('change', apply);
    return () => media.removeEventListener('change', apply);
  }, [theme]);
}

function handleEvent(event: StudioEvent) {
  const s = useStudio.getState();
  const pid = s.project?.id;
  if (!pid) return;
  if (event.type === 'answer.updated') {
    const local = s.envelopes[keyOf(pid, event.answer_id)]?.answer.revision;
    // 自分の保存中は、その応答に最新が入る
    if (local !== undefined && event.revision > local && s.inflight === 0) void s.refreshAnswer(event.answer_id);
  } else if (event.type === 'job.updated') {
    const { job } = event;
    if (job.status === 'running' && job.progress > 0) useStudio.setState({ layoutShare: { ...s.layoutShare, [job.answer_id]: job.progress } });
    if (job.status === 'succeeded' || job.status === 'failed') {
      const { [job.answer_id]: _, ...layoutShare } = s.layoutShare;
      useStudio.setState({ layoutShare });
      void s.refreshAnswer(job.answer_id);
      if (job.answer_id === s.answerId) useStudio.setState({ units: {} });
      if (job.status === 'failed' && job.error) s.toast({ tone: 'stop', message: job.error.message, detail: job.error.fix });
    }
  } else if (event.type === 'build.updated') {
    if (event.build.answer_id === s.answerId) void s.refreshBuild();
  } else if (event.type === 'export.updated') {
    if (event.export.id === s.exportJob?.id) void s.refreshExport();
  }
}

/** サーバーが止まっている間は、一番上に出し続ける。設定などの窓より手前に置く */
function ServerBar() {
  const connection = useStudio((s) => s.connection);
  const booted = useStudio((s) => s.booted);
  // 開いている途中は、まだ保存する物がない。切れたと見せていなければ、戻ったとも言わない
  const told = useRef(false);
  if (connection === 'online') told.current = false;
  else if (booted && connection === 'offline') told.current = true;
  if (connection === 'online' || !told.current) return null;
  const restored = connection === 'restored';
  const Icon = restored ? Check : TriangleAlert;
  return (
    <div role="status" className="relative z-[60] flex h-9 shrink-0 items-center justify-center gap-2 border-b border-(--t3-line) bg-(--t3-hover) px-3 text-[12px] font-medium">
      <Icon size={16} strokeWidth={1.75} aria-hidden className={restored ? 'shrink-0' : 'shrink-0 text-(--t3-warn)'} />
      {restored ? 'つなぎ直して保存しました' : '保存できません。つなぎ直しています…'}
    </div>
  );
}

/** 知らせは1つだけ。止まった知らせがあれば、それを先に出す */
function Notice() {
  const toast = useStudio((s) => s.toasts.filter((t) => t.tone === 'stop').at(-1) ?? s.toasts.at(-1));
  const dismiss = useStudio((s) => s.dismissToast);
  if (!toast) return null;
  const text = [toast.message, toast.detail].filter(Boolean).join(' ');
  return (
    <Toast key={toast.id} onClose={() => dismiss(toast.id)}
      action={toast.action && { label: toast.action.label, onClick: toast.action.run }}>
      <span className="flex items-center gap-2" title={text}>
        {(toast.tone === 'stop' || toast.tone === 'warn') && <CircleAlert aria-hidden style={{ color: 'var(--t3-warn)' }} />}
        <span className="line-clamp-2 w-max max-w-[min(36rem,calc(100vw-11rem))] leading-4 whitespace-normal">{text}</span>
      </span>
    </Toast>
  );
}

export default function App() {
  const size = useWindowSize();
  const sidebarOpen = useStudio((s) => s.sidebarOpen);
  const leftWidth = useStudio((s) => s.leftWidth);
  const bottomHeight = useStudio((s) => s.bottomHeight);
  const bottomOpen = useStudio((s) => s.bottomOpen);
  const pairSidebar = useStudio((s) => s.pairSidebar);
  const referenceOpen = useStudio(isReferenceOpen);
  const referenceShare = useStudio((s) => s.layout.referenceShare);
  const setLayout = useStudio((s) => s.setLayout);
  const toggleSidebar = useStudio((s) => s.toggleSidebar);
  const answerId = useStudio((s) => s.answerId);
  const modal = useStudio((s) => s.modal);
  const projectId = useStudio((s) => s.project?.id);
  const reconnects = useStudio((s) => s.reconnects);
  const detecting = useStudio((s) =>
    s.project && s.answerId ? s.envelopes[keyOf(s.project.id, s.answerId)]?.answer.layout_status === 'detecting' : false);

  useTheme();
  useShortcuts();
  useDropGuard();

  useEffect(() => {
    void useStudio.getState().init();
  }, []);

  useEffect(() => watchServer((up) => useStudio.getState().setServerUp(up)), []);

  useEffect(() => {
    if (!projectId) return;
    return subscribeEvents(projectId, handleEvent, () => {
      const s = useStudio.getState();
      void s.refreshProject().then(() => s.refreshAnswer());
    });
  }, [projectId, reconnects]);

  useEffect(() => {
    if (!detecting) return;
    const t = window.setInterval(() => void useStudio.getState().refreshAnswer(), 2000);
    return () => window.clearInterval(t);
  }, [detecting]);

  useEffect(() => {
    const fit = () => useStudio.getState().fitWindow();
    window.addEventListener('resize', fit);
    return () => window.removeEventListener('resize', fit);
  }, []);

  // 閉じる前に、書きかけがあれば止める
  useEffect(() => {
    const before = (e: BeforeUnloadEvent) => {
      const s = useStudio.getState();
      const dirty = s.inflight > 0 || s.saveState === 'error'
        || [s.unsavedDrafts, s.issueDrafts, s.commentDrafts, s.overallDrafts, s.answerDrafts, s.transcriptDrafts]
          .some((d) => Object.keys(d).length > 0);
      if (dirty) e.preventDefault();
    };
    window.addEventListener('beforeunload', before);
    return () => window.removeEventListener('beforeunload', before);
  }, []);

  /** 左に答案、右に解答解説 */
  const two = referenceOpen;
  /** 指摘の欄の列。書いていない時も空けておき、紙を動かさない */
  const lane = two && size.width >= LANE_FROM;
  /** 列を空けられない窓では、書いている間だけ解答解説に重ねる */
  const overlay = two && !lane;
  // 解答解説を並べる答案では、一覧をしまって始める。途中で勝手に出し入れしない
  const paired = !!answerId && referenceOpen;
  useLayoutEffect(() => pairSidebar(paired), [paired, pairSidebar]);

  // 覚えている大きさは変えずに、いまの窓に入る分だけ出す
  const room = size.width - (two ? PAPER_MIN * 2 + 1 + (lane ? LANE : 0) : 0);
  /** 横に並べる幅がないので、一覧を上に重ねて出す */
  const narrow = size.width < NARROW || room < SIZE.left.min;
  // 重ねて出した一覧は、答案を選んだら引っ込める
  useEffect(() => { if (narrow && answerId) toggleSidebar(false); }, [narrow, answerId, toggleSidebar]);
  const leftMax = between(room, SIZE.left.min, SIZE.left.max);
  const left = sidebarOpen && !narrow ? Math.min(leftWidth, leftMax) : 0;
  const panes = splitPanes(size.width - (left ? left + 1 : 0) - (lane ? LANE : 0), referenceShare, overlay);
  const bottomMax = between(size.height - PAPER_HEIGHT, SIZE.bottom.min, SIZE.bottom.max);
  const bottom = Math.min(bottomHeight, bottomMax);

  return (
    <div className="t3 flex h-dvh flex-col overflow-hidden">
      <ServerBar />
      <div className="relative flex min-h-0 flex-1 overflow-hidden">
        {sidebarOpen && !narrow && (
          <>
            <div className="shrink-0" style={{ width: left }}><LeftSidebar /></div>
            <ResizeHandle axis="x" direction={1} label="左の一覧の幅" value={left} min={SIZE.left.min} max={leftMax} reset={SIZE.left.reset}
              onChange={(v) => setLayout({ leftWidth: v })} />
          </>
        )}
        {sidebarOpen && narrow && (
          <div className="absolute inset-0 z-30 flex">
            <div className="h-full border-r border-(--t3-line)" style={{ width: SIZE.left.reset }}><LeftSidebar /></div>
            <button type="button" aria-label="一覧を閉じる" tabIndex={-1} className="t3-scrim flex-1" onClick={() => toggleSidebar(false)} />
          </div>
        )}

        {answerId ? (
          <div className="flex min-w-0 flex-1 flex-col">
            <TopBar />
            <div className="flex min-h-0 flex-1">
              <div className="flex min-w-0 flex-1 flex-col">
                <div className="flex min-h-0 flex-1">
                  <main className="relative min-w-0 flex-1"><AnswerCanvas /></main>
                  {two && (
                    <>
                      <ResizeHandle axis="x" direction={-1} label="解答解説の幅" value={panes.key} min={panes.min} max={panes.max} reset={panes.half}
                        onChange={(v) => setLayout({ referenceShare: v === panes.half ? 0.5 : v / panes.both })} />
                      <aside aria-label="解答解説" className="t3-key-pane relative flex shrink-0 flex-col" style={{ width: panes.key }}>
                        {overlay && <TotalStrip />}
                        <div className="min-h-0 flex-1"><ReferencePane over={overlay} card={overlay && <WorkCard rest={false} />} /></div>
                      </aside>
                    </>
                  )}
                </div>
                {bottomOpen && (
                  <>
                    <ResizeHandle axis="y" direction={-1} label="下のパネルの高さ" value={bottom} min={SIZE.bottom.min} max={bottomMax} reset={SIZE.bottom.reset}
                      onChange={(v) => setLayout({ bottomHeight: v })} />
                    <div className="shrink-0" style={{ height: bottom }}><BottomPanel /></div>
                  </>
                )}
              </div>
              {lane && <div className="t3-lane"><WorkCard /></div>}
            </div>
          </div>
        ) : <main className="relative min-w-0 flex-1"><HomeView /></main>}

        {modal === 'settings' && <SettingsModal />}
        {modal === 'upload' && <UploadModal />}
        {modal === 'assignment' && <AssignmentModal />}
        {modal === 'help' && <HelpModal />}
        {(modal === 'export-pdf' || modal === 'export-zip') && <ExportDialog format={modal === 'export-pdf' ? 'pdf' : 'zip'} />}
      </div>
      <Notice />
    </div>
  );
}
