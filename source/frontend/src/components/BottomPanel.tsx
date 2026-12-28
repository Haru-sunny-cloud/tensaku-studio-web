/** 下のパネル。紙の下だけに出る。指摘・直す所（ふだんは2つ）と、「…」から出す点の内訳 */
import { useState, type ReactNode } from 'react';
import { ChevronRight, CircleAlert, Ellipsis, List, Sigma, X } from 'lucide-react';
import { hasContent, useCurrent, useStudio, type BottomTab, type PendingIssue } from '../store/studioStore';
import { deductionText, markOf, pointsOf, questionName, sortIssues } from '../lib/labels';
import { markedTotal, printedPoints, questionPoints, ungradedNote } from '../lib/paperScore';
import { useShown } from '../lib/heldMarks';
import { useUnmarked } from '../lib/unmarked';
import { readableCheck } from '../lib/buildError';
import { namedMissing } from '../lib/focusCheck';
import { groupChecks, type ShownCheck } from '../lib/groupChecks';
import { blankTexts } from '../lib/missingText';
import { sectionOf, hasTypedItems } from '../lib/assignmentDraft';
import type { Check, IssueKind, IssueText } from '../types/contract';
import { jumpTo, useAllChecks } from './bottom/Reports';
import { blockedChecks } from './ExportDialog';
import { IconButton, Menu } from '../ui';

const NONE: PendingIssue[] = [];

/** 直す所。上の帯の件数と、このパネルの件数を同じにするため、ここだけで数える */
export function useToFix() {
  const { env, answer, key } = useCurrent();
  const own = useAllChecks();
  const job = useStudio((s) => s.exportJob);
  const unsaved = useStudio((s) => s.unsavedDrafts[key]) ?? NONE;
  // 書き出しで初めて分かった止めも足す（書き出しの窓の件数と合わせる）
  const seen = new Set(own.map((c) => `${c.code}|${c.message}`));
  const extra = env ? blockedChecks(job, env.answer.id, env.answer.revision).map(readableCheck) : [];
  const checks = [...own, ...extra.filter((c) => !seen.has(`${c.code}|${c.message}`))];
  const stops = groupChecks(checks.filter((c) => c.severity === 'stop'));
  /** 点がまだの書きかけ。保存されていないので、答案の指摘には入っていない */
  const drafts = unsaved.filter((d) => hasContent(d) && !answer?.issues.some((i) => i.id === d.id));
  const undecided = drafts.filter((d) => d.deduction === null);
  return { stops, warns: checks.filter((c) => c.severity !== 'stop'), drafts, undecided, count: stops.length + undecided.length };
}

const ROW = 'grid min-h-7 w-full cursor-pointer grid-cols-[64px_72px_52px_minmax(0,1fr)] items-center gap-3 rounded-md px-2 text-left text-[12px] leading-4';
const HOVER = 'hover:bg-(--t3-row-hover)';
const MUTED = 'text-(--t3-muted-on-gray)';

function FindingRow({ on, name, section, points, mark, kind, text, target, missing, onOpen }: {
  on: boolean; name: string; section: string; points: string; mark: string; kind: IssueKind; text: IssueText;
  target: string; missing: string | undefined; onOpen: () => void;
}) {
  // 区分も項目もない課題では、空の列を置かない
  const divided = !!useCurrent().assignment?.questions.some((q) => q.sections.length || hasTypedItems(q));
  const fix = text.corrected || (text.on_answer_auto ? '' : text.on_answer);
  return (
    <button type="button" aria-current={on || undefined} onClick={onOpen} className={`${ROW} ${divided ? '' : 'grid-cols-[64px_52px_minmax(0,1fr)]!'} ${on ? 'bg-(--t3-row-picked)' : HOVER}`}>
      <span className="truncate" title={name}>{name}</span>
      {divided && <span className={`truncate ${MUTED}`} title={section}>{section}</span>}
      <span className="t3-num truncate">{points}</span>
      <span className="truncate">
        {mark && <span className={MUTED}>{mark}　</span>}
        {fix || (!text.why && target && `“${target}”`)}
        {kind !== '通常' && <span className={MUTED}>　{kind}</span>}
        {text.why && <span className={MUTED}>　{text.why.split('\n')[0]}</span>}
        {missing && <span className="text-(--t3-warn)">　{missing}がまだです</span>}
      </span>
    </button>
  );
}

