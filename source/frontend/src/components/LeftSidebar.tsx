/** 左の一覧。上＝名前と検索、中央＝講座（開いても中央の画面は変えない）、下＝設定・明るさ・キー */
import { useEffect, useRef, useState, type CSSProperties } from 'react';
import {
  ChevronRight, CircleCheck, Ellipsis, Keyboard, Loader2, Moon, PanelLeftClose, Plus, Search, Settings as SettingsIcon, SquarePen, Sun, Undo2,
} from 'lucide-react';
import { api } from '../api/client';
import { keyOf, useStudio } from '../store/studioStore';
import { answerLabel, assignmentOf, screenLabel, statusLabel } from '../lib/labels';
import { markedTotal, ungradedQuestions } from '../lib/paperScore';
import { unmarkedOf } from '../lib/unmarked';
import { NARROW } from '../lib/panels';
import type { Answer, Project, ProjectSummary } from '../types/contract';
import { Button, Dialog, IconButton, Menu } from '../ui';
import { shortTime } from '../lib/time';
import { CourseName } from './common/CourseName';

/** 検索の突き合わせ用。macOS のファイル名（濁点が分かれた形）と、全角・半角の違いを吸収する */
const searchKey = (text: string) => text.normalize('NFKC').toLowerCase();

/** ファイルの名前でも、画面に出ている名前でも探せる */
const answerKey = (a: Answer, all: Answer[]) => searchKey(`${answerLabel(a, all)}\n${screenLabel(a, all)}`);

/** 全部書き出したか、人が「完了にする」を押した案件。下の「完了済み」にたたむ */
const isDone = (p: ProjectSummary) => p.completed;

/** 講座の印の色。名前から決めるので、いつも同じ色になる */
const hueOf = (name: string) => [...name].reduce((h, c) => (h * 31 + c.codePointAt(0)!) % 360, 7);

async function setCompleted(p: ProjectSummary, completed: boolean) {
  const s = useStudio.getState();
  try {
    await api.setCompleted(p.id, completed);
    await s.refreshProjects();
  } catch (e) {
    s.fail(e);
  }
}

/** 同じ名前の課題を見分けるための、作った日時（例: 12/24 17:05） */
function stampOf(iso: string): string {
  const d = new Date(iso);
  return `${d.getMonth() + 1}/${d.getDate()} ${d.getHours()}:${`${d.getMinutes()}`.padStart(2, '0')}`;
}
const nameKey = (p: ProjectSummary) => p.name.normalize('NFC').trim();

const FOCUS = 'outline-none focus-visible:shadow-[inset_0_0_0_2px_var(--t3-blue)]!';
const NOTE = 'px-2.5 py-1 text-[12px] leading-4 text-(--t3-muted)';

