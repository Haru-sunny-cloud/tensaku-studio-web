/** 解答解説。答案の右に並べる。PDF がなければ、ここから入れられる */
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { ChevronRight, Loader2 } from 'lucide-react';
import { api, toApiRequestError, urls } from '../api/client';
import { openAssignment, useStudio } from '../store/studioStore';
import { pageDpi, usePdfViewport } from '../lib/pdfViewport';
import { hasTypedItems, typedContent } from '../lib/assignmentDraft';
import { questionName } from '../lib/labels';
import type { Assignment } from '../types/contract';
import { PdfSlot, pickPdfs } from './common/PdfSlot';
import { Button, PdfToolbar, Select, Waiting, WaitingPaper } from '../ui';

/** 差し替えた後に古いページ画像を出さないための印。開き直しても変わらないように部品の外に持つ */
const opened = Date.now();
const A4 = { width: 595, height: 842 };
/** 読めたページの大きさ（pt）。開き直したときに、紙の大きさが動かないように控える */
const sizes = new Map<string, typeof A4>();
/** 手で動かしたままの所（KeyPages の here）。設問が替わるまで、設問の場所へ戻さない */
let moved = '';
/** 人が動かして、採点基準の節を見ている解答解説。次の設問も、採点基準の所を出す */
const judging = new Set<string>();

/** いまの設問に入力してある問題・模範解答・採点基準。減点の上限や、自動で付く「正答」だけなら出さない */
function Typed({ assignment, open }: { assignment: Assignment; open: boolean }) {
  const active = useStudio((s) => s.activeQuestionId);
  const setActive = useStudio((s) => s.setActiveQuestion);
  const questions = assignment.questions;
  const q = questions.find((x) => x.id === active) ?? questions[0];
  const typed = q ? typedContent([q]) : [];
  // 入力のない設問をはさんでも、開いたか閉じたかは変えない
  const [shown, setShown] = useState(open);
  if (!q || !typed.length) return null;
  return (
    <details open={shown} onToggle={(e) => setShown(e.currentTarget.open)} className="shrink-0 border-b border-(--t3-line) px-4 py-1.5">
      <summary className="t3-fold t3-small t3-muted">入力した{typed.join('・')}<ChevronRight aria-hidden /></summary>
      <div className="mt-2 t3-scroll max-h-[30vh] space-y-3 pb-2">
        <Select aria-label="設問を選ぶ" className="w-full" value={q.id} onChange={setActive}
          options={questions.filter((x) => typedContent([x]).length).map((x) => ({ value: x.id, label: `${questionName(x, x.id)}（${x.max_points}点）` }))} />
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

function KeyImage({ n, src, onLoad }: { n: number; src: string; onLoad: (img: HTMLImageElement) => void }) {
  const [shown, setShown] = useState(false);
  return (
    <>
      <img loading="lazy" draggable={false} alt={`解答解説 ${n} ページ`} className="block size-full select-none" src={src}
        onLoad={(e) => { setShown(true); onLoad(e.currentTarget); }} onError={() => setShown(true)} />
      {!shown && <div className="t3-on-paper absolute inset-0 grid place-items-center"><Waiting>ページを読み込み中</Waiting></div>}
    </>
  );
}

interface Spot { page: number; y: number }
type Place = Spot & { basis: Spot | null };
/** 見ている線の下に、これだけ（紙の高さに対する割合）は見えている */
const SEEN = 0.35;
const isBefore = (a: Spot, b: Spot) => a.page < b.page || (a.page === b.page && a.y < b.y);

/**
 * 解答解説の紙。spot を渡すと、設問が替わるたび（turn が進むたび）に、その場所を出す。
 * 手で動かした後は、設問が替わるまで動かさない。
 */
export function KeyPages({ place, count, url, spot, turn, over = false, onMove }: {
  place: string; count: number; url: (n: number, dpi: 144 | 200) => string; spot?: Spot; turn?: number; over?: boolean;
  /** 人が動かした後の場所 */
  onMove?: (at: Spot) => void;
}) {
  const reconnects = useStudio((s) => s.reconnects);
  const [, redraw] = useState(0);
  const sizeAt = (n: number) => sizes.get(`${place}/${n}`) ?? sizes.get(`${place}/1`) ?? A4;
  const first = sizeAt(1);
  const here = `${place}/${turn}`;
  const v = usePdfViewport('reference', { place, pageCount: count, pageWidth: first.width, pageHeight: first.height, remember: true, over, onView: (at) => { moved = here; onMove?.(at); } });

  // 閉じて開き直した時の、手で動かした場所は、紙（remember）が覚えている
  useLayoutEffect(() => {
    if (spot && spot.page <= count && moved !== here) v.showHead(spot);
  }, [here, count, spot?.page, spot?.y]); // eslint-disable-line react-hooks/exhaustive-deps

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
                <KeyImage n={n} src={reconnects ? `${src}&retry=${reconnects}` : src}
                  onLoad={(img) => {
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
  const turn = useStudio((s) => s.questionTurn);
  // 採点基準に載った解答例か、解答の節。目安なので、なくてよい
  const [found, setFound] = useState<Record<string, Place>>({});
  const ids = assignment.questions.map((q) => q.id).join('\n');
  useEffect(() => {
    let alive = true;
    api.answerKeyPlaces(pid, assignment.id).then((r) => { if (alive) setFound(r); }).catch(() => {});
    return () => { alive = false; };
  }, [pid, assignment.id, version, ids]);
  const place = `${pid}/${assignment.id}/${version}`;
  const at = active ? found[active] : undefined;
  const start = Object.values(found).flatMap((p) => p.basis ?? []).reduce<Spot | null>((a, b) => (a && isBefore(a, b) ? a : b), null);
  return (
    <KeyPages place={place} count={count} over={over} spot={(judging.has(place) && at?.basis) || at} turn={turn}
      onMove={(to) => { if (start && !isBefore({ page: to.page, y: to.y + SEEN }, start)) judging.add(place); else judging.delete(place); }}
      url={(n, dpi) => urls.answerKeyPage(pid, assignment.id, n, dpi, version)} />
  );
}

/**
 * 課題を作る画面の横に出す解答解説。まだ案件がないので、サーバーには一時だけ預ける。
 * 開いている所の配点表を写していくので、書く設問を替えても動かさない。
 */
export function DraftKeyPane({ file }: { file: File }) {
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
  if (!got) return <WaitingPaper>解答解説を開いています</WaitingPaper>;
  return (
    <KeyPages key={got.id} place={`draft/${got.id}`} count={got.page_count} url={(n, dpi) => urls.draftKeyPage(got.id, n, dpi)} />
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
        {pdf && busy && <div className="pointer-events-none absolute inset-x-0 top-14 z-10 grid justify-items-center"><Waiting>{busy}</Waiting></div>}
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