const DraftRow = ({ draft }: { draft: PendingIssue }) => {
  const { assignment, answer } = useCurrent();
  const on = useStudio((s) => s.pending?.id === draft.id);
  const openDraft = useStudio((s) => s.openDraft);
  const q = assignment?.questions.find((x) => x.id === draft.question_id);
  return (
    <FindingRow on={on} name={questionName(q, draft.question_id)} section={sectionOf(q, draft)} mark="" kind={draft.kind} text={draft.text}
      points={draft.deduction === null || !q || !answer ? '' : printedPoints(q, answer, { ...draft, deduction: draft.deduction })}
      target={draft.target.text ?? ''} missing={draft.deduction === null ? '点' : blankTexts(draft.kind, draft.text)[0]?.label}
      onOpen={() => openDraft(draft.id)} />
  );
};

const Empty = ({ children }: { children: ReactNode }) => <p className="p-2 text-[12px] text-(--t3-muted)">{children}</p>;

/** 指摘を1件1行で並べる。押すと紙のその場所へ移り、カードに開く */
function FindingRows({ drafts }: { drafts: PendingIssue[] }) {
  const { answer, assignment, score, key } = useShown();
  const texts = useStudio((s) => s.issueDrafts);
  const kinds = useStudio((s) => s.kindDrafts);
  const selected = useStudio((s) => s.selectedIssueId);
  if (!answer) return null;
  if (!answer.issues.length && !drafts.length) return <Empty>まだありません。直したい語の上をなぞると、ここに並びます。</Empty>;
  const issues = sortIssues(answer.issues, assignment)
    .sort((a, b) => markOf(score, a).localeCompare(markOf(score, b), 'ja'));

  const open = (id: string) => {
    // 枠を直している間は、指摘のカードが出ない
    if (useStudio.getState().mode === 'adjust') useStudio.getState().setMode('annotate');
    useStudio.getState().selectIssue(id);
  };
  return (
    <>
      {issues.map((i) => {
        const q = assignment?.questions.find((x) => x.id === i.question_id);
        const text = texts[`${key}/${i.id}`] ?? i.text;
        const kind = kinds[`${key}/${i.id}`] ?? i.kind;
        return (
          <FindingRow key={i.id} on={selected === i.id} name={questionName(q, i.question_id)} section={sectionOf(q, i)}
            points={pointsOf(score, i) || deductionText(i)} mark={markOf(score, i)} kind={kind} text={text} target={i.target.text ?? ''}
            missing={blankTexts(kind, text)[0]?.label} onOpen={() => open(i.id)} />
        );
      })}
      {drafts.map((d) => <DraftRow key={d.id} draft={d} />)}
    </>
  );
}

/** 確認1件。押すと、直す欄へ移る */
function CheckRow({ check }: { check: ShownCheck }) {
  const { answer, assignment, score } = useShown();
  const c = namedMissing(check);
  const issue = answer?.issues.find((i) => i.id === c.where.issue_id);
  const id = issue?.question_id ?? c.where.question_id;
  const place = (check.count ?? 0) > 1 ? '全体' : id ? `${questionName(assignment?.questions.find((q) => q.id === id), id)}${issue ? markOf(score, issue) : ''}`
    : c.where.page ? `${c.where.page}ページ` : '全体';
  return (
    <button type="button" className={`${ROW} ${HOVER} grid-cols-[136px_minmax(0,1fr)]! py-1.5`} onClick={() => void jumpTo(c)}>
      <span className="truncate" title={place}>{place}</span>
      {/* 場所は左に出すので、文の頭の「問1（ア）: 」は省く */}
      <span>{issue ? c.message.replace(/^[^:]*: /, '') : c.message}{c.fix && <span className={MUTED}>　{c.fix}</span>}</span>
    </button>
  );
}