function AnswerRow({ pid, answer: listed }: { pid: string; answer: Answer }) {
  const env = useStudio((s) => s.envelopes[keyOf(pid, listed.id)]);
  const active = useStudio((s) => s.answerId === listed.id && s.project?.id === pid);
  const openAnswer = useStudio((s) => s.openAnswer);
  const answer = env?.answer ?? listed;
  const label = useStudio((s) => screenLabel(answer, (s.project?.id === pid ? s.project : s.projectDetails[pid])?.answers ?? []));
  const score = env?.score;
  const correctDrafts = useStudio((s) => s.correctDrafts);
  const commentDrafts = useStudio((s) => s.commentDrafts);
  const unsavedDrafts = useStudio((s) => s.unsavedDrafts);
  const questions = useStudio((s) => assignmentOf(s.project?.id === pid ? s.project : s.projectDetails[pid], answer)?.questions);
  const unmarked = questions ? unmarkedOf({ correctDrafts, commentDrafts, unsavedDrafts }, pid, answer, questions) : new Set<string>();
  const open = !!score && (score.provisional || unmarked.size > 0);
  const detecting = answer.layout_status === 'detecting';
  // 手を付けていない答案と、未採点の項目が残る答案は、点を出さない
  const graded = score && !open && answer.status !== 'not_started';
  const status = detecting ? '解答欄を探しています' : statusLabel[answer.status].text;
  // 1問でも採点した答案は、右の「合計」と同じ数え方で、残りの数を出す
  const left = questions ? ungradedQuestions(score, questions, unmarked) : 0;
  const rest = answer.status !== 'not_started' && left > 0 && left < questions!.length ? `まだ ${left}問` : '未採点';
  const note = open && answer.status !== 'not_started' ? `未採点の項目があります（仮の点 ${markedTotal(score, unmarked)} / ${score.max_points}）` : '';
  return (
    <li>
      <button type="button" aria-current={active || undefined} title={[label, answer.student.name, status, note].filter(Boolean).join('\n')}
        className={`flex h-8 w-full cursor-pointer items-center gap-2.5 rounded-lg px-2.5 text-[13px] text-left ${FOCUS} ${active
          ? 'bg-(--t3-row-on) font-medium text-(--t3-ink) shadow-[inset_0_0_0_1px_color-mix(in_srgb,var(--t3-line)_70%,transparent)] dark:shadow-none'
          : 'text-(--t3-muted-on-gray) hover:bg-(--t3-row-hover) hover:text-(--t3-ink)'}`}
        onClick={() => { if (!active) void openAnswer(listed.id, pid); }}>
        <span className="min-w-0 flex-1 truncate">{label}</span>
        {detecting ? <Loader2 size={14} role="img" aria-label={status} className="shrink-0 animate-spin stroke-2" />
          : <span className="t3-num shrink-0 text-[12px] leading-4 font-normal">{graded ? `${score.total} / ${score.max_points}` : rest}</span>}
      </button>
    </li>
  );
}

/** その講座を読み込んでから進む。読み込めなかったときに、別の講座を直させない（知らせはストアが出す） */
async function within(pid: string, run: () => void | Promise<void>) {
  if (useStudio.getState().project?.id !== pid) await useStudio.getState().openProject(pid);
  if (useStudio.getState().project?.id === pid) await run();
}
/** 答案のない講座だけの入口。答案があれば、上の帯の「答案を足す」 */
const addTo = (pid: string) => within(pid, () => useStudio.getState().setModal('upload'));

function ProjectMenu({ project, onDelete }: { project: ProjectSummary; onDelete: () => void }) {
  const [at, setAt] = useState<HTMLElement | null>(null);
  const adjusting = useStudio((s) => s.mode === 'adjust' && !!s.answerId && s.project?.id === project.id);

  const inProject = (run: () => void | Promise<void>) => within(project.id, run);
  /** 枠は答案ごとなので、開いていなければ1つ目の答案を開く */
  const adjust = () => void inProject(async () => {
    const s = useStudio.getState();
    const aid = s.answerId ?? s.project?.answers[0]?.id;
    if (!aid) return;
    if (!s.answerId) await s.openAnswer(aid);
    if (useStudio.getState().answerId === aid) useStudio.getState().setMode(adjusting ? 'annotate' : 'adjust');
  });

  return (
    <>
      <IconButton label={`「${project.name}」の操作`} aria-haspopup="menu" aria-expanded={!!at} on={!!at}
        onClick={(e) => setAt(at ? null : e.currentTarget)}><Ellipsis aria-hidden /></IconButton>
      {at && (
        <Menu anchor={at} label={`「${project.name}」の操作`} onClose={() => setAt(null)} items={[
          { label: '設問と配点を直す', onSelect: () => void inProject(() => useStudio.getState().setModal('assignment')) },
          { label: adjusting ? '枠を直すのを終える' : '枠を直す', hint: 'F', disabled: !project.answer_count, onSelect: adjust },
          { label: project.completed ? '作業中に戻す' : '完了にする', onSelect: () => void setCompleted(project, !project.completed) },
          'line',
          { label: '削除…', onSelect: onDelete },
        ]} />
      )}
    </>
  );
}

