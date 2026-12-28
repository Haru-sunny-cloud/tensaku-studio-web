/**
 * 指摘を書くカード（デザイン指示 6章）。流れは「なぞる → 点 → 文を書く → 次をなぞる」。
 * 「確定」は置かない。点が決まった時から、書いた分だけ自動で保存する。
 * ふだん使わない欄は「…」の「くわしく書く」に入れておく。
 */
import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react';
import { Check as Tick, Ellipsis, X } from 'lucide-react';
import { keyOf, useCurrent, useStudio } from '../../store/studioStore';
import { useShown } from '../../lib/heldMarks';
import { turnWhole } from '../../store/wholeField';
import { useBuilding } from '../../lib/liveBuild';
import { markOf, pointsOf, questionName } from '../../lib/labels';
import { printedPoints, questionPoints } from '../../lib/paperScore';
import { readableCheck } from '../../lib/buildError';
import { blankTexts } from '../../lib/missingText';
import type { Check, IssueKind, IssueText, Target } from '../../types/contract';
import { Button, FloatingCard, IconButton, Input, Menu, Select } from '../../ui';
import { focusEnd, handedText } from '../../lib/typeAhead';
import { FindingText } from './FindingText';
import { ScoreButtons, asksRow, notify, openFinding, pointOf, usePointKeys, whenDigitReleased } from './ScoreButtons';

/** 専用の表示がある警告（未入力は下端の状態、位置の確認は対象の下に出す） */
const SHOWN_ELSEWHERE = ['ISSUE_TEXT_MISSING', 'POSITION_CHECK_REQUIRED', 'SPAN_OVERLAP'];

const LABEL: CSSProperties = { display: 'block', margin: '14px 0 6px', color: 'var(--t3-muted)', fontSize: 12, lineHeight: '16px', fontWeight: 500 };
const SMALL: CSSProperties = { fontSize: 12, lineHeight: '18px' };
const NOTE: CSSProperties = { ...SMALL, margin: '8px 0 0', color: 'var(--t3-muted-on-gray)' };
const WARN: CSSProperties = { ...NOTE, color: 'var(--t3-warn)' };
const WRAP: CSSProperties = { display: 'flex', flexWrap: 'wrap', gap: 4 };

/** この指摘の「直す」。組版で分かった分は、いまの内容で組んだ結果のときだけ足す。字数などの軽い確認は、書いている途中に出さない */
function useIssueChecks(id: string): Check[] {
  const { env, key } = useCurrent();
  const build = useStudio((s) => s.builds[key]);
  const composed = build?.up_to_date ? build.last_success?.checks ?? [] : [];
  const seen = new Set<string>();
  return [...(env?.checks ?? []), ...composed].map(readableCheck)
    .filter((c) => {
      const once = `${c.code}|${c.message}`;
      if (c.severity !== 'stop' || c.where.issue_id !== id || SHOWN_ELSEWHERE.includes(c.code) || seen.has(once)) return false;
      seen.add(once);
      return true;
    });
}

/** 「うっかり」「判読できない」の付け外し。「…」から選ぶ */
export function toggleKind(kind: 'うっかり' | '判読できない') {
  const open = openFinding();
  if (!open) return;
  const s = useStudio.getState();
  const { pending, issue, id, row } = open;
  const saved = s.project && s.answerId ? s.kindDrafts[`${keyOf(s.project.id, s.answerId)}/${id}`] : undefined;
  const now = pending?.kind ?? saved ?? issue!.kind;
  const next: IssueKind = now === kind ? '通常' : kind;
  const points = pointOf(pending, issue);
  notify(id, null);
  // 点を引かない指摘は「判読できない」か「減点なし」だけなので、ほかへ変えると1点から付け直す
  if (points === 0 && next !== '判読できない') notify(id, `${open.question.method === '減点' ? '\u22121 ' : '1点落とした形'}にしました。点を選び直せます`);
  if (!pending) {
    s.setKind(next);
    return;
  }
  if (next === '判読できない' && points === null) {
    // 点を選ばなければ、引かずに残す
    if (!row) return;
    // 引かずに残すと、その項目は満点になる。もう付いている点は変えない
    if (asksRow(open, row.max)) {
      notify(id, `「${row.label}」はもう点が付いています。付ける行を選びます`);
      return;
    }
    useStudio.setState({ pending: { ...pending, kind: next, deduction: 0, item_id: row.itemId, section_id: row.sectionId } });
    s.createIssue();
    return;
  }
  useStudio.setState({ pending: { ...pending, kind: next, deduction: points === 0 && next !== '判読できない' ? 1 : pending.deduction } });
}

let handledNonce = 0;
const LINK = { padding: 0, border: 0, background: 'none', color: 'var(--t3-warn)', font: 'inherit', textDecoration: 'underline', textUnderlineOffset: 2, cursor: 'pointer' } as const;

