/** 点と設問。紙の右上に浮く。設問を押すと一覧の下に項目が開き、紙の得点欄と同じボタンで付けられる。
 * どの設問も、押すと短評を書ける。いちばん下の「講評」から、講評と氏名を書く */
import { useEffect, useRef, type CSSProperties } from 'react';
import { ChevronDown } from 'lucide-react';
import { useCurrent, useStudio } from '../store/studioStore';
import { deductionText, markOf, pointsOf, questionName } from '../lib/labels';
import { markedTotal, questionPoints, ungradedNote } from '../lib/paperScore';
import { JUMP_TO_QUESTION } from '../lib/changedPlace';
import { useUnmarked } from '../lib/unmarked';
import { charCount } from '../lib/onAnswer';
import { joinOverall } from '../lib/overallText';
import { focusField } from '../lib/focusCheck';
import { openWhole } from '../store/wholeField';
import { ItemChoices, RightChoice, isDeducted } from './canvas/ScoreControls';
import { FillFullMarks, QuestionNotes } from './QuestionNotes';
import type { Question } from '../types/contract';
import { Button, CardRow, CardSection, CardTotal, FloatingCard } from '../ui';

/** 解答解説の上に置く時の形。浮かせず、列の幅いっぱいに置く */
const DOCKED: CSSProperties = {
  position: 'static', width: 'auto', maxHeight: 'none', minHeight: 0, border: 0, borderRadius: 0, background: 'none', backdropFilter: 'none',
};

function Items({ question }: { question: Question }) {
  const { answer, score, key } = useCurrent();
  const drafts = useStudio((s) => s.unsavedDrafts[key]);
  const selectIssue = useStudio((s) => s.selectIssue);
  if (!answer) return null;
  if (question.method === '減点') {
    // 指摘・白紙の設問は、点がもう決まっている
    if (isDeducted(question, answer, drafts)) return null;
    return (
      <div style={{ padding: '0 10px 8px' }}>
        <div className="t3-item-row"><span>正しい<span className="t3-num" style={{ color: 'var(--t3-muted)' }}>　{question.max_points}点</span></span>
          <span className="t3-item-cells"><RightChoice question={question} /></span></div>
      </div>
    );
  }
  return (
    <div style={{ padding: '0 10px 8px' }}>
      {question.items.map((item) => {
        // 指摘を付けた項目は、点もその指摘が決める
        const used = answer.issues.filter((i) => i.item_id === item.id);
        return (
          <div key={item.id} className="t3-item-row">
            <span>{item.label}<span className="t3-num" style={{ color: 'var(--t3-muted)', whiteSpace: 'nowrap' }}>　{item.points}点</span></span>
            <span className="t3-item-cells">
              {used.length ? used.map((i) => (
                <Button key={i.id} size="small" className="t3-num" style={{ fontSize: 12 }} title="この指摘を開く" onClick={() => selectIssue(i.id)}>
                  {markOf(score, i) || '指摘'} {pointsOf(score, i) || deductionText(i)}
                </Button>
              )) : <ItemChoices question={question} item={item} name={item.label} />}
            </span>
          </div>
        );
      })}
    </div>
  );
}

/** 解答解説の上の「合計」の行。押すと、下に設問の一覧が開く */
function TotalToggle({ score, max, note, open, onClick }: { score: number; max: number; note: string; open: boolean; onClick: () => void }) {
  const part = max > 0 ? Math.min(1, Math.max(0, score / max)) : 0;
  return (
    <button type="button" className="t3-card-row" aria-expanded={open} title={open ? '設問の一覧をたたむ' : '設問の一覧を開く'} onClick={onClick}>
      <span className="t3-card-row-label">合計</span>
      <span className="t3-card-track" aria-hidden><span style={{ width: `${part * 100}%` }} /></span>
      <span className="t3-card-total">{score}<span> / {max}{note && `・${note}`}</span></span>
      <ChevronDown aria-hidden className="t3-fold-mark" />
    </button>
  );
}