/** query は検索の言葉（突き合わせ用に直した形）。空なら絞り込まない。twin は、同じ名前の課題がほかにもある時 */
function ProjectItem({ summary, query, twin, onDelete }: { summary: ProjectSummary; query: string; twin: boolean; onDelete: () => void }) {
  const pid = summary.id;
  const stored = useStudio((s) => !!s.expandedProjectIds[pid]);
  const toggle = useStudio((s) => s.toggleProjectExpand);
  const resume = useStudio((s) => s.resumeProject);
  const inside = useStudio((s) => s.project?.id === pid && !!s.answerId);
  const detail = useStudio((s) => (s.project?.id === pid ? s.project : s.projectDetails[pid] ?? null));
  const [closedFor, setClosedFor] = useState('');

  // 案件名が当たれば中身はそのまま、答案名だけが当たれば当たった答案を開いて見せる
  const nameHit = !query || searchKey(summary.name).includes(query);
  const hits = nameHit || !detail ? null
    : detail.answers.filter((a) => answerKey(a, detail.answers).includes(query));
  const expanded = hits ? hits.length > 0 && closedFor !== query : stored;
  const answers = hits ?? detail?.answers;

  // 点数は答案ごとに計算されるので、まだ手元にない分だけ順に取る
  const ids = detail?.answers.map((a) => a.id).join('|') ?? '';
  useEffect(() => {
    if (!expanded || !ids) return;
    let alive = true;
    void (async () => {
      for (const aid of ids.split('|')) {
        if (!alive) return;
        const key = keyOf(pid, aid);
        if (useStudio.getState().envelopes[key]) continue;
        try {
          const env = await api.getAnswer(pid, aid);
          if (alive) useStudio.setState((s) => (s.envelopes[key] ? {} : { envelopes: { ...s.envelopes, [key]: env } }));
        } catch { /* 点が出ないだけなので知らせない。開いたときに取り直す */ }
      }
    })();
    return () => { alive = false; };
  }, [expanded, ids, pid]);

  if (!nameHit && !hits?.length) return null;
  const when = twin ? stampOf(summary.created_at) : shortTime(new Date(summary.updated_at));
  return (
    <li className="mt-1 first:mt-0">
      {/* T3 Code の行と同じ組み立て: 上＝印・小さい字・右に時刻、下＝題。乗せると、時刻が操作に替わる */}
      <div className={`t3-side-row group ${inside && !expanded ? 'is-on' : ''}`}>
        <button type="button" aria-expanded={expanded} title={`${summary.name}\n${summary.answer_count}件中 ${summary.exported_count}件 書き出し済み`} className={FOCUS}
          // 開いていない課題は、続きから開く。開いている課題は、答案の一覧を開け閉めする
          onClick={() => (hits ? setClosedFor(expanded ? query : '') : inside || !summary.answer_count ? toggle(pid) : void resume(pid))}>
          <span className="t3-side-top">
            <span aria-hidden className="t3-side-badge" style={{ '--hue': hueOf(summary.name) } as CSSProperties}>{[...summary.name.trim()][0]}</span>
            <span className="t3-num min-w-0 flex-1 truncate">{summary.exported_count} / {summary.answer_count}件</span>
            <span className="t3-side-time t3-num">{when}</span>
          </span>
          <CourseName name={summary.name} className="t3-side-name" />
        </button>
        <div className="t3-side-tools">
          <IconButton label={summary.completed ? '作業中に戻す' : '完了にする'}
            onClick={() => void setCompleted(summary, !summary.completed)}>{summary.completed ? <Undo2 aria-hidden /> : <CircleCheck aria-hidden />}</IconButton>
          <ProjectMenu project={summary} onDelete={onDelete} />
        </div>
      </div>
      {expanded && (
        <ul className="flex flex-col gap-0.5 py-0.5 pl-2.5">
          {answers?.map((a) => <AnswerRow key={a.id} pid={pid} answer={a} />)}
          {detail && !detail.answers.length && (
            <li><Button size="small" variant="ghost" className="text-[12px]!" onClick={() => void addTo(pid)}><Plus aria-hidden />答案を足す</Button></li>
          )}
          {!detail && <li className={NOTE}>読み込んでいます…</li>}
        </ul>
      )}
    </li>
  );
}