/** 保存はできたのに紙や返却PDF に出せない時の、続きの一言。押すと直す所へ移る */
function useNotPrinted(id: string): ReactNode {
  const { env, answer, score, key } = useShown();
  const failed = useStudio((s) => !!s.buildError[key] || s.builds[key]?.current?.status === 'failed');
  const { selectIssue, toggleBottom } = useStudio.getState();
  const overlap = env?.checks.find(({ code, where: w }) => code === 'SPAN_OVERLAP' && (w.issue_id === id || w.other_issue_id === id));
  if (overlap) {
    const { issue_id, other_issue_id } = overlap.where;
    const other = answer!.issues.find((i) => i.id === (issue_id === id ? other_issue_id : issue_id));
    if (other) {
      return <button type="button" style={LINK} title={overlap.fix} onClick={() => selectIssue(other.id)}>{markOf(score, other) || 'ほかの指摘'}と下線が重複</button>;
    }
  }
  return failed && <button type="button" style={LINK} onClick={() => toggleBottom(true, 'stops')}>紙に反映できません</button>;
}

/** 「くわしく書く」を開いていた指摘。列へ移っても、書きかけの欄が閉じないようにする */
let openedMore: string | null = null;

export function FindingForm() {
  const { answer, assignment, key } = useCurrent();
  const pending = useStudio((s) => s.pending);
  const selectedId = useStudio((s) => s.selectedIssueId);
  const draft = useStudio((s) => (selectedId ? s.issueDrafts[`${key}/${selectedId}`] : undefined));

  const issue = answer?.issues.find((i) => i.id === selectedId) ?? null;
  if (!answer || !assignment || (!pending && !issue)) return null;
  const id = pending?.id ?? issue!.id;
  const questionId = pending?.question_id ?? issue!.question_id;
  if (!assignment.questions.some((q) => q.id === questionId)) {
    return <FloatingCard aria-label="指摘"><p style={{ ...NOTE, margin: 12 }}>この指摘の設問が見つかりません。</p></FloatingCard>;
  }
  return <Body key={id} id={id} text={pending?.text ?? draft ?? issue!.text} unsaved={!!draft} />;
}