/** 書き出しを止める物を先に、軽い確認は件数にたたんで出す */
function FixRows({ stops, warns, undecided }: { stops: ShownCheck[]; warns: Check[]; undecided: PendingIssue[] }) {
  const answerId = useStudio((s) => s.answerId);
  return (
    <>
      {!stops.length && !undecided.length && <Empty>書き出しを止める所はありません。</Empty>}
      {undecided.map((d) => <DraftRow key={d.id} draft={d} />)}
      {stops.map((c, i) => <CheckRow key={`${c.code}-${i}`} check={c} />)}
      {warns.length > 0 && (
        <details key={answerId} className="group">
          <summary className={`flex h-7 cursor-pointer list-none items-center gap-1 px-2 text-[12px] ${MUTED} [&::-webkit-details-marker]:hidden`}>
            確認 {warns.length}件（このままでも書き出せます）
            <ChevronRight size={14} aria-hidden className="shrink-0 stroke-2 transition-transform group-open:rotate-90" />
          </summary>
          {warns.map((c, i) => <CheckRow key={`${c.code}-${i}`} check={c} />)}
        </details>
      )}
    </>
  );
}

/** 設問ごとの点と、基準の項目・区分ごとの内訳。点の値はサーバーの物だけを使う */
function ScoreRows() {
  const { answer, assignment, score } = useCurrent();
  const setActive = useStudio((s) => s.setActiveQuestion);
  const unmarked = useUnmarked();
  const note = ungradedNote(score, assignment?.questions ?? [], unmarked);
  if (!answer || !score) return <Empty>点はまだ計算されていません。</Empty>;
  return (
    <>
      <p className="px-2 py-1.5 text-[12px] leading-4">
        <span className="t3-num">合計 <b className="font-semibold">{markedTotal(score, unmarked)}</b> / {score.max_points}{note && `・${note}`}</span>
        {score.warnings.map((w, i) => <span key={i} className="block text-(--t3-warn)">{w}</span>)}
      </p>
      {score.questions.map((sq) => {
        const q = assignment?.questions.find((x) => x.id === sq.question_id);
        const deducting = q?.method === '減点';
        const blanks = answer.issues.filter((i) => i.question_id === sq.question_id && i.category === '白紙');
        // 設問ごと白紙のときは、区分に分けない
        const sections = blanks.some((i) => !i.section_id) ? [] : (q?.sections ?? []).map((section) => {
          const blank = blanks.some((i) => i.section_id === section.id);
          const sum = sq.items.reduce((n, entry) => {
            const of = q?.items.find((i) => i.id === entry.item_id)?.section_id
              ?? answer.issues.find((i) => i.extra_id === entry.item_id)?.section_id;
            return of === section.id ? n + (deducting ? Math.max(0, -entry.points) : entry.points) : n;
          }, 0);
          const max = section.max_points;
          const open = sq.items.some((entry) => score.ungraded_item_ids.includes(entry.item_id)
            && q?.items.find((i) => i.id === entry.item_id)?.section_id === section.id);
          return {
            id: section.id,
            name: section.name,
            point: open ? 'まだ' : `${blank || deducting ? '−' : ''}${blank ? max : Math.min(sum, max)} / ${max}`,
            note: blank ? '白紙'
              : sum > max ? `上限で止まりました（指摘の合計 ${deducting ? '−' : ''}${sum}）`
                : deducting && sum === max && max > 0 ? '上限に達しています' : '',
          };
        });
        return (
          <button key={sq.question_id} type="button" className={`${ROW} ${HOVER} grid-cols-[64px_72px_minmax(0,1fr)]! items-start! py-1.5`} onClick={() => setActive(sq.question_id)}>
            <span className="truncate">{questionName(q, sq.question_id)}</span>
            <span className="t3-num">{unmarked.has(sq.question_id) ? 'まだ' : q && sq.items.some((i) => score.ungraded_item_ids.includes(i.item_id)) ? questionPoints(score, q) : sq.display || `${sq.subtotal} / ${sq.max_points}`}</span>
            <span className="flex flex-wrap gap-x-4 gap-y-1">
              {sections.map((s) => (
                <span key={s.id} className="t3-num">{s.name} {s.point}{s.note && <span className={s.note === '白紙' ? MUTED : 'text-(--t3-warn)'}>　{s.note}</span>}</span>
              ))}
              {sq.items.map((i) => (
                <span key={i.item_id} className={MUTED}>
                  {q?.items.find((x) => x.id === i.item_id)?.label ?? '追加の指摘'} {score.ungraded_item_ids.includes(i.item_id) ? 'まだ'
                    : <>{i.discretionary ? '点を調整' : i.result} <span className="t3-num">{i.display ?? i.points}</span></>}
                </span>
              ))}
            </span>
          </button>
        );
      })}
    </>
  );
}

