/** 設問の行を開いた時の、短評と、別紙に載る題・答案の文。書いた短評は、その設問の下に刷られる */
import { useEffect, useRef, useState, type KeyboardEvent } from 'react';
import { api, urls } from '../api/client';
import { hasContent, useCurrent, useStudio } from '../store/studioStore';
import { FULL_MARK, fullMarkQuestions } from '../lib/fullMarks';
import { isStamped, losesFlower, stampHint, stampWord } from '../lib/stamps';
import { isBlank } from '../lib/paperScore';
import { useUnmarked } from '../lib/unmarked';
import { isOwnTitle, markOf, questionName } from '../lib/labels';
import type { Field, Question } from '../types/contract';
import { fieldsFromTop } from '../lib/fieldOrder';
import { transcriptHint } from '../lib/transcript';
import { AutoTextarea, Button, Input, Kbd, cx } from '../ui';

export function QuestionNotes({ question: q }: { question: Question }) {
  const { answer, assignment, score, key } = useCurrent();
  const drafts = useStudio((s) => s.commentDrafts);
  const draft = drafts[`${key}/${q.id}`];
  /** いまの内容で組んだ赤入れ。直した後、組み終わるまではない */
  const fresh = useStudio((s) => {
    const [build, inked] = [s.builds[key], s.inks[key]];
    return build?.up_to_date && inked && inked.id === build.last_success?.id && build.last_success.answer_revision === answer?.revision ? inked.ink : null;
  });
  const setComment = useStudio((s) => s.setComment);
  const unmarked = useUnmarked();
  /** 決まった文を入れるボタンを、一度出したか */
  const offered = useRef(false);
  if (!answer) return null;
  const body = draft?.body ?? answer.comments.find((c) => c.question_id === q.id)?.body ?? '';
  const s = score?.questions.find((x) => x.question_id === q.id);
  const name = questionName(q, q.id);
  const blank = isBlank(q, answer);
  const word = s ? stampWord(s, blank) : null;
  /** 予告した印が、刷られないと分かっている。採点が残る間は、点が変わるので予告しない */
  const never = unmarked.has(q.id) || q.items.some((i) => score?.ungraded_item_ids.includes(i.id))
    || (word === 'はなまる' ? losesFlower(q, assignment?.questions ?? [], answer.fields, score?.questions ?? [], (id) =>
      drafts[`${key}/${id}`]?.body ?? answer.comments.find((c) => c.question_id === id)?.body ?? '')
      : !!word && !!body.trim() && !!fresh && fresh.snapshot.comments[q.id] === body && !isStamped(fresh, q.id, word));
  const offer = !!s && s.subtotal === s.max_points && !body;
  if (offer) offered.current = true;
  const hint = never ? null : stampHint(s, blank, body);
  return (
    <div className="t3-card-form is-inner">
      <label htmlFor={`comment-${q.id}`}>短評</label>
      <AutoTextarea id={`comment-${q.id}`} data-focus={`comment-body-${q.id}`} rows={1} className="is-short" aria-label={`${name}の短評`}
        placeholder="空でもかまいません" value={body} onChange={(e) => setComment(q.id, { body: e.target.value })} />
      {/* 入れた後も場所を残す。消すと、押した所の下が動く */}
      {(offer || offered.current) && (
        <Button size="small" className="mt-1" style={{ fontSize: 12, visibility: offer ? undefined : 'hidden' }} onClick={() => setComment(q.id, { body: FULL_MARK })}>「{FULL_MARK}」を入れる</Button>
      )}
      {/* 点を変えて案内が出たり消えたりしても、下の物が動かないように、行の場所はいつも取る */}
      <p className="t3-small mt-1.5 mb-0" style={{ minHeight: '1lh', color: 'var(--t3-muted)' }}>{hint}</p>
      <NextPage question={q} />
    </div>
  );
}

/** 説明が続きのページに回る設問だけに出す。そのページに刷る題と、生徒の答案の文を書く。
 * 答案は、打たなければ手書きの切り抜きが載る。英文は読み取った下書きを薄く出し、人が1行ずつ認めた物だけを本文にする */