function Body({ id, text, unsaved }: { id: string; text: IssueText; unsaved: boolean }) {
  const { answer, assignment, score, key } = useShown();
  const pending = useStudio((s) => s.pending);
  const issue = answer?.issues.find((i) => i.id === id) ?? null;
  const focusRequest = useStudio((s) => s.focusRequest);
  const retargeting = useStudio((s) => s.retargetId === id);
  const guarded = useStudio((s) => s.keyGuard?.id === id && s.keyGuard.bumped > 0);
  const kindDraft = useStudio((s) => s.kindDrafts[`${key}/${id}`]);
  const offline = useStudio((s) => s.connection === 'offline' || s.connection === 'restoring');
  const failed = useStudio((s) => s.saveState === 'error');
  const inflight = useStudio((s) => s.inflight > 0);
  const notice = usePointKeys((s) => (s.notice?.issueId === id ? s.notice.text : null));
  const actions = useStudio.getState();
  const words = useRef<HTMLTextAreaElement>(null);
  const more = useRef<HTMLDetailsElement>(null);
  const [moreOpen, setMoreOpen] = useState(() => openedMore === id);
  const [menuAt, setMenuAt] = useState<HTMLElement | null>(null);
  const [targetText, setTargetText] = useState<string | null>(null);
  const checks = useIssueChecks(id);

  const question = assignment!.questions.find((q) => q.id === (pending?.question_id ?? issue!.question_id))!;
  const title = questionName(question, question.id);
  const kind: IssueKind = pending?.kind ?? kindDraft ?? issue!.kind;
  const target = pending?.target ?? issue!.target;
  const targetName = target.text || (target.type === 'field' ? '答案全体' : '');
  const field = answer!.fields.find((f) => f.id === target.field_id);
  const deduction = pointOf(pending, issue);
  const itemId = pending ? pending.item_id : issue!.item_id;
  const sectionId = pending ? pending.section_id : issue!.section_id;
  /** 紙に刷られるのと同じ記号と点 */
  const mark = issue ? markOf(score, issue) : '';
  const printed = deduction === null ? '' : (!pending && issue && pointsOf(score, issue)) || printedPoints(question, answer!, { id, item_id: itemId, kind, deduction });
  const normal = kind === '通常';
  const careless = kind === 'うっかり';
  const unreadable = kind === '判読できない';

  // 点が決まったら入力欄へ。数字キーは、離すまで待つ
  useEffect(() => {
    if (focusRequest.target !== 'corrected' || focusRequest.nonce <= handledNonce) return;
    handledNonce = focusRequest.nonce;
    whenDigitReleased(() => focusEnd(words.current));
  }, [focusRequest]);

  const setTarget = (next: Target) => {
    if (pending) useStudio.setState({ pending: { ...pending, target: next } });
    else void actions.patchSelected({ target: next });
  };
  const write = (patch: Partial<IssueText>) => {
    notify(id, null);
    actions.setText(patch);
  };

  const missing = blankTexts(kind, text)[0]?.label;

  /** 警告の頭に付く「問1（ア）: 」は、カードの見出しと同じなので省く */
  const withoutName = (m: string) => (m.startsWith(title) ? m.replace(/^[^:]*: /, '') : m);

  const storage = useStudio((s) => s.storage);
  const building = useBuilding();
  const notPrinted = useNotPrinted(id);

  const status = (): ReactNode => {
    if (retargeting) return '新しい範囲をなぞる';
    if (notice) return notice;
    if (guarded) return '変えるときは点を押します';
    if (deduction === null) return '点がまだです';
    const unsent = unsaved || !!pending;
    if (offline && unsent) return '未保存・つながったら保存します';
    if (missing) return `${missing}がまだです`;
    if (unsent) return failed && !inflight ? '保存できませんでした' : '';
    if (storage) return '';      // 保存できていないことは、上の帯で言っている
    return inflight ? '' : <><Tick aria-hidden style={{ width: 14, height: 14, strokeWidth: 2 }} /><span>保存しました{notPrinted ? <>・{notPrinted}</> : building && '・紙に反映中'}</span></>;
  };

  const unsure = pending?.snap.confidence === 'low';
  const handMoved = target.type === 'spans' && target.spans.some((s) => s.manual);
  const chosenItem = question.items.find((i) => i.id === itemId);
  // 閉じていても、点に関わる物が中に入っていると分かるようにする
  const inside = question.method === '減点' && chosenItem ? '基準の項目' : '';

  const openMore = (open: boolean) => {
    if (more.current) more.current.open = open;
  };
  const indent = (label: string) => <span style={{ paddingLeft: 24 }}>{label}</span>;

  return (
    <FloatingCard aria-label="指摘" data-finding-form
      footer={<>
        <span role="status" style={{ display: 'inline-flex', alignItems: 'center', gap: 4, minWidth: 0 }}>{status()}</span>
        <span style={{ flex: 1 }} />
        {retargeting && field && target.type === 'spans' && <Button size="small" style={{ fontSize: 12 }} onClick={() => turnWhole(field)}>答案全体にする</Button>}
        <IconButton label="ほかの操作" aria-haspopup="menu" aria-expanded={!!menuAt} on={!!menuAt}
          onClick={(e) => setMenuAt(menuAt ? null : e.currentTarget)}><Ellipsis aria-hidden /></IconButton>
        {menuAt && (
          <Menu anchor={menuAt} label="ほかの操作" onClose={() => setMenuAt(null)} items={[
            { label: 'うっかり', checked: careless, onSelect: () => toggleKind('うっかり') },
            { label: '判読できない', checked: unreadable, onSelect: () => toggleKind('判読できない') },
            'line',
            { label: indent(retargeting ? '範囲を変えるのをやめる' : '範囲を変える'), onSelect: () => actions.setRetarget(retargeting ? null : id) },
            { label: indent('消す'), onSelect: () => actions.deleteIssue(pending ? undefined : id) },
            'line',
            { label: 'くわしく書く', checked: moreOpen, onSelect: () => openMore(!moreOpen) },
            { label: indent('設問と配点を直す…'), onSelect: () => actions.setModal('assignment') },
          ]} />
        )}
      </>}>
      <div style={{ padding: 12 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, height: 28, margin: '-4px -4px 0 0' }}>
          <span style={{ flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', fontWeight: 500 }}>
            {title}{mark}{printed && <span className="t3-num" style={{ fontWeight: 400 }}>　{printed}</span>}
          </span>
          <span className="t3-num" style={{ marginRight: 4, color: 'var(--t3-muted)', fontSize: 12, lineHeight: '16px' }}>{questionPoints(score, question)}</span>
          <IconButton label="閉じる" shortcut="Esc" onClick={() => actions.leaveFinding()}><X aria-hidden /></IconButton>
        </div>
        {/* 手書きで語を読み取れない時は、出す物がないので行ごと出さない */}
        {(targetName || careless || unreadable) && (
          <div style={{ marginTop: 2, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={target.text || undefined}>
            {target.text || <span style={{ color: 'var(--t3-muted)' }}>{targetName}</span>}
            {(careless || unreadable) && <span style={{ color: 'var(--t3-muted)', fontSize: 12 }}>{targetName && '　'}{kind}</span>}
          </div>
        )}
        {unsure && <p style={NOTE}>位置がずれていたら、下線の両端の丸を引いて直せます。</p>}
        {issue?.needs_position_check && (
          <div style={{ ...WARN, display: 'flex', alignItems: 'center', gap: 8 }}>
            <span style={{ flex: 1 }}>行が変わりました。下線の位置を確かめてください。</span>
            <Button size="small" style={{ fontSize: 12 }} onClick={() => void actions.patchSelected({ target: issue.target })}>これでよい</Button>
          </div>
        )}

        <div className="t3-finding-body">
        <ScoreButtons issueId={id} question={question} kind={kind} deduction={deduction} itemId={itemId} sectionId={sectionId} fieldId={target.field_id} />

        <div className="min-w-0">
        {unreadable ? <p style={{ ...NOTE, marginTop: 14 }}>紙には「判読できない字は採点しません。」と入ります。</p> : (
          <>
            <div style={{ height: 14 }} />
            <FindingText ref={words} kind={kind} text={text} first={handedText(id)} onWrite={write} />
          </>
        )}

        {checks.length > 0 && (
          <div role="status">
            {checks.map((c) => <p key={`${c.code}|${c.message}`} style={WARN}>{withoutName(c.message)}{c.fix && ` ${c.fix}`}</p>)}
          </div>
        )}

        {/* 開くのは「…」から。「直す」で中の欄へ飛んだ時は、focusCheck が開く */}
        <details ref={more} open={moreOpen} onToggle={(e) => {
          const { open } = e.currentTarget;
          setMoreOpen(open);
          openedMore = open ? id : openedMore === id ? null : openedMore;
        }}>
          <summary style={moreOpen || inside ? { ...LABEL, marginBottom: 0, cursor: 'pointer' } : { display: 'none' }}>
            くわしく書く{!moreOpen && inside && `（${inside}）`}
          </summary>
          <label style={LABEL} htmlFor="finding-target">対象の語句</label>
          <Input id="finding-target" value={targetText ?? target.text} placeholder={target.type === 'field' ? '答案全体' : ''}
            onChange={(e) => (pending ? actions.setPendingTargetText(e.target.value) : setTargetText(e.target.value))}
            onBlur={() => {
              if (targetText === null) return;
              if (!issue || targetText === issue.target.text) {
                setTargetText(null);
                return;
              }
              // 返事が来るまでは打った字を出したままにする（古い値に戻さない）
              const typed = targetText;
              void actions.patchSelected({ target: { ...issue.target, text: typed, text_source: typed ? 'manual' : null } })
                .then((ok) => { if (ok) setTargetText((last) => (last === typed ? null : last)); });
            }} />
          {pending && (unsure || !target.text) && pending.snap.text_candidates.length > 0 && (
            <div style={{ ...WRAP, marginTop: 6 }}>
              {pending.snap.text_candidates.slice(0, 4).map((c, i) => (
                <Button key={i} size="small" style={{ fontSize: 12 }} onClick={() => actions.setPendingTargetText(c.text)}>{c.text}</Button>
              ))}
            </div>
          )}

          {question.method === '減点' && question.items.length > 0 && (
            <>
              <span style={LABEL}>基準の項目</span>
              <Select aria-label="基準の項目" style={{ width: '100%' }} value={itemId ?? ''} onChange={(v) => actions.setItem(v || null)}
                options={[{ value: '', label: '該当なし（追加の減点）' }, ...question.items.map((i) => ({ value: i.id, label: `${i.label}（${i.points}点）` }))]} />
            </>
          )}
          {pending && pending.snap.alternatives.length > 0 && (
            <>
              <span style={LABEL}>範囲の候補（Tab キーでも替わります）</span>
              <div style={WRAP}>
                {[{ label: '自動' }, ...pending.snap.alternatives].map((a, i) => (
                  <Button key={i} size="small" aria-pressed={pending.altIndex === i - 1}
                    style={{ fontSize: 12, ...(pending.altIndex === i - 1 ? { borderColor: 'var(--t3-ink)', background: 'var(--t3-press)' } : {}) }}
                    onClick={() => actions.chooseAlternative(i - 1)}>{a.label}</Button>
                ))}
              </div>
            </>
          )}
          {target.type === 'spans' && (
            <div style={{ ...WRAP, marginTop: 14 }}>
              <Button size="small" style={{ fontSize: 12 }} onClick={() => setTarget({ ...target, mark: target.mark === 'bracket' ? 'underline' : 'bracket' })}>
                {target.mark === 'bracket' ? '下線にする' : 'かぎ括弧にする'}
              </Button>
              {handMoved && (
                <Button size="small" style={{ fontSize: 12 }}
                  onClick={() => setTarget({ ...target, spans: target.spans.map((s) => ({ ...s, manual: false, underline_offset: null })) })}>
                  下線の高さを自動に戻す
                </Button>
              )}
            </div>
          )}
        </details>
        </div>
        </div>
      </div>
    </FloatingCard>
  );
}
