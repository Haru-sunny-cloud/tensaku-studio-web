/** 上の帯（52px）。左＝いま開いている答案、右＝一覧・解答解説・書き出し。画面の切り替えはない（赤入れも講評も、答案の紙に出る） */
import { useState } from 'react';
import { ChevronLeft, ChevronRight, Download, Ellipsis, Loader2, PanelBottom, PanelLeft, PanelRight, Plus } from 'lucide-react';
import { urls } from '../api/client';
import { isReferenceOpen, useCurrent, useStudio } from '../store/studioStore';
import { answerLabel, screenLabel } from '../lib/labels';
import { useLate } from '../lib/late';
import { usePaperOld } from '../lib/liveBuild';
import { Button, IconButton, Menu } from '../ui';
import { useUnmarked } from '../lib/unmarked';
import { useToFix } from './BottomPanel';

const MAC = /Mac/.test(navigator.platform);

/** 保存と、紙の赤入れの反映。どちらも済んでいる時は何も出さない */
function SaveNotice() {
  const { key, answer } = useCurrent();
  const state = useStudio((s) => s.saveState);
  const flush = useStudio((s) => s.flushDrafts);
  const offline = useStudio((s) => s.connection === 'offline');
  const waiting = useStudio((s) => s.inflight > 0);
  const build = useStudio((s) => s.builds[key]);
  const buildError = useStudio((s) => s.buildError[key]);
  const toggleBottom = useStudio((s) => s.toggleBottom);
  const requestBuild = useStudio((s) => s.requestBuild);
  const { count } = useToFix();
  const link = (text: string, onClick: () => void) =>
    <button type="button" className="cursor-pointer text-(--t3-warn) underline underline-offset-2" onClick={onClick}>{text}</button>;
  const running = build?.current?.status === 'queued' || build?.current?.status === 'running';
  const old = usePaperOld();
  const reflecting = useLate(running || old || state === 'saving');
  const failed = !!buildError || (build?.current?.status === 'failed' && !running);
  return (
    <span role="status" className="min-w-0 shrink truncate pl-1 text-[12px] text-(--t3-muted)">
      {offline ? (waiting || state === 'error' ? '未保存' : '')
        : state === 'error' ? link('保存できていません（もう一度）', () => void flush())
        : failed && answer ? link('紙に反映できません', () => (count ? toggleBottom(true, 'stops') : void requestBuild()))
        : reflecting ? '反映中…' : ''}
    </span>
  );
}

/** 開け閉めのボタン。帯が狭いときは絵だけにする */
const TOGGLE = 'px-2! text-[12px]! [&>svg]:size-3.5! [&>svg]:stroke-2!';
const toggleClass = (on: boolean) => `${TOGGLE} ${on ? 'bg-(--t3-hover)! text-(--t3-ink)!' : 'text-(--t3-muted-on-gray)! hover:text-(--t3-ink)!'}`;

/** 名前の終わりに、いつも見せる字数 */
const TAIL = 6;
const letters = new Intl.Segmenter('ja', { granularity: 'grapheme' });

/** 答案名。入りきらない時は、番号の付く終わりを残して途中を省く（例: 2026年度…_0123） */
function AnswerName({ name }: { name: string }) {
  const all = Array.from(letters.segment(name), (x) => x.segment);
  const cut = all.length > TAIL * 2 ? all.length - TAIL : all.length;
  return (
    <span className="flex max-w-[calc(50cqw-40px)] shrink-0 font-medium" title={name || undefined}>
      <span className="min-w-0 truncate whitespace-pre!">{all.slice(0, cut).join('')}</span>
      {cut < all.length && <span className="shrink-0 whitespace-pre">{all.slice(cut).join('')}</span>}
    </span>
  );
}

function MarkingTools() {
  const { answer } = useCurrent();
  const { count, drafts } = useToFix();
  const bottom = useStudio((s) => s.bottomOpen);
  const reference = useStudio((s) => isReferenceOpen(s));
  const toggleBottom = useStudio((s) => s.toggleBottom);
  const toggleReference = useStudio((s) => s.toggleReference);
  const issues = (answer?.issues.length ?? 0) + drafts.length;
  return (
    <>
      <Button size="small" variant="ghost" disabled={!answer} aria-pressed={bottom} title={bottom ? '下の一覧を閉じる' : '下に一覧を出す'} className={toggleClass(bottom)}
        onClick={() => (bottom ? toggleBottom(false) : toggleBottom(true, count ? 'stops' : 'issues'))}>
        <PanelBottom aria-hidden />
        {count ? <span className="t3-num text-(--t3-warn)">直す所 {count}</span> : <span className="t3-num">指摘 {issues}</span>}
      </Button>
      <Button size="small" variant="ghost" disabled={!answer} aria-pressed={reference} aria-label="解答解説" title={reference ? '解答解説を閉じる' : '解答解説を出す'}
        className={toggleClass(reference)} onClick={() => toggleReference()}>
        <PanelRight aria-hidden /><span className="@max-[34rem]:hidden">解答解説</span>
      </Button>
    </>
  );
}

