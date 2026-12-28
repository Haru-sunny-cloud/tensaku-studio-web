/** 中央: 答案の紙と、その右上に浮くカード。紙には返却PDFと同じ赤入れが重なり、続きのページも最後に並ぶ */
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type PointerEvent, type ReactNode } from 'react';
import { CircleAlert, LoaderCircle } from 'lucide-react';
import { isReferenceOpen, useCurrent, useStudio } from '../store/studioStore';
import { underlineY } from '../lib/geometry';
import { addedFields } from '../lib/labels';
import { focusField } from '../lib/focusCheck';
import { urls } from '../api/client';
import { useLiveBuild } from '../lib/liveBuild';
import { CARD_SPACE, pageDpi, usePdfViewport } from '../lib/pdfViewport';
import { Button, PdfToolbar, clampZoom, cx } from '../ui';
import { PageImage, PageView } from './canvas/PageView';
import { JUMP_TO_QUESTION, ZOOM_WRITING } from './FloatingScoreCard';
import { WorkCard } from './WorkCard';

const BAR = 40;
const NOTICE = 36;
/** 設問へ送った時に、欄の上に空ける高さ */
const JUMP_TOP = 72;
/** 手書きの欄を大きく出した時に、欄の左右に残す幅 */
const SIDE = 20;

const smooth = (): ScrollBehavior => (window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth');

function Loading() {
  const answerId = useStudio((s) => s.answerId);
  const offline = useStudio((s) => s.offline);
  const init = useStudio((s) => s.init);
  const refreshAnswer = useStudio((s) => s.refreshAnswer);
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    setSlow(false);
    const t = window.setTimeout(() => setSlow(true), 5000);
    return () => window.clearTimeout(t);
  }, [answerId]);

  if (offline) {
    return (
      <div className="grid h-full place-content-center justify-items-center gap-3 p-6 text-center">
        <p style={{ fontWeight: 500 }}>{offline.error.message}</p>
        <p style={{ color: 'var(--t3-muted)' }}>{offline.error.fix}</p>
        <Button onClick={() => void init()}>もう一度つなぐ</Button>
      </div>
    );
  }
  if (!answerId) return null;
  return (
    <div className="grid h-full place-content-center justify-items-center gap-3" style={{ color: 'var(--t3-muted)' }}>
      <span className="flex items-center gap-2"><LoaderCircle size={16} className="animate-spin" aria-hidden />答案を開いています…</span>
      {slow && <Button onClick={() => void refreshAnswer()}>もう一度読み込む</Button>}
    </div>
  );
}

/** 枠が見つからない・未確認の時と、枠を直している間だけ、紙の上に出す1行。なければ null */
function useNotice(): ReactNode {
  const { answer, assignment } = useCurrent();
  const mode = useStudio((s) => s.mode);
  const creating = useStudio((s) => !!s.creatingField);
  const page = useStudio((s) => s.page);
  const { setMode, setCreatingField, setPage, selectField, confirmLayout, detectLayout } = useStudio.getState();
  if (!answer) return null;

  const line = (text: ReactNode, actions?: ReactNode, warn = false) => (
    <>
      {warn && <CircleAlert aria-hidden size={16} strokeWidth={1.75} className="shrink-0" style={{ color: 'var(--t3-warn)' }} />}
      <span className="min-w-0 truncate">{text}</span>
      <span className="ml-auto flex shrink-0 items-center gap-1">{actions}</span>
    </>
  );
  const button = (label: string, onClick: () => void) =>
    <Button size="small" style={{ height: 26, fontSize: 12 }} onClick={onClick}>{label}</Button>;
  const fix = button('枠を直す', () => setMode('adjust'));
  const detect = (label: string) => button(label, () => void detectLayout(false));

  if (answer.layout_status === 'detecting') {
    return line(<span className="flex items-center gap-2"><LoaderCircle size={14} className="animate-spin stroke-2" aria-hidden />解答欄を探しています…</span>);
  }
  if (mode === 'adjust') {
    return line(creating ? '紙の上をドラッグして、枠で囲んでください' : '枠をドラッグして動かせます。点と文は変わりません', button('完了', () => setMode('annotate')));
  }
  if (answer.layout_status === 'pending') return line('解答欄がまだ決まっていません', <>{detect('自動で探す')}{fix}</>, true);
  const failed = answer.layout_status === 'failed';
  // 解答欄が1つもないときは、確定を勧めない（確定しても先へ進めない）
  if (!answer.fields.some((f) => !f.deleted && f.role === 'answer')) {
    return line('解答欄が見つかりませんでした', <>
      {failed && detect('もう一度探す')}
      {button('枠を直す', () => {
        setMode('adjust');
        setCreatingField({ role: 'answer', question_id: assignment?.questions[0]?.id ?? null });
      })}
    </>, true);
  }
  if (failed) return line('解答欄を見つけられませんでした', <>{detect('もう一度探す')}{fix}</>, true);
  const added = addedFields(answer);
  if (added.length) {
    const here = added.find((f) => f.page === page);
    const first = here ?? added[0];
    return line(<>新しく足した枠（{added.length}件）を確かめてください{!here && `（${first.page}ページ）`}</>, <>
      {!here && button('見る', () => setPage(first.page))}
      {button('このままで確定', () => void confirmLayout(added.map((f) => f.id)))}
      {button('枠を直す', () => { setMode('adjust'); setPage(first.page); selectField(first.id); })}
    </>, true);
  }
  if (answer.layout_status === 'review') {
    return line('枠は未確認です。解答欄に合っていますか？', <>{button('このままで確定', () => void confirmLayout(null))}{fix}</>, true);
  }
  return null;
}

