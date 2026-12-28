/** 添削の1ページ: 原本の画像 + なぞり・下線・つまみ */
import { useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react';
import { urls } from '../../api/client';
import { useStudio, type PendingIssue } from '../../store/studioStore';
import { clamp, reshapeSpans, spanTopY, underlineY, yAt } from '../../lib/geometry';
import { addedFields, deductionText, markOf, pointsOf } from '../../lib/labels';
import { printedPoints } from '../../lib/paperScore';
import type { Field, Nudge, Point, Target } from '../../types/contract';
import { MarkLayer, type PaperMark } from './MarkLayer';
import { AdjustLayer } from './AdjustLayer';
import { OutsidePrompt } from './OutsidePrompt';
import { InkLayer } from './InkLayer';
import { ScoreControls, selectOnPaper } from './ScoreControls';
import { SheetFields } from './SheetFields';
import { JUMP_TO_REST, freshness, nudgeKey, same } from '../../lib/ink';
import { JUMP_TO_QUESTION } from '../../lib/changedPlace';
import { readGesture, unitsIn, wordAt, pickWords, spansOf, snapArgs, sameRange, type Drag, type Picked } from '../../lib/pick';
import { useBuilding, usePaperOld } from '../../lib/liveBuild';
import { useUnmarked } from '../../lib/unmarked';
import { focusField } from '../../lib/focusCheck';
import { useShown } from '../../lib/heldMarks';
import { questionAt } from '../../lib/writingRoom';
import { movedTo, turnWhole } from '../../store/wholeField';
import { holdWhile, inOrder } from '../../lib/inOrder';
import { leaveField, withAhead } from '../../lib/typeAhead';
import { Button, Waiting, cx } from '../../ui';

export function pointIn(el: Element, clientX: number, clientY: number): Point {
  const r = el.getBoundingClientRect();
  return [clamp((clientX - r.left) / r.width, 0, 1), clamp((clientY - r.top) / r.height, 0, 1)];
}

/** なぞりの軌跡。丸で囲む・往復する動きも拾えるよう、通った点をすべて持つ */
/** 先端を基点にしたマーカーペン。読めない環境では I ビームになる */
const MARKER_CURSOR = `url("data:image/svg+xml,${encodeURIComponent(
  '<svg xmlns="http://www.w3.org/2000/svg" width="28" height="28" viewBox="0 0 28 28">'
  + '<path d="M4 24l2.2-6.6L18.6 5a2.6 2.6 0 0 1 3.7 0l.9.9a2.6 2.6 0 0 1 0 3.7L10.8 22z" fill="#71717b" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/>'
  + '<path d="M6.2 17.4l4.6 4.6L4 24z" fill="#0d0d0d"/></svg>',
)}") 4 24, text`;

/** 赤入れは、これだけ動いてから「つかんだ」とみなす（px）。元の場所からこれより近ければ、ぴったり戻す（pt） */
const GRAB = 4;
const HOME = 4;

/** 紙の上の短評を押した時の印（後ろに設問の番号） */
const NOTE = 'note:';
/** 「→8ページに続く」と「問1の続き」を押した時の印（後ろに設問の番号）。続きの所と、元の設問へ動く */
const LINKS = { rest: 'rest:', home: 'home:' };
/** 下線の両端の丸の半径（pt） */
const DOT = 3.6;

/** composed は、組むたびに変わる続きのページ。新しい絵に替わるまで、上の帯に「反映中」を出しておく */
export function PageImage({ src, alt, composed = false }: { src: string; alt: string; composed?: boolean }) {
  // 控えにある画像は描画の直後に読み終わるので、どの画像の結果かと一緒に覚える
  const [result, setResult] = useState<{ src: string; state: 'ok' | 'error' } | null>(null);
  const [retry, setRetry] = useState(0);
  const state = result?.src === src ? result.state : 'loading';
  // サーバーが戻ったら、読めなかった画像は自分で読み直す
  const reconnects = useStudio((s) => s.reconnects);
  const failed = useRef(false);
  failed.current = state === 'error';
  useEffect(() => {
    if (!failed.current) return;
    setResult(null);
    setRetry((n) => n + 1);
  }, [reconnects]);
  const late = composed && state === 'loading';
  useEffect(() => {
    if (!late) return;
    useStudio.setState((s) => ({ pagesLoading: s.pagesLoading + 1 }));
    return () => useStudio.setState((s) => ({ pagesLoading: s.pagesLoading - 1 }));
  }, [late]);
  return (
    <>
      <img src={retry ? `${src}&retry=${retry}` : src} alt={alt} draggable={false}
        className="absolute inset-0 h-full w-full select-none"
        loading={composed ? 'eager' : 'lazy'} onLoad={() => setResult({ src, state: 'ok' })} onError={() => setResult({ src, state: 'error' })} />
      {state === 'loading' && <div className="t3-on-paper absolute inset-0 grid place-items-center text-(--t3-muted)"><Waiting>ページを読み込み中</Waiting></div>}
      {state === 'error' && (
        <div className="t3-on-paper absolute inset-0 z-10 grid place-items-center content-center gap-2 text-(--t3-muted)">
          <p>ページの画像を読み込めませんでした。</p>
          <Button onClick={() => { setResult(null); setRetry(retry + 1); }}>もう一度読み込む</Button>
        </div>
      )}
    </>
  );
}

export function PageView({ width, page: ownPage }: {
  width: number;
  /** 省くと、いま見ているページ */
  page?: number;
}) {
  const { env, answer, assignment, score, project, key } = useShown();
  const seenPage = useStudio((s) => s.page);
  const page = ownPage ?? seenPage;
  /** 語の読み取りは、見ているページとその前後だけ頼む */
  const near = Math.abs(page - seenPage) <= 1;
  const mode = useStudio((s) => s.mode);
  const hidden = useStudio((s) => s.inkHidden);
  const inked = useStudio((s) => s.inks[key]);
  const build = useStudio((s) => s.builds[key]?.last_success);
  const current = useStudio((s) => s.builds[key]?.current?.status);
  const building = useBuilding();
  const buildFailed = useStudio((s) => !!s.buildError[key]) || current === 'failed';
  const issueDrafts = useStudio((s) => s.issueDrafts);
  const writingOverall = useStudio((s) => !!s.overallDrafts[key]);
  const pending = useStudio((s) => s.pending);
  const selectedId = useStudio((s) => s.selectedIssueId);
  const retargetId = useStudio((s) => s.retargetId);
  const activeQuestion = useStudio((s) => s.activeQuestionId);
  const unsaved = useStudio((s) => s.unsavedDrafts[key]);
  const offline = useStudio((s) => s.connection === 'offline');
  const openDraft = useStudio((s) => s.openDraft);
  const pageUnits = useStudio((s) => s.units[`${key}/${page}`]);
  const loadUnits = useStudio((s) => s.loadUnits);
  const snapSelection = useStudio((s) => s.snapSelection);
  const setRetarget = useStudio((s) => s.setRetarget);
  const startWholeField = useStudio((s) => s.startWholeField);
  const leaveFinding = useStudio((s) => s.leaveFinding);
  const selectIssue = useStudio((s) => s.selectIssue);
  const adjustTarget = useStudio((s) => s.adjustTarget);
  const unmarked = useUnmarked();
  const comments = useStudio((s) => s.commentDrafts);
  const outsidePage = useStudio((s) => s.outside?.page);

  const svg = useRef<SVGSVGElement>(null);
  /** 待たせた操作は、その時の画面の物で行う */
  const later = useRef<{ openMark: (id: string) => void; finish: (now: Drag) => void }>({ openMark: () => {}, finish: () => {} });
  const [drag, setDrag] = useState<Drag | null>(null);
  /** 離してから下線が決まるまで残す色と跡 */
  const [settling, setSettling] = useState<{ trace: Drag; picked: Picked | null } | null>(null);
  const [hover, setHover] = useState<Point | null>(null);
  /** 下線の端を動かしている形。離した後も、決まった形が届くまで出しておく */
  const [preview, setPreview] = useState<{ id: string; end: 'start' | 'end'; target: Target; held: { x: number; y: number } | null } | null>(null);

  /** つかんでいる赤い字。open は、動かさずに離した時に開く物 */
  const [grabbed, setGrabbed] = useState<{ key: string; open: string; x: number; y: number; dx: number; dy: number; moving: boolean } | null>(null);

  const revision = answer?.revision;
  useEffect(() => {
    if (near && answer && answer.layout_status !== 'detecting') void loadUnits(page);
  }, [near, key, page, revision, loadUnits, pageUnits === undefined]); // eslint-disable-line react-hooks/exhaustive-deps

  const pageFields = useMemo(
    () => answer?.fields.filter((f) => !f.deleted && f.page === page) ?? [],
    [answer, page],
  );

  const paperOld = usePaperOld();
  const settled = !paperOld && !buildFailed;
  const fresh = useMemo(() => (inked && answer ? freshness(inked.ink, answer, (id) => issueDrafts[`${key}/${id}`], settled) : null),
    [inked, answer, issueDrafts, key, settled]);

  if (!env || !answer || !project) return null;
  const W = answer.page_width_pt;
  const H = answer.page_height_pt;
  const height = width * (H / W);
  const dpi = width * (window.devicePixelRatio || 1) > 1320 ? 200 : 144;

  const detecting = answer.layout_status === 'detecting';
  /** まだ1度も赤入れが出ていない。最初の組版が届くまで、点の入る欄を示しておく */
  const firstInk = !inked && !hidden && !detecting && !buildFailed && !offline && answer.fields.some((f) => !f.deleted && f.role === 'answer');

  const added = new Set(addedFields(answer).map((f) => f.id));
  /** 「合っていますか？」と聞いている枠 */
  const asked = (f: Field) => added.has(f.id) || (answer.layout_status === 'review' && !added.size);
  const fieldById = (id: string) => answer.fields.find((f) => f.id === id);

  /** まだ保存していない指摘の点。保存した後と同じ書き方で出す */
  const draftPoints = (d: PendingIssue) => {
    const q = assignment?.questions.find((x) => x.id === d.question_id);
    return d.deduction === null || !q ? '' : printedPoints(q, answer, { ...d, deduction: d.deduction });
  };

  const marks: PaperMark[] = [];
  for (const issue of answer.issues) {
    // できたばかりの指摘は、送っている間に直した分が届くまで、書きかけの方が新しい
    const live = pending?.id === issue.id ? pending : null;
    const placedAt = live?.target ?? issue.target;
    const field = fieldById(placedAt.field_id);
    if (!field || field.page !== page) continue;
    marks.push({
      id: issue.id,
      field,
      target: preview?.id === issue.id ? preview.target : placedAt,
      mark: markOf(score, issue),
      points: pointsOf(score, issue) || deductionText(issue),
      selected: selectedId === issue.id || !!live,
      pending: false,
      needsCheck: issue.needs_position_check,
      inked: preview?.id !== issue.id && !!fresh?.placed.has(issue.id) && same(placedAt, issue.target),
    });
  }
  if (pending && !answer.issues.some((i) => i.id === pending.id)) {
    const field = fieldById(pending.target.field_id);
    if (field && field.page === page) {
      marks.push({
        id: pending.id,
        field,
        target: preview?.id === pending.id ? preview.target : pending.target,
        mark: '',
        points: draftPoints(pending),
        selected: true,
        pending: true,
        needsCheck: false,
        draft: pending.saving && offline ? '未保存' : undefined,
      });
    }
  }
  // 閉じた書きかけ・まだ届いていない指摘は、印を付けて紙に残す
  for (const d of unsaved ?? []) {
    if (d.id === pending?.id || answer.issues.some((i) => i.id === d.id)) continue;
    const field = fieldById(d.target.field_id);
    if (!field || field.page !== page) continue;
    marks.push({
      id: d.id,
      field,
      target: d.target,
      mark: '',
      points: draftPoints(d),
      selected: false,
      pending: false,
      needsCheck: false,
      draft: offline || (d.chosen && d.deduction !== null) ? '未保存' : '書きかけ',
    });
  }

  /** 講評は、書いた文が返却PDFの形で届くまで、書いたままを欄に出す */
  const overallLive = writingOverall || !inked || !same(inked.ink.snapshot.overall, answer.overall);

  const activeMark = marks.find((m) => m.selected);
  const handleTarget = activeMark && activeMark.target.type === 'spans' && activeMark.target.mark === 'underline' && activeMark.target.spans.length ? activeMark : null;

  const lines = pageUnits?.lines ?? [];
  const picking = drag ? pickWords(drag, lines, pageFields, width, height) : settling?.picked ?? null;
  const hovered = !drag && !settling && hover ? wordAt(lines, pageFields, hover, 0, false) : null;
  const lit = mode === 'annotate' ? picking ?? hovered : null;
  /** 語が決まらない所と、丸で囲んでいる間だけ、筆の跡を見せる */
  const stroke = drag ?? settling?.trace ?? null;
  const showStroke = !!stroke && stroke.path.length > 1 && (!picking || readGesture(stroke, width, height).loop);

  const fieldAt = (p: Point, margin: number): Field | undefined =>
    pageFields.find((f) => f.role === 'answer' && p[1] >= f.box[1] && p[1] <= f.box[3] && p[0] >= f.box[0] - margin && p[0] <= f.box[2]);

  const overField = hover ? fieldAt(hover, 0.05) : undefined;
  // 枠の外（印刷の英文のカッコなど）もなぞれるので、どこでも同じ筆にする
  const cursor = mode !== 'annotate' ? 'default'
    : retargetId ? 'crosshair'
    : drag || !overField ? MARKER_CURSOR
    : hover![0] < overField.box[0] ? 'pointer'
    : MARKER_CURSOR;

  const openMark = (id: string) => {
    const s = useStudio.getState();
    if (id.startsWith(LINKS.rest)) {
      window.dispatchEvent(new CustomEvent(JUMP_TO_REST, { detail: id.slice(LINKS.rest.length) }));
      return;
    }
    if (id.startsWith(LINKS.home)) {
      const question = id.slice(LINKS.home.length);
      s.openQuestion(question);
      window.dispatchEvent(new CustomEvent(JUMP_TO_QUESTION, { detail: question }));
      return;
    }
    if (id.startsWith(NOTE)) {      // 短評・点の行
      s.openQuestion(id.slice(NOTE.length));
      focusField(`comment-body-${id.slice(NOTE.length)}`);
      return;
    }
    if (id === (s.pending?.id ?? s.selectedIssueId)) return;
    leaveFinding();
    if (answer.issues.some((i) => i.id === id)) selectIssue(id, false);
    else openDraft(id);
  };

  /** その語に付いている指摘。いくつもあれば、押すたびに次へ移る */
  const marksAt = ({ field, units: [u] }: Picked) => marks.filter((m) => m.field.id === field.id && m.target.type === 'spans' && m.target.spans.some((s) =>
      s.line === u.line && Math.min(s.x1, u.x1) - Math.max(s.x0, u.x0) >= 0.5 * Math.min(s.x1 - s.x0, u.x1 - u.x0)));
  const markAt = (picked: Picked): string | null => {
    const here = marksAt(picked);
    if (!here.length) return null;
    return here[(here.findIndex((m) => m.selected) + 1) % here.length].id;
  };

  /** 「範囲を変える」。まだ保存していない指摘は、店を通さず対象だけを差し替える */
  const retarget = async (id: string, picked: Picked | null) => {
    const s = useStudio.getState();
    const p = s.pending;
    if (p?.id !== id) return false;
    if (!picked) {
      s.toast({ tone: 'info', message: '解答欄の中の語をなぞってください。' });
      return true;
    }
    // 欄全体だった指摘は、かぎ括弧ではなく下線にする
    const mark = p.target.type === 'field' ? 'underline' as const : p.target.mark;
    useStudio.setState({ pending: { ...movedTo(p, picked.field.question_id), target: { ...p.target, mark } } });
    setRetarget(null);
    await adjustTarget(id, { ...p.target, field_id: picked.field.id, type: 'spans', spans: spansOf(picked) }, false);
    return true;
  };

  const trace = (now: Drag, picked: Picked | null, another = false) => {
    const mark = { trace: now, picked, another };
    setSettling(mark);
    if (retargetId) inOrder(() => void holdWhile(settle(mark)));
    else withAhead(() => settle(mark));
  };
  const settle = async (mark: { trace: Drag; picked: Picked | null; another: boolean }) => {
    const { trace: now, picked } = mark;
    const g = readGesture(now, width, height);
    const unit = now.alt ? 'char' as const : 'auto' as const;
    const args = picked ? { page, ...snapArgs(picked), unit, another: mark.another } : { page, rect: g.rect, start: g.start, end: g.end, unit };
    try {
      const retargetId = useStudio.getState().retargetId;
      if (retargetId) {
        if (!(await retarget(retargetId, picked))) await snapSelection(args);
        return;
      }
      leaveFinding();
      await snapSelection(args);
      if (!picked && g.click) return;
      // なぞった所に前の指摘があっても、開かずに新しい指摘にする
      const s = useStudio.getState();
      if (s.selectedIssueId && s.keyGuard?.id === s.selectedIssueId) s.keyGuard.another?.();
      const made = useStudio.getState().pending;
      if (picked && made && !made.saving && !sameRange(made.target, picked) && made.target.field_id === picked.field.id) {
        await adjustTarget(made.id, { ...made.target, type: 'spans', spans: spansOf(picked) }, false);
      }
    } finally {
      setSettling((last) => (last === mark ? null : last));
    }
  };

  const down = (e: ReactPointerEvent<SVGSVGElement>, onMark: string | null = null) => {
    if (mode !== 'annotate' || e.button !== 0) return;
    e.preventDefault();
    leaveField();
    e.currentTarget.setPointerCapture(e.pointerId);
    setSettling(null);
    setDrag({ path: [pointIn(e.currentTarget, e.clientX, e.clientY)], alt: e.altKey, shift: e.shiftKey, onMark });
  };

  /** 赤い線の上からでもなぞれるよう、線が受け取る前に拾う */
  const downOnMark = (e: ReactPointerEvent<SVGSVGElement>) => {
    const at = (e.target as Element).closest<SVGElement>('.paper-mark')?.dataset;
    const id = at?.issue ?? (at?.question && (LINKS[at.link as keyof typeof LINKS] ?? NOTE) + at.question);
    if (!id || mode !== 'annotate' || e.button !== 0) return;
    e.stopPropagation();
    if (at?.grab && !retargetId && !e.shiftKey && !e.altKey) {
      e.preventDefault();
      leaveField();
      e.currentTarget.setPointerCapture(e.pointerId);
      setGrabbed({ key: at.grab, open: id, x: e.clientX, y: e.clientY, dx: 0, dy: 0, moving: false });
      return;
    }
    down(e, id);
  };

  const pull = (e: ReactPointerEvent<SVGSVGElement>) => {
    if (!grabbed) return false;
    const [dx, dy] = [e.clientX - grabbed.x, e.clientY - grabbed.y];
    if (grabbed.moving || Math.hypot(dx, dy) >= GRAB) setGrabbed({ ...grabbed, dx: (dx / width) * W, dy: (dy / height) * H, moving: true });
    return true;
  };

  const drop = () => {
    if (!grabbed) return false;
    setGrabbed(null);
    if (!grabbed.moving) {
      inOrder(() => { leaveField(); later.current.openMark(grabbed.open); });
      return true;
    }
    const at = grabbed.key.indexOf(':');
    const kind = grabbed.key.slice(0, at) as Nudge['kind'];
    const id = grabbed.key.slice(at + 1);
    const before = answer.nudges.find((n) => nudgeKey(n) === grabbed.key);
    const next = { dx: Math.round(((before?.dx ?? 0) + grabbed.dx) * 10) / 10, dy: Math.round(((before?.dy ?? 0) + grabbed.dy) * 10) / 10 };
    const home = Math.hypot(next.dx, next.dy) < HOME;
    useStudio.getState().moveInk({ kind, id, dx: home ? 0 : next.dx, dy: home ? 0 : next.dy });
    return true;
  };

  /** 下線の端を、いまの指の所まで動かした形 */
  const stretched = (held: NonNullable<typeof preview>, e: ReactPointerEvent<SVGSVGElement>) => {
    const field = fieldById(held.target.field_id);
    if (!field) return held;
    const spans = [...held.target.spans].sort((a, b) => a.line - b.line);
    const span = held.end === 'start' ? spans[0] : spans[spans.length - 1];
    const x = held.end === 'start' ? span.x0 : span.x1;
    const p = pointIn(e.currentTarget, e.clientX, e.clientY);
    // つまみは下線の位置にあるので、行の判定は少し上を見る
    const probe: Point = [p[0], p[1] - (underlineY(field, span, x) - spanTopY(field, span, x)) * 0.4];
    return { ...held, target: { ...held.target, spans: reshapeSpans(field, held.target, held.end, probe, lines) } };
  };

  /** 下線の端を離した。決まった形が届くまで、動かした形のまま待つ */
  const release = (e: ReactPointerEvent<SVGSVGElement>) => {
    if (!preview?.held) return false;
    if (Math.hypot(e.clientX - preview.held.x, e.clientY - preview.held.y) < 2) {      // 押しただけ
      setPreview(null);
      return true;
    }
    const last = { ...stretched(preview, e), held: null };
    setPreview(last);
    void adjustTarget(last.id, last.target, !e.metaKey).then(() => {
      // 同じ書き始めから2件目をなぞったつもりで、端の丸をつかんでいることがある。黙って変えない
      const s = useStudio.getState();
      if (answer.issues.some((i) => i.id === last.id)) s.toast({ tone: 'info', message: '下線の範囲を変えました', latestOnly: true, action: { label: '元に戻す', run: () => s.undo() } });
    }).finally(() => setPreview((now) => (now === last ? null : now)));
    return true;
  };

  const move = (e: ReactPointerEvent<SVGSVGElement>) => {
    if (mode !== 'annotate' || pull(e)) return;
    if (preview?.held) {
      setPreview(stretched(preview, e));
      return;
    }
    const el = e.currentTarget;
    if (!drag) {
      setHover(pointIn(el, e.clientX, e.clientY));
      return;
    }
    // 速く囲むと1回の通知に何点もまとまるので、間の点も拾う
    const native = e.nativeEvent;
    const events = native.getCoalescedEvents?.() ?? [];
    const points = (events.length ? events : [native]).map((x) => pointIn(el, x.clientX, x.clientY));
    const alt = e.altKey;
    setDrag((now) => now && { ...now, path: [...now.path, ...points], alt });
  };

  const up = (e: ReactPointerEvent<SVGSVGElement>) => {
    if (release(e) || drop() || !drag) return;
    const last = pointIn(e.currentTarget, e.clientX, e.clientY);
    const now: Drag = { ...drag, path: [...drag.path, last] };
    setDrag(null);
    setHover(last);
    // 前の操作を待つ間も、なぞった色は出しておく
    if (!readGesture(now, width, height).click) setSettling({ trace: now, picked: pickWords(now, lines, pageFields, width, height) });
    inOrder(() => {
      // 待つ間に押した F で、枠を直す画面に変わっていたら、なぞったことにしない
      if (useStudio.getState().mode !== 'annotate') { setSettling(null); return; }
      leaveField();
      later.current.finish(now);
    });
  };

  /** 押した・なぞった所に応じて動く。前の操作が済んだ後の画面で決める */
  const finish = (now: Drag) => {
    setSettling(null);
    const { click, end } = readGesture(now, width, height);
    const picked = pickWords(now, lines, pageFields, width, height);

    if (click && now.onMark && !retargetId && !now.shift) {
      openMark(now.onMark);
      return;
    }

    // ⇧ を押しながらなぞる・押すと、開いている指摘の範囲をそこまで伸ばす
    if (now.shift && picked && activeMark?.target.spans.length && activeMark.field.id === picked.field.id) {
      const { target, field } = activeMark;
      const all = [...target.spans, ...picked.units].sort((a, b) => a.line - b.line || a.x0 - b.x0);
      const lastLine = all[all.length - 1].line;
      const right = Math.max(...all.filter((u) => u.line === lastLine).map((u) => u.x1));
      const units = unitsIn(field, lines, now.alt).filter((u) =>
        (u.line > all[0].line || (u.line === all[0].line && u.x1 > all[0].x0 + 0.001))
        && (u.line < lastLine || (u.line === lastLine && u.x0 < right - 0.001)));
      if (units.length) void adjustTarget(activeMark.id, { ...target, spans: spansOf({ field, units }) }, false);
      return;
    }

    if (click) {
      const field = fieldAt(end, 0.05);
      // 欄の左の余白、または空欄をクリック → 欄全体
      if (field && (end[0] < field.box[0] + 0.004 || field.content === '空欄')) {
        if (retargetId) {
          turnWhole(field);
          return;
        }
        const kept = marks.find((m) => m.field.id === field.id && m.target.type === 'field');
        if (kept) openMark(kept.id);
        else {
          leaveFinding();
          startWholeField(field.id);
        }
        return;
      }
      // 語のない所を押したら、指摘から離れて、そこの設問を選ぶ。語の位置がまだ分からない欄は、サーバーに任せる
      if (!retargetId && !picked && (!field || lines.some((l) => l.field_id === field.id && l.units.length))) {
        leaveFinding();
        useStudio.getState().dismissOutside();
        const id = questionAt(answer.fields, page, end);
        if (id) selectOnPaper(id);
        return;
      }
    }

    // その語の指摘を開いたまま、同じ語をもう一度なぞったら、2件目を始める。押しただけなら、次の指摘へ移る
    const another = !click && !retargetId && !!picked && marksAt(picked).some((m) => m.selected);
    if (picked?.units.length === 1 && !retargetId && !another) {
      const id = markAt(picked);
      if (id) {
        openMark(id);
        return;
      }
    }
    trace(now, picked, another);
  };

  later.current = { openMark, finish };

  const handle = (which: 'start' | 'end') => {
    if (!handleTarget) return null;
    const { field, target, id } = handleTarget;
    const spans = [...target.spans].sort((a, b) => a.line - b.line);
    const span = which === 'start' ? spans[0] : spans[spans.length - 1];
    const x = which === 'start' ? span.x0 : span.x1;
    const y = underlineY(field, span, x);
    const top = spanTopY(field, span, x);
    const inner = Math.min(12, ((span.x1 - span.x0) * W) / 2);
    return (
      <g className="paper-handle" role="slider" tabIndex={0} aria-label={which === 'start' ? '下線の始まり' : '下線の終わり'}
        aria-valuenow={Math.round(x * 1000)}
        onPointerDown={(e) => {
          e.stopPropagation();
          e.preventDefault();
          // 丸は描き直しで消えることがあるので、紙の方で受け取る
          svg.current?.setPointerCapture(e.pointerId);
          setPreview({ id, end: which, target, held: { x: e.clientX, y: e.clientY } });
        }}
        onKeyDown={(e) => {
          if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
          e.preventDefault();
          e.stopPropagation();
          const step = (e.key === 'ArrowLeft' ? -1 : 1) * (e.shiftKey ? 5 : 1) / W;
          const next: Target = {
            ...target,
            spans: reshapeSpans(field, target, which, [x + step, (y + top) / 2], pageUnits?.lines ?? []),
          };
          void adjustTarget(id, next, false);
        }}>
        {/* つかめる所は、見える丸と、その下だけ。字の上に広げると、同じ書き始めから2件目をなぞった時に、1件目の端をつかむ */}
        <rect x={which === 'start' ? x * W - DOT : x * W - inner} y={y * H + 1 - DOT} width={DOT + inner} height={DOT + 9} fill="transparent" />
        <circle cx={x * W} cy={y * H + 1} r={DOT} className="handle-dot" />
      </g>
    );
  };

  return (
    <div className={"paper t3-paper relative shrink-0"} style={{ width, height }}>
      {/* 暗い画面で明るさを落とすのは紙と書き込みだけ。上に重ねる問いかけは落とさない */}
      <div className={"t3-sheet absolute inset-0"}>
        <PageImage src={urls.page(project.id, answer.id, page, dpi, answer.normalized_sha256)} alt={`原本 ${page} ページ`} />
        <svg ref={svg} viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none"
          className="absolute inset-0 h-full w-full touch-none" style={{ cursor }}
          onPointerDownCapture={downOnMark} onPointerDown={(e) => down(e)} onPointerMove={move} onPointerUp={up}
          onPointerCancel={() => { setDrag(null); setSettling(null); setGrabbed(null); setPreview((now) => (now?.held ? null : now)); }} onPointerLeave={() => setHover(null)}>
          {mode === 'annotate' && pageFields
            .filter((f) => asked(f) || (f.role === 'answer' && f.question_id === activeQuestion))
            .map((f) => (
              <rect key={f.id} x={f.box[0] * W} y={f.box[1] * H} width={(f.box[2] - f.box[0]) * W} height={(f.box[3] - f.box[1]) * H}
                className={asked(f) ? 'paper-field-ask' : 'paper-field-hint'} />
            ))}
          {lit?.units.map((u, i) => {
            const row = lit.field.rows[u.line];
            const top = yAt(row.top, u.x0) * H;
            const bottom = yAt(row.bottom, u.x0) * H;
            return (
              <rect key={i} x={u.x0 * W - 1} width={(u.x1 - u.x0) * W + 2}
                y={top} height={bottom - top} rx={2} className={picking ? 'word-lit' : 'word-hover'} />
            );
          })}
          {showStroke && (
            <polyline points={stroke!.path.map(([x, y]) => `${x * W},${y * H}`).join(' ')} fill="none" strokeWidth={7}
              strokeLinecap="round" strokeLinejoin="round" pointerEvents="none"
              className={cx('t3-trace', settling && !drag && 'animate-pulse')} />
          )}
          {firstInk && building && pageFields.filter((f) => f.role === 'score' || f.role === 'total').map((f) => (
            <rect key={f.id} x={f.box[0] * W} y={f.box[1] * H} width={(f.box[2] - f.box[0]) * W} height={(f.box[3] - f.box[1]) * H} rx={3} className="paper-wait" />
          ))}
          <g className={mode === 'adjust' ? 'pointer-events-none opacity-40' : undefined}>
            {!hidden && inked && build && fresh && (
              <InkLayer ink={inked.ink} page={page} build={build} env={env} fresh={fresh} selected={selectedId} hideOverall={overallLive} grabbed={grabbed?.moving ? grabbed : null} building={building} unmarked={unmarked}
                bodyOf={(id) => comments[`${key}/${id}`]?.body ?? answer.comments.find((c) => c.question_id === id)?.body ?? ''} />
            )}
            {!hidden && <MarkLayer marks={marks} answer={answer} onSelect={openMark} />}
          </g>
          {mode === 'annotate' && handle('start')}
          {mode === 'annotate' && handle('end')}
          {mode === 'adjust' && <AdjustLayer answer={answer} assignment={assignment} fields={pageFields} page={page} svg={svg} />}
        </svg>
      </div>
      {(detecting || firstInk) && (
        <div className="t3-on-paper pointer-events-none absolute inset-x-0 top-3 z-10 grid justify-items-center">
          <Waiting key={`${detecting}`}>{detecting ? '解答欄を探しています' : '赤入れを用意しています'}</Waiting>
        </div>
      )}
      {mode === 'annotate' && outsidePage === page && <OutsidePrompt width={width} height={height} />}
      {mode === 'annotate' && !hidden && <SheetFields page={page} width={width} live={overallLive} />}
      {mode === 'annotate' && !hidden && <ScoreControls page={page} width={width} height={height}
        printed={(id) => !!inked?.ink.pages[page - 1]?.texts.some((t) => t.subtotal === id)} />}
    </div>
  );
}