function Tab({ on, onClick, children }: { on: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button type="button" role="tab" aria-selected={on} onClick={onClick}
      className={`t3-num inline-flex h-6 cursor-pointer items-center gap-1 rounded-md pr-2 pl-1.5 text-[12px] hover:text-(--t3-ink) [&>svg]:size-3.5 [&>svg]:stroke-2 ${on ? 'bg-(--t3-hover) text-(--t3-ink)' : 'text-(--t3-muted)'}`}>
      {children}
    </button>
  );
}

export function BottomPanel() {
  const { answer } = useCurrent();
  const toggleBottom = useStudio((s) => s.toggleBottom);
  const { stops, warns, drafts, undecided, count } = useToFix();
  const chosen = useStudio((s) => s.layout.bottomTab);
  // 直す所も確認も0件なら、そのタブは出さず、指摘の一覧を見せる
  const tab = chosen === 'stops' && !count && !warns.length ? 'issues' : chosen;
  const [at, setAt] = useState<HTMLElement | null>(null);
  const show = (next: BottomTab) => toggleBottom(true, next);
  return (
    <section aria-label="指摘の一覧" className="flex h-full min-h-0 flex-col px-3 py-2">
      <div className="mb-1.5 flex shrink-0 items-center gap-0.5">
        <div role="tablist" aria-label="一覧の中身" className="flex min-w-0 flex-1 gap-0.5">
          <Tab on={tab === 'issues'} onClick={() => show('issues')}><List aria-hidden />指摘 {(answer?.issues.length ?? 0) + drafts.length}</Tab>
          {(count > 0 || warns.length > 0) && (
            <Tab on={tab === 'stops'} onClick={() => show('stops')}><CircleAlert aria-hidden />{count ? `直す所 ${count}` : `確認 ${warns.length}`}</Tab>
          )}
          {tab === 'scores' && <Tab on onClick={() => show('scores')}><Sigma aria-hidden />点の内訳</Tab>}
        </div>
        <IconButton label="ほかの一覧" className="size-6!" aria-haspopup="menu" aria-expanded={!!at} on={!!at}
          onClick={(e) => setAt(at ? null : e.currentTarget)}><Ellipsis aria-hidden /></IconButton>
        {at && <Menu anchor={at} label="ほかの一覧" onClose={() => setAt(null)} items={[{ label: '点の内訳', checked: tab === 'scores', onSelect: () => show(tab === 'scores' ? 'issues' : 'scores') }]} />}
        <IconButton label="閉じる" className="size-6!" onClick={() => toggleBottom(false)}><X aria-hidden /></IconButton>
      </div>
      <div role="tabpanel" className="t3-scroll min-h-0 flex-1">
        {tab === 'scores' ? <ScoreRows /> : tab === 'stops' ? <FixRows stops={stops} warns={warns} undecided={undecided} /> : <FindingRows drafts={drafts} />}
      </div>
    </section>
  );
}
