/** 設問の行を開いた時の、短評と、別紙に載る題・答案の文。書いた短評は、その設問の下に刷られる */
import { useEffect, useRef, useState, type KeyboardEvent } from 'react';
import { api, urls } from '../api/client';
import { hasContent, useCurrent, useStudio } from '../store/studioStore';
import { FULL_MARK, fullMarkQuestions } from '../lib/fullMarks';
import { stampHint } from '../lib/stamps';
import { isBlank } from '../lib/paperScore';
import { isOwnTitle, markOf, questionName } from '../lib/labels';
import type { Field, Question } from '../types/contract';
import { AutoTextarea, Button, Input, cx } from '../ui';

export function QuestionNotes({ question: q }: { question: Question }) {
  const { answer, score, key } = useCurrent();
  const draft = useStudio((s) => s.commentDrafts[`${key}/${q.id}`]);
  const setComment = useStudio((s) => s.setComment);
  if (!answer) return null;
  const body = draft?.body ?? answer.comments.find((c) => c.question_id === q.id)?.body ?? '';
  const s = score?.questions.find((x) => x.question_id === q.id);
  const name = questionName(q, q.id);
  const hint = stampHint(s, isBlank(q, answer), body);
  return (
    <div className="t3-card-form is-inner">
      <label htmlFor={`comment-${q.id}`}>短評</label>
      <AutoTextarea id={`comment-${q.id}`} data-focus={`comment-body-${q.id}`} rows={1} className="is-short" aria-label={`${name}の短評`}
        placeholder="空でもかまいません" value={body} onChange={(e) => setComment(q.id, { body: e.target.value })} />
      {!!s && s.subtotal === s.max_points && !body && (
        <Button size="small" className="mt-1" style={{ fontSize: 12 }} onClick={() => setComment(q.id, { body: FULL_MARK })}>「{FULL_MARK}」を入れる</Button>
      )}
      {hint && <p className="t3-small mt-1.5 mb-0" style={{ color: 'var(--t3-muted)' }}>{hint}</p>}
      <NextPage question={q} />
    </div>
  );
}

