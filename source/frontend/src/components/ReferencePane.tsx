/** 解答解説。答案の右に並べる。PDF がなければ、ここから入れられる */
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { ChevronRight, Loader2 } from 'lucide-react';
import { api, toApiRequestError, urls } from '../api/client';
import { openAssignment, useStudio } from '../store/studioStore';
import { pageDpi, usePdfViewport, type ViewPlace } from '../lib/pdfViewport';
import { flushKeyPlaces, keyPlaceId, noteKeyPlace, readKeyPlace } from '../lib/keyPlaces';
import { hasTypedItems, typedContent } from '../lib/assignmentDraft';
import { questionName } from '../lib/labels';
import type { Assignment } from '../types/contract';
import { PdfSlot, pickPdfs } from './common/PdfSlot';
import { Button, PdfToolbar, Select } from '../ui';

/** 差し替えた後に古いページ画像を出さないための印。開き直しても変わらないように部品の外に持つ */
const opened = Date.now();
const A4 = { width: 595, height: 842 };
/** 読めたページの大きさ（pt）。開き直したときに、紙の大きさが動かないように控える */
const sizes = new Map<string, typeof A4>();

/** 入力してある問題・模範解答・採点基準。減点の上限や、自動で付く「正答」だけなら出さない */
function Typed({ assignment, open }: { assignment: Assignment; open: boolean }) {
  const active = useStudio((s) => s.activeQuestionId);
  const setActive = useStudio((s) => s.setActiveQuestion);
  const questions = assignment.questions;
  const q = questions.find((x) => x.id === active) ?? questions[0];
  const typed = typedContent(questions);
  if (!q || !typed.length) return null;
  return (
    <details open={open} className="shrink-0 border-b border-(--t3-line) px-4 py-1.5">
      <summary className="t3-fold t3-small t3-muted">入力した{typed.join('・')}<ChevronRight aria-hidden /></summary>
      <div className="mt-2 t3-scroll max-h-[30vh] space-y-3 pb-2">
        <Select aria-label="設問を選ぶ" className="w-full" value={q.id} onChange={setActive}
          options={questions.map((x) => ({ value: x.id, label: `${questionName(x, x.id)}（${x.max_points}点）` }))} />
        {!typedContent([q]).length && <p className="text-(--t3-muted)">この設問には入力がありません。</p>}
        {q.prompt?.trim() && <section><h3 className="mb-1 text-[12px] text-(--t3-muted)">問題</h3><p className="whitespace-pre-wrap">{q.prompt}</p></section>}
        {q.model_answer?.trim() && <section><h3 className="mb-1 text-[12px] text-(--t3-muted)">模範解答</h3><p className="whitespace-pre-wrap">{q.model_answer}</p></section>}
        {hasTypedItems(q) && (
          <section>
            <h3 className="mb-1 text-[12px] text-(--t3-muted)">採点基準</h3>
            <ul className="space-y-1.5">
              {q.items.map((i) => (
                <li key={i.id} className="flex justify-between gap-3"><span>{i.label}</span><span className="shrink-0 t3-num text-(--t3-muted)">{i.points}点</span></li>
              ))}
            </ul>
          </section>
        )}
        {q.deduction_cap !== null && <p className="text-(--t3-muted)">減点の上限は{q.deduction_cap}点です。</p>}
      </div>
    </details>
  );
}

type Places = Record<string, { page: number; y: number }>;

/**
 * 解答解説の紙。active（設問の番号）が替わると、その設問の場所を出す。
 * readPlace は、その設問で最後に見ていた所。なければ find が拾った場所（解答例の載った採点基準か、解答の節）へ動く。
 */