/** 添削の紙。全ページを縦に並べる。カードが入れ替わっても紙は動かない */
function PaperStage() {
  const { answer, project, key } = useCurrent();
  const page = useStudio((s) => s.page);
  const setPage = useStudio((s) => s.setPage);
  const pending = useStudio((s) => s.pending);
  const selectedIssueId = useStudio((s) => s.selectedIssueId);
  /** 解答解説を並べている時、カードは App が紙の外（狭い窓では解答解説の上）に出す */
  const card = useStudio((s) => !isReferenceOpen(s));
  const built = useStudio((s) => s.builds[key]?.last_success ?? null);
  const selectIssue = useStudio((s) => s.selectIssue);
  useLiveBuild();
  const notice = useNotice();
  const top = notice ? NOTICE : 0;
  const own = answer?.page_count ?? 1;
  /** 説明が紙に入りきらない時の、続きのページも並べる */
  const pageCount = Math.max(own, built?.page_count ?? 0);

  /** 紙の送りで決まったページ。ここから変わったら、外から頼まれたページなので紙を送る */
  const shown = useRef(page);
  const focusId = pending?.id ?? selectedIssueId;

  /** 開いている指摘の、下線の位置 */
  const spot = () => {
    const target = pending?.target ?? answer?.issues.find((i) => i.id === focusId)?.target;
    const field = target && answer?.fields.find((f) => f.id === target.field_id);
    if (!target || !field) return null;
    const first = [...target.spans].sort((a, b) => a.line - b.line)[0];
    return {
      page: field.page,
      y: first ? underlineY(field, first, first.x0) : field.box[1],
      x: first?.x0 ?? field.box[0],
      x1: first?.x1 ?? field.box[2],
    };
  };

  const v = usePdfViewport('answer', {
    place: key,
    pageCount,
    pageWidth: answer?.page_width_pt ?? 595,
    pageHeight: answer?.page_height_pt ?? 842,
    card,
    startPage: page,
    onPage: (n) => {
      if (n > own) return;      // 続きのページは、答案のページではない
      shown.current = n;
      if (n !== useStudio.getState().page) setPage(n);
    },
    anchor: spot,
  });

  /** 紙を押した時刻。紙の上で開いた指摘は見えているので、紙を動かさない */
  const pressedAt = useRef(-Infinity);
  const pressed = () => { pressedAt.current = performance.now(); };

  // 一覧やキーで選んだ指摘は、見える所まで寄せる。ページだけが変わったら、そのページの頭へ
  const seen = useRef({ place: '', focus: null as string | null });
  useLayoutEffect(() => {
    if (!v.ready) return;
    const opened = seen.current.place !== key;
    const picked = !!focusId && seen.current.focus !== focusId;
    const turned = !opened && shown.current !== page;
    seen.current = { place: key, focus: focusId };
    shown.current = page;
    // なぞったばかりの語は見えているので、紙を動かさない
    const byHand = performance.now() - pressedAt.current < 300;
    const at = picked && !byHand && !(pending && !pending.resumed) ? spot() : null;
    if (at) v.reveal(at, opened || turned ? 'auto' : smooth());
    // 別紙の題や答案を押して設問を開いた時も、見ている別紙から離れない
    else if (turned && !picked && !byHand) v.goTo(page);
  }, [key, page, focusId, v.ready]); // eslint-disable-line react-hooks/exhaustive-deps

  const stage = useRef<HTMLDivElement | null>(null);
  const { stageRef } = v;
  const bindStage = useCallback((el: HTMLDivElement | null) => {
    stage.current = el;
    stageRef(el);
  }, [stageRef]);

  // 手書きの欄だけを、窓の幅いっぱいに出す。解答解説を並べると紙が小さくなり、薄い字が読みにくいため
  const written = answer?.fields.filter((f) => f.role === 'answer' && !f.deleted) ?? [];
  // 左にある設問番号も入れる
  const x0 = Math.max(0, Math.min(...written.map((f) => f.box[0])) - 0.05);
  const x1 = Math.max(...written.map((f) => f.box[2]));
  const inked = (x1 - x0) * (answer?.page_width_pt ?? 595) * (96 / 72);
  const close = written.length ? clampZoom((v.stageWidth - (card ? CARD_SPACE : 0) - SIDE * 2) / inked) : null;
  const isBig = close !== null && v.toolbar.mode !== 'width' && v.toolbar.mode !== 'page' && Math.abs(v.scale - close) < 0.004;
  const big = useRef<{ x0: number } | null>(null);
  big.current = isBig ? { x0 } : null;
  const toggleBig = () => {
    if (isBig || close === null) { v.zoom('width'); return; }
    v.zoom(close);
    requestAnimationFrame(() => {
      const el = stage.current;
      const p = el?.querySelector('[data-page]');
      if (!el || !p) return;
      const b = p.getBoundingClientRect();
      el.scrollLeft += b.left + x0 * b.width - el.getBoundingClientRect().left - SIDE;
    });
  };
  const toggle = useRef(toggleBig);
  toggle.current = toggleBig;
  useEffect(() => {
    const press = () => toggle.current();
    window.addEventListener(ZOOM_WRITING, press);
    return () => window.removeEventListener(ZOOM_WRITING, press);
  }, []);

  // 講評を開いたら、生徒の一言と講評欄のあるページを見せる。紙の講評欄を押して開いた時は、もう見えている
  const notesOpen = useStudio((s) => s.notesOpen);
  useEffect(() => {
    if (!notesOpen || performance.now() - pressedAt.current < 300) return;
    const el = stage.current;
    const field = answer?.fields.find((f) => f.role === 'overall' && !f.deleted);
    const p = field && el?.querySelector<HTMLElement>(`[data-page="${field.page}"]`);
    if (!el || !field || !p) return;
    const r = el.getBoundingClientRect();
    const b = p.getBoundingClientRect();
    const top = b.top + field.box[1] * b.height - r.top;
    const bottom = b.top + field.box[3] * b.height - r.top;
    shown.current = field.page;
    if (top < 16 || bottom > r.height - 16) el.scrollTo({ top: el.scrollTop + Math.min(top - 16, bottom - r.height + 48), behavior: smooth() });
  }, [notesOpen]); // eslint-disable-line react-hooks/exhaustive-deps

  // 設問の行を押したら、その設問の欄へ送り、少しの間だけ欄を示す
  const [flash, setFlash] = useState<{ questionId: string; nonce: number } | null>(null);
  useEffect(() => {
    const jump = (e: Event) => {
      const questionId = (e as CustomEvent<string>).detail;
      const el = stage.current;
      const boxes = answer?.fields.filter((f) => f.role === 'answer' && !f.deleted && f.question_id === questionId)
        .sort((a, b) => a.page - b.page || a.box[1] - b.box[1]) ?? [];
      const p = boxes.length ? el?.querySelector<HTMLElement>(`[data-page="${boxes[0].page}"]`) : null;
      if (!el || !p) return;
      shown.current = boxes[0].page;
      const r = el.getBoundingClientRect();
      const b = p.getBoundingClientRect();
      const from = b.top + boxes[0].box[1] * b.height - r.top;
      const to = b.top + boxes[0].box[3] * b.height - r.top;
      const left = big.current ? { left: el.scrollLeft + b.left + big.current.x0 * b.width - r.left - SIDE } : {};
      if (from < 16 || to > r.height - 16) el.scrollTo({ top: el.scrollTop + from - JUMP_TOP, ...left, behavior: smooth() });
      else if (big.current) el.scrollTo({ ...left, behavior: smooth() });
      setFlash((last) => ({ questionId, nonce: (last?.nonce ?? 0) + 1 }));
    };
    window.addEventListener(JUMP_TO_QUESTION, jump);
    return () => window.removeEventListener(JUMP_TO_QUESTION, jump);
  }, [answer]);
  useEffect(() => {
    if (!flash) return;
    const t = window.setTimeout(() => setFlash(null), 1200);
    return () => window.clearTimeout(t);
  }, [flash]);

  // 紙の外（余白）を押したら、指摘から離れる。送りの棒は除く
  const outside = (e: PointerEvent<HTMLDivElement>) => {
    const el = e.currentTarget;
    const r = el.getBoundingClientRect();
    if (e.button !== 0 || (e.target as Element).closest('.paper')) return;
    if (e.clientX > r.left + el.clientWidth || e.clientY > r.top + el.clientHeight) return;
    // 点の「ほか」の欄に書きかけの数があれば、カードが閉じる前に決める
    const typing = document.activeElement;
    if (typing instanceof HTMLElement && typing.classList.contains('t3-other')) typing.blur();
    const s = useStudio.getState();
    s.leaveFinding();
    s.dismissOutside();
  };

  if (!answer) return null;
  return (
    <div className="relative h-full min-w-0 overflow-hidden">
      <PdfToolbar {...v.toolbar} writing={close === null ? undefined : { on: isBig, onClick: toggleBig }} />
      {notice && (
        <div role="status" className="absolute inset-x-0 flex items-center gap-2 px-3"
          style={{ top: BAR, height: NOTICE, zIndex: 5, fontSize: 12, borderBottom: '1px solid color-mix(in srgb, var(--t3-line) 60%, transparent)', background: 'var(--t3-bg)' }}>
          {notice}
        </div>
      )}
      <div ref={bindStage} className={`${v.stageClass} absolute inset-x-0 bottom-0`} style={{ top: BAR + top }}
        onPointerDownCapture={pressed} onPointerUpCapture={pressed} onPointerDown={outside}>
        <div style={v.pagesStyle}>
          {v.ready && Array.from({ length: pageCount }, (_, i) => i + 1).map((n) => (
            <div key={`${key}/${n}`} data-page={n} className="relative shrink-0" style={{ width: v.width, height: v.height }}>
              {n <= own ? <PageView page={n} width={v.width} /> : built && project && (
                <div className="paper t3-paper t3-sheet relative h-full w-full" title="続きのページ">
                  <PageImage src={urls.buildPage(project.id, answer.id, built.id, n, pageDpi(v.width))} alt={`続きのページ ${n}`} />
                  {(built.next_page ?? []).filter((p) => p.page === n).flatMap((p) => ([
                    { box: p.title, name: `next-title-${p.question_id}`, label: '題を書く' },
                    { box: p.answer, name: `transcript-${answer.fields.find((f) => f.role === 'answer' && !f.deleted && f.question_id === p.question_id && f.rows.length > 0 && f.content !== '空欄')?.id}`, label: '答案の文を打つ' },
                  ]).map(({ box, name, label }) => box && (
                    <button key={name} type="button" aria-label={label} title={label} className="t3-mark-box"
                      onClick={() => { useStudio.getState().openQuestion(p.question_id); focusField(name); }}
                      style={{ left: `${box[0] * 100}%`, top: `${box[1] * 100}%`, width: `${(box[2] - box[0]) * 100}%`, height: `${(box[3] - box[1]) * 100}%` }} />
                  )))}
                  {built.mark_boxes.filter((m) => m.page === n).map((m, i) => (
                    <button key={i} type="button" aria-label="この指摘を開く" onClick={() => selectIssue(m.issue_id)}
                      className={cx('t3-mark-box', selectedIssueId === m.issue_id && 'is-selected')}
                      style={{
                        left: `${m.box[0] * 100}%`, top: `${m.box[1] * 100}%`,
                        width: `${(m.box[2] - m.box[0]) * 100}%`, height: `${(m.box[3] - m.box[1]) * 100}%`,
                      }} />
                  ))}
                </div>
              )}
              {flash && answer.fields.filter((f) => f.role === 'answer' && !f.deleted && f.page === n && f.question_id === flash.questionId).map((f) => (
                <span key={`${f.id}/${flash.nonce}`} aria-hidden className="pointer-events-none absolute animate-pulse"
                  style={{
                    left: `${f.box[0] * 100}%`, top: `${f.box[1] * 100}%`,
                    width: `${(f.box[2] - f.box[0]) * 100}%`, height: `${(f.box[3] - f.box[1]) * 100}%`,
                    borderRadius: 4, background: 'rgb(24 24 27 / .08)',
                  }} />
              ))}
            </div>
          ))}
        </div>
      </div>
      {card && (
        // カードの上端は、いつも紙の頭にそろえる。知らせの1行が出たら、一緒に下がる
        <div className="pointer-events-none absolute inset-x-0 bottom-0" style={{ top, zIndex: 6 }}><WorkCard /></div>
      )}
    </div>
  );
}

export function AnswerCanvas() {
  const { answer } = useCurrent();
  return answer ? <PaperStage /> : <Loading />;
}