/** 説明が続きのページに回る設問だけに出す。そのページに刷る題と、生徒の答案の文を書く。
 * 答案は、打たなければ手書きの切り抜きが載る。英文は読み取った下書きを薄く出し、欄に入ると本文になる */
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
  const [picked, setPicked] = useState<{ at: string; from: number; to: number } | null>(null);
  const fields = answer?.fields.filter((f) => f.role === 'answer' && !f.deleted && f.question_id === question.id && f.rows.length > 0 && f.content !== '空欄') ?? [];
  const textsOf = (f: Field) => drafts[`${key}/${f.id}`] ?? f.rows.map((r) => r.text);
  const typed = fields.some((f) => textsOf(f).some((t) => t !== null));
  const shown = !!built?.next_page?.some((n) => n.question_id === question.id) || !!built?.needs_transcription.includes(question.id) || typed;
  const pid = project?.id;
  const aid = answer?.id;
  useEffect(() => {
    if (!shown || !pid || !aid) return;
    let live = true;
    void api.readQuestion(pid, aid, question.id)
      .then((lines) => { if (live) setReading(Object.fromEntries(lines.map((l) => [`${l.field_id}/${l.line}`, l.text]))); })
      .catch(() => undefined);      // 読めなければ、下書きなしで打つ
    return () => { live = false; };
  }, [shown, pid, aid, question.id]);
  /** 欄に入ったら、その設問の空の行をまとめて下書きで埋める。1行ずつ入れ直させない */
  const accept = () => fields.forEach((f) => {
    if (textsOf(f).some((t) => t !== null)) return;
    f.rows.forEach((_, i) => { const got = reading[`${f.id}/${i}`]; if (got) setTranscript(f, i, got); });
  });
  useEffect(() => { if (box.current?.contains(document.activeElement) && document.activeElement?.hasAttribute('data-row')) accept(); }, [reading]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!shown || !answer || !project) return null;

  const saved = comment?.title ?? answer.comments.find((c) => c.question_id === question.id)?.title ?? '';
  const title = isOwnTitle(saved, question) ? saved : '';
  const next = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key !== 'Enter' || e.nativeEvent.isComposing || e.keyCode === 229) return;
    e.preventDefault();
    const all = [...(box.current?.querySelectorAll<HTMLInputElement>('input[data-row]') ?? [])];
    const to = all[all.indexOf(e.currentTarget) + 1];
    if (to) to.focus(); else e.currentTarget.blur();
  };
  return (
    <div ref={box} className="t3-next-page">
      <label htmlFor={`next-title-${question.id}`}>別紙の題</label>
      <Input id={`next-title-${question.id}`} data-focus={`next-title-${question.id}`} value={title} placeholder="空でもかまいません"
        onChange={(e) => setComment(question.id, { title: e.target.value })} />
      {fields.length > 0 && <span className="t3-next-label">別紙の「あなたの答案」</span>}
      {fields.map((f) => textsOf(f).map((t, i) => (
        <div key={`${f.id}/${i}`} className="t3-next-row">
          <RowPicture field={f} index={i} src={urls.page(project.id, answer.id, f.page, 144, answer.normalized_sha256)}
            ratio={answer.page_height_pt / answer.page_width_pt} />
          <Input data-row data-focus={i === 0 ? `transcript-${f.id}` : undefined} spellCheck={false}
            aria-label={`答案の${i + 1}行目`} value={t ?? ''} placeholder={reading[`${f.id}/${i}`] ?? '手書きのとおりに打つ'}
            onFocus={accept} onKeyDown={next} onChange={(e) => { setPicked(null); setTranscript(f, i, e.target.value); }}
            onSelect={(e) => {
              const { selectionStart: from, selectionEnd: to, value } = e.currentTarget;
              setPicked(from !== null && to !== null && value.slice(from, to).trim() && to - from < value.length ? { at: `${f.id}/${i}`, from, to } : null);
            }} onBlur={() => setPicked(null)} />
          {picked?.at === `${f.id}/${i}` && (() => {
            const here = answer.issues.filter((x) => x.target.field_id === f.id && x.target.spans.some((s) => s.line === i));
            return here.length > 0 && (
              <span ref={(el) => el?.scrollIntoView({ block: 'nearest' })} className="t3-underline-pick">選んだ所に下線
                {here.map((x) => (
                  <Button key={x.id} size="small" style={{ fontSize: 12 }} onPointerDown={(e) => e.preventDefault()} onMouseDown={(e) => e.preventDefault()}
                    onClick={() => { void useStudio.getState().underlineText(x.id, i, [picked.from, picked.to]); setPicked(null); }}>{markOf(score, x) || '指摘'}</Button>
                ))}
              </span>
            );
          })()}
        </div>
      )))}
      {fields.length > 0 && !typed && <p className="t3-small mt-1.5 mb-0" style={{ color: 'var(--t3-muted)' }}>打たなければ、手書きのまま載ります。</p>}
    </div>
  );
}

/** 答案の1行ぶんの切り抜き */
function RowPicture({ field, index, src, ratio }: { field: Field; index: number; src: string; ratio: number }) {
  const row = field.rows[index];
  const [x0, , x1] = field.box;
  const mid = (x0 + x1) / 2;
  const y0 = row.top[0] + row.top[1] * mid - 0.004;
  const y1 = row.bottom[0] + row.bottom[1] * mid + 0.006;
  const w = x1 - x0;
  return (
    <span aria-hidden className="t3-row-picture" style={{ aspectRatio: `${w} / ${(y1 - y0) * ratio}` }}>
      <img src={src} alt="" draggable={false} style={{ width: `${100 / w}%`, left: `${(-x0 / w) * 100}%`, top: `${(-y0 / (y1 - y0)) * 100}%` }} />
    </span>
  );
}

/** 満点で短評が空の設問に、まとめて1回で入れる。入れる設問がなければ出さない */
export function FillFullMarks({ className }: { className?: string }) {
  const { answer, assignment, score, key } = useCurrent();
  const drafts = useStudio((s) => s.commentDrafts);
  const unsaved = useStudio((s) => s.unsavedDrafts[key]);
  const fill = useStudio((s) => s.fillComments);
  if (!answer || !assignment) return null;
  const ids = fullMarkQuestions(assignment.questions, score,
    (id) => drafts[`${key}/${id}`]?.body ?? answer.comments.find((c) => c.question_id === id)?.body ?? '',
    new Set((unsaved ?? []).filter(hasContent).map((d) => d.question_id)));
  if (!ids.length) return null;
  return (
    <Button size="small" className={className} title={`「${FULL_MARK}」と入ります`} style={{ fontSize: 12 }} onClick={() => fill(ids, FULL_MARK)}>
      満点の{ids.length}問に短評を入れる
    </Button>
  );
}