function ExportTools() {
  const { answer, project, env, key } = useCurrent();
  const built = useStudio((s) => s.builds[key]?.last_success ?? null);
  const setModal = useStudio((s) => s.setModal);
  const requestBuild = useStudio((s) => s.requestBuild);
  const hidden = useStudio((s) => s.inkHidden);
  const toggleInk = useStudio((s) => s.toggleInk);
  const [at, setAt] = useState<HTMLElement | null>(null);
  const { count: stops } = useToFix();
  const unmarked = useUnmarked().size;
  /** 直す所も、まだの設問もない。次にすることは書き出しだけ */
  const ready = !!env && !stops && !unmarked && answer?.status !== 'exported';

  const savePdf = () => {
    if (!project || !answer || !built) return;
    const a = document.createElement('a');
    a.href = urls.returnPdf(project.id, answer.id, built.id);
    a.download = `確認_${answerLabel(answer, project.answers)}.pdf`;
    a.target = '_blank';
    a.rel = 'noreferrer';
    a.click();
  };

  return (
    <>
      <Button size="small" variant={ready ? 'primary' : 'default'} disabled={!answer} aria-label="返却PDFを書き出す…" className="px-2.5! text-[12px]! [&>svg]:size-3.5! [&>svg]:stroke-2!"
        title={stops ? `書き出す前に、直す所が${stops}件あります` : '確かめる画面が開きます'} onClick={() => setModal('export-pdf')}>
        <Download aria-hidden />書き出す…
      </Button>
      <IconButton label="ほかの操作" disabled={!answer} aria-haspopup="menu" aria-expanded={!!at} on={!!at}
        onClick={(e) => setAt(at ? null : e.currentTarget)}><Ellipsis aria-hidden /></IconButton>
      {at && (
        <Menu anchor={at} label="返却PDFの操作" onClose={() => setAt(null)} items={[
          { label: 'まとめて提出ZIPにする…', onSelect: () => setModal('export-zip') },
          'line',
          { label: '確認用のPDFを保存する', disabled: !built, onSelect: savePdf },
          { label: '赤入れを組み直す', onSelect: () => void requestBuild() },
          'line',
          { label: hidden ? '赤入れを出す' : '赤入れを隠す', hint: 'P', onSelect: () => toggleInk() },
        ]} />
      )}
    </>
  );
}

export function TopBar() {
  const { answer, assignment } = useCurrent();
  const projectName = useStudio((s) => s.project?.name ?? '');
  const answers = useStudio((s) => s.project?.answers);
  const at = useStudio((s) => s.project?.answers.findIndex((a) => a.id === s.answerId) ?? -1);
  const sidebarOpen = useStudio((s) => s.sidebarOpen);
  const toggleSidebar = useStudio((s) => s.toggleSidebar);
  const stepAnswer = useStudio((s) => s.stepAnswer);
  const setModal = useStudio((s) => s.setModal);
  const label = answers && at >= 0 ? screenLabel(answers[at], answers) : '';
  const course = assignment ? `${assignment.course} 第${assignment.round}回` : projectName;

  return (
    <header className="@container h-13 shrink-0">
      <div className="grid h-full grid-cols-[minmax(0,1fr)_auto] items-center gap-2 px-3">
        {/* 左の余白は中に取る。 */}
        <div className={`flex min-w-0 items-center ${sidebarOpen ? 'pl-2' : ''}`}>
          {!sidebarOpen && (
            <IconButton label="一覧を開く" shortcut={MAC ? '⌘B' : 'Ctrl B'} className="mr-1" onClick={() => toggleSidebar(true)}><PanelLeft aria-hidden /></IconButton>
          )}
          {/* 足りない時は講座名から縮める。講座名に 64px も残らなければ、答案名が2行目へ折り返し、講座名の行は隠れる。
              答案名は縮めない（帯の半分に入らないほど長い名前だけ、途中を省く） */}
          <nav aria-label="いま開いている答案" className="flex h-5 min-w-min shrink-[99] flex-wrap content-end items-center overflow-hidden">
            <span className="flex max-w-max min-w-0 flex-[1_1_64px] items-center text-(--t3-muted)">
              <span className="line-clamp-1 min-w-0 break-all" title={course}>{course}</span>
              <span aria-hidden className="shrink-0 px-2">/</span>
            </span>
            <AnswerName name={label} />
          </nav>
          <IconButton label="前の答案" shortcut={MAC ? '⌥↑' : 'Alt ↑'} className="ml-1" disabled={at <= 0} onClick={() => stepAnswer(-1)}><ChevronLeft aria-hidden /></IconButton>
          <IconButton label="次の答案" shortcut={MAC ? '⌥↓' : 'Alt ↓'} disabled={!answers || at < 0 || at >= answers.length - 1} onClick={() => stepAnswer(1)}><ChevronRight aria-hidden /></IconButton>
          {answer && (
            <Button size="small" variant="ghost" title="同じ講座の、次の人の答案を入れます" aria-label="答案を足す" className={`${toggleClass(false)} shrink-0`} onClick={() => setModal('upload')}>
              <Plus aria-hidden /><span className="@max-[60rem]:hidden">答案を足す</span>
            </Button>
          )}
          {!answer && <Loader2 size={16} aria-label="読み込み中" className="ml-1 shrink-0 animate-spin text-(--t3-muted)" />}
          <SaveNotice />
        </div>

        <div className="flex min-w-0 items-center justify-end gap-1">
          <MarkingTools />
          <ExportTools />
        </div>
      </div>
    </header>
  );
}