function DeleteDialog({ project, onClose }: { project: ProjectSummary; onClose: () => void }) {
  const [deleting, setDeleting] = useState(false);
  const run = async () => {
    setDeleting(true);
    const s = useStudio.getState();
    if (s.project?.id === project.id) {
      await s.deleteProject();
    } else {
      try {
        await api.deleteProject(project.id);
        await s.refreshProjects();
      } catch (e) {
        s.fail(e);
      }
    }
    onClose();
  };
  return (
    <Dialog title="講座を削除しますか" width={440} canClose={() => !deleting} onClose={() => { if (!deleting) onClose(); }}
      footer={<>
        <Button data-autofocus disabled={deleting} onClick={onClose}>やめる</Button>
        <Button disabled={deleting} onClick={() => void run()}>削除する（戻せません）</Button>
      </>}>
      <p className="m-0">「{project.name}」の原本PDF・添削の内容・書き出したファイルがすべて消えます。この操作は元に戻せません。</p>
    </Dialog>
  );
}

function ThemeButton() {
  const theme = useStudio((s) => s.layout.theme);
  const setLayout = useStudio((s) => s.setLayout);
  const dark = theme === 'dark' || (theme === 'system' && window.matchMedia('(prefers-color-scheme: dark)').matches);
  return (
    <IconButton label={dark ? '明るい画面にする' : '暗い画面にする'} onClick={() => setLayout({ theme: dark ? 'light' : 'dark' })}>
      {dark ? <Sun aria-hidden /> : <Moon aria-hidden />}
    </IconButton>
  );
}

/** 答案名でも探せるように、検索している間だけ、まだ手元にない案件の中身を読む */
function useSearchDetails(searching: boolean, projects: ProjectSummary[]) {
  const [state, setState] = useState({ loading: false, failed: false });
  useEffect(() => {
    if (!searching) return;
    let alive = true;
    setState({ loading: true, failed: false });
    void (async () => {
      let failed = false;
      for (const p of projects) {
        if (!alive) return;
        const s = useStudio.getState();
        const known: Project | undefined = s.project?.id === p.id ? s.project : s.projectDetails[p.id];
        if (known && known.answers.length === p.answer_count) continue;
        try {
          const detail = await api.getProject(p.id);
          if (alive) useStudio.setState((now) => ({ projectDetails: { ...now.projectDetails, [p.id]: detail } }));
        } catch {
          failed = true;
        }
      }
      if (alive) setState({ loading: false, failed });
    })();
    return () => { alive = false; };
  }, [searching, projects]);
  return state;
}

/** 「作業中 2 ⌄」「完了済み 12 ›」の見出し。押すと開け閉めする */
function SectionToggle({ label, count, open, onClick }: { label: string; count: number; open: boolean; onClick: () => void }) {
  return (
    <button type="button" aria-expanded={open} onClick={onClick}
      className={`flex h-8 w-full shrink-0 cursor-pointer items-center gap-2 rounded-lg px-2.5 text-left text-[12px] text-(--t3-muted-on-gray) hover:bg-(--t3-row-hover) hover:text-(--t3-ink) ${FOCUS}`}>
      <span className="flex-1 truncate">{label}</span>
      <span className="t3-num">{count}</span>
      <ChevronRight size={14} aria-hidden className={`shrink-0 stroke-2 transition-transform ${open ? 'rotate-90' : ''}`} />
    </button>
  );
}