function NextPage({ question }: { question: Question }) {
  const { answer, project, score, key } = useCurrent();
  const drafts = useStudio((s) => s.transcriptDrafts);
  const comment = useStudio((s) => s.commentDrafts[`${key}/${question.id}`]);
  const built = useStudio((s) => s.builds[key]?.last_success ?? null);
  const setTranscript = useStudio((s) => s.setTranscript);
  const setComment = useStudio((s) => s.setComment);
  const [reading, setReading] = useState<Record<string, string>>({});
  const box = useRef<HTMLDivElement>(null);
  /** 打った文の中で選んでいる所 */
  const [picked, setPicked] = useState<{ field: string; line: number; from: number; to: number } | null>(null);
  const fields = fieldsFromTop(answer?.fields.filter((f) => f.role === 'answer' && !f.deleted && f.question_id === question.id && f.rows.length > 0 && f.content !== '空欄') ?? []);
  const textsOf = (f: Field) => drafts[`${key}/${f.id}`] ?? f.rows.map((r) => r.text);
  const typed = fields.some((f) => textsOf(f).some((t) => t !== null));
  const shown = !!built?.next_page?.some((n) => n.question_id === question.id) || !!built?.needs_transcription.includes(question.id) || typed;
  const pid = project?.id;
  const units = useStudio((s) => s.units);
  const loadUnits = useStudio((s) => s.loadUnits);
  const pages = [...new Set(fields.map((f) => f.page))].join();
  // 手書きの切り抜きを、枠の外の字まで広げるのに使う
  useEffect(() => { if (shown && pages) pages.split(',').forEach((n) => void loadUnits(Number(n))); }, [shown, pages, key, loadUnits]);
  const aid = answer?.id;
  useEffect(() => {
    if (!shown || !pid || !aid) return;
    let live = true;
    void api.readQuestion(pid, aid, question.id)
      .then((lines) => { if (live) setReading(Object.fromEntries(lines.map((l) => [`${l.field_id}/${l.line}`, l.text]))); })
      .catch(() => undefined);      // 読めなければ、下書きなしで打つ
    return () => { live = false; };
  }, [shown, pid, aid, question.id]);
  if (!shown || !answer || !project) return null;

  const saved = comment?.title ?? answer.comments.find((c) => c.question_id === question.id)?.title ?? '';
  const title = isOwnTitle(saved, question) ? saved : '';
  /** 空の行の Enter は、薄く出ている読み取りを認めてから次の行へ進む */
  const next = (e: KeyboardEvent<HTMLTextAreaElement>, take?: () => void) => {
    if (e.key !== 'Enter' || e.nativeEvent.isComposing || e.keyCode === 229) return;
    e.preventDefault();
    take?.();
    const all = [...(box.current?.querySelectorAll<HTMLTextAreaElement>('[data-row]') ?? [])];
    const to = all[all.indexOf(e.currentTarget) + 1];
    if (to) to.focus(); else e.currentTarget.blur();
  };
  const marked = picked ? answer.issues.filter((x) => x.target.field_id === picked.field && x.target.spans.some((s) => s.line === picked.line)) : [];
  const underlined = answer.issues.some((x) => x.question_id === question.id && x.target.type === 'spans' && x.target.mark === 'underline');
  return (
    <div ref={box} className="t3-next-page">
      <label htmlFor={`next-title-${question.id}`}>続きのページの題</label>
      <Input id={`next-title-${question.id}`} data-focus={`next-title-${question.id}`} value={title} placeholder="空でもかまいません"
        onChange={(e) => setComment(question.id, { title: e.target.value })} />
      {fields.length > 0 && <span className="t3-next-label">続きのページの「あなたの答案」</span>}
      {fields.map((f) => textsOf(f).map((t, i) => {
        const got = reading[`${f.id}/${i}`];
        const take = got && t === null ? () => setTranscript(f, i, got) : undefined;
        return (
          <div key={`${f.id}/${i}`} className="t3-next-row">
            <RowPicture field={f} index={i} extent={units[`${key}/${f.page}`]?.extents?.find((x) => x.field_id === f.id && x.line === i)?.x}
              others={answer.fields.filter((o) => !o.deleted && o.page === f.page && o.id !== f.id)} src={urls.page(project.id, answer.id, f.page, 144, answer.normalized_sha256)}
              ratio={answer.page_height_pt / answer.page_width_pt} />
            <div className={cx('t3-next-text', got && 'has-reading')}>
              {/* 読み取りの全部が見える高さを、認める前から取る */}
              <span aria-hidden className="t3-field">{(t ?? '').length > (got ?? '').length ? t : got}</span>
              <textarea rows={1} className="t3-field" data-row data-focus={i === 0 ? `transcript-${f.id}` : undefined} spellCheck={false}
                aria-label={`答案の${i + 1}行目`} value={t ?? ''} placeholder={got ?? '手書きのとおりに打つ'}
                onKeyDown={(e) => next(e, take)} onChange={(e) => { setPicked(null); setTranscript(f, i, e.target.value); }}
                onSelect={(e) => {
                  const { selectionStart: from, selectionEnd: to, value } = e.currentTarget;
                  setPicked(from !== null && to !== null && value.slice(from, to).trim() && to - from < value.length ? { field: f.id, line: i, from, to } : null);
                }} onBlur={() => setPicked(null)} />
              {take && (
                <Button size="small" variant="ghost" title="薄い字の読み取りを、この行に入れます" aria-label={`${i + 1}行目に読み取りを使う`}
                  onClick={(e) => { take(); e.currentTarget.parentElement?.querySelector('textarea')?.focus(); }}>使う<Kbd>↩</Kbd></Button>
              )}
            </div>
          </div>
        );
      }))}
      {/* 案内と、下線の直しは、いつも同じ高さの所に出す。押したとたんに欄が動くと、次の欄を押し損ねる */}
      {fields.length > 0 && (
        <div className="t3-next-foot">
          {picked && marked.length > 0 ? <>選んだ所に下線
            {marked.map((x) => (
              <Button key={x.id} size="small" className="px-1.5!" style={{ fontSize: 12 }} onPointerDown={(e) => e.preventDefault()} onMouseDown={(e) => e.preventDefault()}
                onClick={() => {
                  const text = (line: number) => fields.find((f) => f.id === picked.field)?.rows[line]?.text ?? '';
                  void useStudio.getState().underlineText(x.id, picked.field, x.target.spans.map(({ line, chars }) => (
                    { line, chars: line === picked.line ? [picked.from, picked.to] : chars ?? [0, text(line).length] })));
                  setPicked(null);
                }}>{markOf(score, x) || '指摘'}</Button>
            ))}
          </> : <span role="status">{transcriptHint(fields.map(textsOf)) || (underlined && '下線は、左の紙でなぞって直せます。')}</span>}
        </div>
      )}
    </div>
  );
}