/** docked: 解答解説の上に置く時。解答解説を広く見せるため、listOpen でなければ「合計」の1行だけにする */
export function FloatingScoreCard({ docked = false, listOpen = false, onToggleList }: {
  docked?: boolean; listOpen?: boolean; onToggleList?: () => void;
}) {
  const { answer, assignment, score, key } = useCurrent();
  const active = useStudio((s) => s.activeQuestionId);
  const open = useStudio((s) => s.cardQuestionId);
  const overall = useStudio((s) => s.overallDrafts[key]);
  const info = useStudio((s) => s.answerDrafts[key]);
  const unmarked = useUnmarked();
  // 低い列では一覧を送って見るので、開いた設問の行を見える所へ寄せる
  const row = useRef<HTMLButtonElement>(null);
  useEffect(() => { row.current?.scrollIntoView({ block: 'nearest' }); }, [open, listOpen]);
  if (!answer || !assignment) return null;

  const folds = docked && !!onToggleList;
  /** 解答解説の上では、書いている間その設問の行だけを残し、解答解説を押し下げない。もう一度押すと一覧へ戻る */
  const only = folds && listOpen && open;
  const press = (id: string) => {
    // 押した設問は必ず開く。1行だけにしている時に、その行を押したら一覧へ戻る
    useStudio.getState().openQuestion(only ? null : id);
    useStudio.getState().setActiveQuestion(id);
    window.dispatchEvent(new CustomEvent(JUMP_TO_QUESTION, { detail: id }));
  };

  const total = { score: markedTotal(score, unmarked), max: score?.max_points ?? assignment.max_points, note: ungradedNote(score, assignment.questions, unmarked) };
  const written = charCount(joinOverall(overall ?? answer.overall));
  const named = !!(info?.student ?? answer.student).name.trim();
  /** 開いた設問の中身。一覧の途中に挟むと下の行がずれて押し間違えるので、一覧の下に出す */
  const opened = (!folds || listOpen) ? assignment.questions.find((q) => q.id === open) : undefined;

  return (
    <FloatingCard aria-label="点と設問" style={docked ? DOCKED : undefined} head={
      <CardSection>
        {folds ? <TotalToggle {...total} open={listOpen && !only} onClick={only ? () => useStudio.getState().openQuestion(null) : onToggleList} /> : <CardTotal {...total} />}
      </CardSection>
    } pinned={(!folds || listOpen) && !only ? (
      <CardSection>
        <CardRow label="講評・氏名" value={!named && written ? '氏名がまだ' : written ? `${written}字` : 'まだ'}
          onClick={() => { useStudio.getState().openNotes(true); focusField(named || !written ? 'overall-text' : 'student-name'); }} />
      </CardSection>
    ) : undefined} below={opened && (
      <>
        {!only && (
          <div className="t3-card-row mt-1 px-[18px]!">
            <span className="t3-card-row-label text-(--t3-ink)">{questionName(opened, opened.id)}</span>
            <span className="t3-card-row-value">{unmarked.has(opened.id) ? 'まだ' : questionPoints(score, opened)}</span>
          </div>
        )}
        <div className="px-2"><Items question={opened} /></div>
        <Button size="small" className="mx-4.5 mb-2 self-start" style={{ fontSize: 12 }} onClick={() => openWhole(answer, key, opened.id)}>答案全体への指摘</Button>
        <div className="px-2"><QuestionNotes key={opened.id} question={opened} /></div>
      </>
    )}>
      {(!folds || listOpen) && <CardSection heading={only ? undefined : '設問'}>
        {assignment.questions.filter((q) => !only || q.id === open).map((q) => {
          return (
            <CardRow key={q.id} ref={open === q.id ? row : undefined} label={questionName(q, q.id)} value={unmarked.has(q.id) ? 'まだ' : questionPoints(score, q)}
              on={open === q.id} aria-current={active === q.id || undefined} onClick={(e) => {
                // マウスで押した後は手を離し、続けて Enter で短評へ移れるようにする
                if (e.detail) e.currentTarget.blur();
                press(q.id);
              }} />
          );
        })}
        {!only && <FillFullMarks className="mx-2.5 mt-1.5" />}
      </CardSection>}
    </FloatingCard>
  );
}

/** 手書きの欄を大きく出す・戻す（Z）。受けるのは AnswerCanvas */
export const ZOOM_WRITING = 'tensaku:zoom-writing';