export function KeyPages({ place, count, url, active, ids, find, readPlace, onView, over = false }: {
  place: string; count: number; url: (n: number, dpi: 144 | 200) => string; active: string | null; ids: string[];
  find: (ids: string[]) => Promise<Places>; readPlace?: (question: string) => ViewPlace | null; onView?: (at: ViewPlace) => void; over?: boolean;
}) {
  const reconnects = useStudio((s) => s.reconnects);
  const [, redraw] = useState(0);
  const sizeAt = (n: number) => sizes.get(`${place}/${n}`) ?? sizes.get(`${place}/1`) ?? A4;
  const first = sizeAt(1);
  const v = usePdfViewport('reference', { place, pageCount: count, pageWidth: first.width, pageHeight: first.height, remember: true, over, onView });

  const [found, setFound] = useState<Places>({});
  const wanted = ids.join('\n');
  const finder = useRef(find);
  finder.current = find;
  useEffect(() => {
    let alive = true;
    // 番号を打っている間は待つ
    const timer = window.setTimeout(() => {
      finder.current(wanted.split('\n').filter(Boolean)).then((r) => { if (alive) setFound(r); }).catch(() => { /* 目安なので、なくてよい */ });
    }, 150);
    return () => { alive = false; window.clearTimeout(timer); };
  }, [place, wanted]);

  // 設問が替わったら、その場所を出す。前の設問と同じ場所なら動かさない
  const shown = useRef('');
  useLayoutEffect(() => {
    if (!active) return;
    const at = readPlace?.(active) ?? null;
    const guess = found[active];
    const spot = guess && guess.page <= count ? `${guess.page}/${guess.y}` : '';
    if (at) v.show(at);
    else if (spot && spot !== shown.current) v.showHead(guess);
    shown.current = at ? '' : spot || shown.current;
  }, [active, place, count, found]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="relative min-h-0 flex-1">
      <PdfToolbar {...v.toolbar} />
      <div ref={v.stageRef} className={`${v.stageClass} absolute inset-x-0 top-10 bottom-0`}>
        <div style={v.pagesStyle}>
          {v.ready && Array.from({ length: count }, (_, i) => i + 1).map((n) => {
            const own = sizeAt(n);
            const shown = v.sizeOf(own.width, own.height);
            const dpi = pageDpi(shown.width);
            const src = url(n, dpi);
            return (
              <div key={n} data-page={n} className="paper t3-paper t3-sheet relative shrink-0" style={shown}>
                <img loading="lazy" draggable={false} alt={`解答解説 ${n} ページ`} className="block size-full select-none"
                  src={reconnects ? `${src}&retry=${reconnects}` : src}
                  onLoad={({ currentTarget: img }) => {
                    // 寸法は PDF ごとに違うので、読めた画像から決める
                    const width = (img.naturalWidth * 72) / dpi;
                    const height = (img.naturalHeight * 72) / dpi;
                    if (Math.abs(width - own.width) < 1 && Math.abs(height - own.height) < 1) return;
                    sizes.set(`${place}/${n}`, { width, height });
                    redraw((x) => x + 1);
                  }} />
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

function Pages({ pid, assignment, count, version, over }: { pid: string; assignment: Assignment; count: number; version: string; over: boolean }) {
  const active = useStudio((s) => s.activeQuestionId);
  useEffect(() => flushKeyPlaces, []);
  return (
    <KeyPages place={`${pid}/${assignment.id}/${version}`} count={count} over={over} active={active} ids={assignment.questions.map((q) => q.id)}
      url={(n, dpi) => urls.answerKeyPage(pid, assignment.id, n, dpi, version)}
      find={() => api.answerKeyPlaces(pid, assignment.id)}
      readPlace={(q) => readKeyPlace(keyPlaceId(pid, assignment.id, q), count)}
      onView={(at) => {
        // 送った時に開いている設問の場所として覚える
        const question = useStudio.getState().activeQuestionId;
        if (question) noteKeyPlace(keyPlaceId(pid, assignment.id, question), at);
      }} />
  );
}

/** 課題を作る画面の横に出す解答解説。まだ案件がないので、サーバーには一時だけ預ける */
export function DraftKeyPane({ file, active, ids }: { file: File; active: string | null; ids: string[] }) {
  const [got, setGot] = useState<{ id: string; page_count: number } | null>(null);
  const [error, setError] = useState('');
  const reconnects = useStudio((s) => s.reconnects);
  useEffect(() => {
    let alive = true;
    setError('');
    api.draftKey(file).then((r) => { if (alive) setGot(r); })
      .catch((e) => { if (alive) { setGot(null); setError(toApiRequestError(e).error.message); } });
    return () => { alive = false; };
  }, [file, reconnects]);
  if (error) return <p role="status" className="t3-warn p-4 text-[12px]">{error}</p>;
  if (!got) return <p role="status" className="flex items-center gap-1 p-4 text-[12px] text-(--t3-muted)"><Loader2 size={16} aria-hidden className="animate-spin" />解答解説を開いています…</p>;
  return (
    <KeyPages key={got.id} place={`draft/${got.id}`} count={got.page_count} active={active} ids={ids}
      url={(n, dpi) => urls.draftKeyPage(got.id, n, dpi)} find={(q) => (q.length ? api.draftKeyPlaces(got.id, q) : Promise.resolve({}))} />
  );
}

/** card: 紙の右上に重ねるカード（狭い窓で指摘を書く時）。over は、その分だけ余分に送れるようにする間 */
export function ReferencePane({ card, over = false }: { card?: ReactNode; over?: boolean }) {
  const project = useStudio((s) => s.project);
  const assignment = useStudio(openAssignment);
  const busy = useStudio((s) => s.busy);
  const upload = useStudio((s) => s.uploadAnswerKey);
  const [error, setError] = useState('');
  const replace = useRef<HTMLInputElement>(null);
  const pdf = assignment?.answer_key_pdf ?? null;
  useEffect(() => { setError(''); }, [assignment?.id]);
  const stamp = useStudio((s) => (assignment ? s.answerKeyStamps[assignment.id] : undefined)) ?? opened;
  const version = pdf ? `${stamp}-${pdf.page_count}-${pdf.filename}` : '';

  const receive = (list: FileList | null) => {
    const { pdfs } = pickPdfs(list);
    if (!pdfs.length) {
      setError('PDF（50MBまで）を選んでください');
      return;
    }
    setError('');
    if (assignment) void upload(assignment.id, pdfs[0]);
  };

  if (!assignment || !project) return <p className="p-4 text-(--t3-muted)">読み込んでいます…</p>;
  return (
    <section aria-label="解答解説" className="flex h-full min-h-0 flex-col">
      <Typed assignment={assignment} open={!pdf} />
      <div className="t3-under-card relative flex min-h-0 flex-1 flex-col">
        {pdf ? (
          <Pages key={`${assignment.id}/${version}`} pid={project.id} assignment={assignment} count={pdf.page_count} version={version} over={over} />
        ) : (
          <div className={`t3-scroll min-h-0 flex-1 p-4 ${over ? 'pr-77!' : ''}`}>
            <PdfSlot label="解答解説の PDF をここに置く" hint="押して選ぶこともできます" disabled={!!busy} className="min-h-40" onFiles={receive}>
              {busy && <span className="flex items-center gap-1 text-[12px] text-(--t3-muted)"><Loader2 size={16} className="animate-spin" />{busy}</span>}
            </PdfSlot>
            <p role="status" className={`mt-2 text-[12px] ${error ? 'text-(--t3-warn)' : 'text-(--t3-muted)'}`}>
              {error || 'この課題のどの答案でも、ここで見られます。'}
            </p>
          </div>
        )}
        {card}
      </div>
      {pdf && (
        <div className="flex h-9 shrink-0 items-center gap-2 border-t border-(--t3-line) pr-1 pl-4 text-[12px] text-(--t3-muted)">
          <span role="status" className={`min-w-0 flex-1 truncate ${error ? 'text-(--t3-warn)' : ''}`} title={pdf.filename}>{error || pdf.filename}</span>
          <Button size="small" variant="ghost" className="text-[12px]!" disabled={!!busy} onClick={() => replace.current?.click()}>{busy ?? '差し替える'}</Button>
          <input ref={replace} type="file" accept="application/pdf,.pdf" hidden
            onChange={(e) => { if (e.target.files?.length) receive(e.target.files); e.target.value = ''; }} />
        </div>
      )}
    </section>
  );
}