/** 答案の1行ぶんの切り抜き */
function RowPicture({ field, index, extent, others, src, ratio }: {
  field: Field; index: number; src: string; ratio: number;
  /** 枠の外まで書いた字も入る左右。まだ分からない間は、枠のまま */
  extent?: [number, number];
  others: Field[];
}) {
  const row = field.rows[index];
  const [b0, , b1] = field.box;
  const [x0, x1] = [Math.min(b0, extent?.[0] ?? b0), Math.max(b1, extent?.[1] ?? b1)];
  const mid = (b0 + b1) / 2;
  const y0 = row.top[0] + row.top[1] * mid - 0.004;
  const y1 = row.bottom[0] + row.bottom[1] * mid + 0.006;
  const w = x1 - x0;
  return (
    <span aria-hidden className="t3-row-picture" style={{ aspectRatio: `${w} / ${(y1 - y0) * ratio}` }}>
      <img src={src} alt="" draggable={false} style={{ width: `${100 / w}%`, left: `${(-x0 / w) * 100}%`, top: `${(-y0 / (y1 - y0)) * 100}%` }} />
      {/* 広げた所に入る、得点欄や設問番号の角は隠す */}
      {w > b1 - b0 && others.filter(({ box: o }) => (o[0] > b1 || o[2] < b0) && o[0] < x1 && o[2] > x0 && o[1] < y1 && o[3] > y0).map((o) => (
        <i key={o.id} style={{ left: `${((o.box[0] - 0.002 - x0) / w) * 100}%`, width: `${((o.box[2] - o.box[0] + 0.004) / w) * 100}%`,
          top: `${((o.box[1] - 0.002 - y0) / (y1 - y0)) * 100}%`, height: `${((o.box[3] - o.box[1] + 0.004) / (y1 - y0)) * 100}%` }} />
      ))}
    </span>
  );
}

/** 満点で短評が空の設問に、まとめて1回で入れる。入れる設問がなくなっても、下の欄が動かないように、押せない形で残す */
export function FillFullMarks({ className }: { className?: string }) {
  const { answer, assignment, score, key } = useCurrent();
  const drafts = useStudio((s) => s.commentDrafts);
  const unsaved = useStudio((s) => s.unsavedDrafts[key]);
  const fill = useStudio((s) => s.fillComments);
  const unmarked = useUnmarked();
  if (!answer || !assignment) return null;
  const ids = fullMarkQuestions(assignment.questions, score,
    (id) => drafts[`${key}/${id}`]?.body ?? answer.comments.find((c) => c.question_id === id)?.body ?? '',
    new Set([...unmarked, ...(unsaved ?? []).filter(hasContent).map((d) => d.question_id)]));
  return (
    <Button size="small" className={className} disabled={!ids.length} title={`「${FULL_MARK}」と入ります`} style={{ fontSize: 12 }} onClick={() => fill(ids, FULL_MARK)}>
      満点の{ids.length}問に短評を入れる
    </Button>
  );
}