export function LeftSidebar() {
  const projects = useStudio((s) => s.projects);
  const booted = useStudio((s) => s.booted);
  const unreadable = useStudio((s) => s.health?.unreadable ?? 0);
  const surname = useStudio((s) => s.settings?.grader_surname ?? '');
  const openProjectId = useStudio((s) => (s.answerId ? s.project?.id : undefined));
  const goHome = useStudio((s) => s.goHome);
  const setModal = useStudio((s) => s.setModal);
  const toggleSidebar = useStudio((s) => s.toggleSidebar);
  const [deleting, setDeleting] = useState<ProjectSummary | null>(null);
  const [text, setText] = useState('');
  const [activeOpen, setActiveOpen] = useState(true);
  /** 「完了済み」を利用者が開け閉めした結果。null の間は自動 */
  const [doneChoice, setDoneChoice] = useState<boolean | null>(null);

  const query = searchKey(text.trim());
  const search = useSearchDetails(!!query, projects);
  const hasHit = useStudio((s) => !query || projects.some((p) => {
    if (searchKey(p.name).includes(query)) return true;
    const answers = (s.project?.id === p.id ? s.project : s.projectDetails[p.id])?.answers ?? [];
    return answers.some((a) => answerKey(a, answers).includes(query));
  }));

  const active = projects.filter((p) => !isDone(p));
  const done = projects.filter(isDone);
  // 検索中と、開いている答案の案件がたたまれる所にあるときは、開いて見せる
  const doneOpen = doneChoice ?? (!!query || done.some((p) => p.id === openProjectId));

  const changeText = (value: string) => {
    setText(value);
    setDoneChoice(null);
  };

  /** ホームのドロップ枠から始める。狭い窓では一覧が重なるので引っ込める */
  const startNew = () => {
    goHome();
    if (window.innerWidth < NARROW) toggleSidebar(false);
  };

  const names = new Map<string, number>();
  for (const p of projects) names.set(nameKey(p), (names.get(nameKey(p)) ?? 0) + 1);
  const item = (p: ProjectSummary) => <ProjectItem key={p.id} summary={p} query={query} twin={names.get(nameKey(p))! > 1} onDelete={() => setDeleting(p)} />;

  return (
    <nav aria-label="講座と答案" className="flex h-full w-full flex-col bg-(--t3-sidebar)">
      <div className="flex h-13 shrink-0 items-center gap-1 px-3">
        <IconButton label="一覧を閉じる" shortcut={/Mac/.test(navigator.platform) ? '⌘B' : 'Ctrl B'} onClick={() => toggleSidebar(false)}><PanelLeftClose aria-hidden /></IconButton>
        <button type="button" title="ホームへ" className={`ml-1 min-w-0 cursor-pointer truncate rounded-md font-medium ${FOCUS}`} onClick={goHome}>Tensaku Studio</button>
      </div>

      <div className="mt-2.5 mb-3 flex h-7 shrink-0 items-center gap-2 pr-2 pl-[18px] text-(--t3-muted)">
        <Search size={16} strokeWidth={1.75} aria-hidden className="shrink-0" />
        <input type="search" aria-label="講座名・答案名で絞り込む" placeholder="検索" value={text}
          className={`h-7 min-w-0 flex-1 rounded-md bg-transparent px-0 text-(--t3-ink) placeholder:text-(--t3-muted) ${FOCUS}`}
          onChange={(e) => changeText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key !== 'Escape' || e.nativeEvent.isComposing || !text) return;
            e.preventDefault();
            e.stopPropagation();
            changeText('');
          }} />
        <IconButton label="新しい添削" onClick={startNew}><SquarePen aria-hidden /></IconButton>
      </div>

      <div className="t3-scroll flex min-h-0 flex-1 flex-col px-2 pb-2">
        {!!active.length && <SectionToggle label="作業中" count={active.length} open={activeOpen || !!query} onClick={() => setActiveOpen(!activeOpen)} />}
        {(activeOpen || !!query) && <ul>{active.map(item)}</ul>}
        {unreadable > 0 && <p role="status" className={NOTE}>開けない講座が{unreadable}つ（消えていません。ページを読み込み直してください）</p>}
        {booted && !projects.length && !unreadable && <p className={NOTE}>講座はまだありません</p>}
        {!!projects.length && !hasHit && <p role="status" className={NOTE}>{search.loading ? '探しています…' : '見つかりません'}</p>}
        {query && search.failed && <p role="status" className={NOTE}>読み込めない講座があり、答案名では探せていません</p>}
        {!!done.length && (
          <div className="mt-auto shrink-0 pt-2">
            <SectionToggle label="完了済み" count={done.length} open={doneOpen} onClick={() => setDoneChoice(!doneOpen)} />
            {doneOpen && <ul>{done.map(item)}</ul>}
          </div>
        )}
      </div>

      <div className="flex h-13 shrink-0 items-center gap-2 px-2.5">
        <IconButton label={surname ? `設定（添削者: ${surname}）` : '設定'} onClick={() => setModal('settings')}><SettingsIcon aria-hidden /></IconButton>
        <ThemeButton />
        <IconButton label="キーの一覧" shortcut="?" onClick={() => setModal('help')}><Keyboard aria-hidden /></IconButton>
      </div>

      {deleting && <DeleteDialog project={deleting} onClose={() => setDeleting(null)} />}
    </nav>
  );
}
