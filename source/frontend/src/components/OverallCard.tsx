/** 講評・氏名のカード。答案の講評欄を押すか、カードの「講評」の行から開く。書いた文は、そのまま紙の講評欄に出る */
import { useEffect, useState } from 'react';
import { X } from 'lucide-react';
import { api } from '../api/client';
import { emptyOverall, useCurrent, useStudio } from '../store/studioStore';
import { charCount } from '../lib/onAnswer';
import { editOverall, joinOverall } from '../lib/overallText';
import type { OverallComment, OverallMeasure } from '../types/contract';
import { AutoTextarea, FloatingCard, IconButton, Input } from '../ui';
import { showField } from '../lib/showField';

const HINT = '生徒の一言への応答、よくできた点、誤りやすい点、改善方法、次回への励ましなどを、続けて書きます。';

/** 返却PDFの講評欄に入るか。書く手が止まってから測る */
function useMeasure(overall: OverallComment): OverallMeasure | null {
  const { answer, project } = useCurrent();
  const [measure, setMeasure] = useState<OverallMeasure | null>(null);
  const signature = JSON.stringify(overall);
  const pid = project?.id;
  const aid = answer?.id;
  useEffect(() => {
    if (!pid || !aid) return;
    let alive = true;
    const t = window.setTimeout(() => {
      api.measureOverall(pid, aid, JSON.parse(signature) as OverallComment)
        .then((m) => { if (alive) setMeasure(m); })
        .catch(() => { if (alive) setMeasure(null); });
    }, 300);
    return () => { alive = false; window.clearTimeout(t); };
  }, [pid, aid, signature]);
  return measure;
}

export function OverallCard() {
  const { answer, key } = useCurrent();
  const info = useStudio((s) => s.answerDrafts[key]);
  const draft = useStudio((s) => s.overallDrafts[key]);
  const { setAnswerInfo, setOverall, openNotes } = useStudio.getState();
  const overall = draft ?? answer?.overall ?? emptyOverall();
  const measure = useMeasure(overall);
  /** 「まとめた形」では、道具が続きのページを指す言い方を言いかえて刷る（engine の まとめた形.講評の言い方） */
  const reworded = useStudio((s) => s.settings?.return_form === 'まとめた形' && !s.builds[key]?.last_success?.degraded)
    && joinOverall(overall).match(/続きのページの例|続きのページ/g);
  if (!answer) return null;
  const student = info?.student ?? answer.student;
  const over = measure?.overflow ? measure.lines - measure.capacity : 0;
  return (
    <FloatingCard aria-label="講評・氏名" data-notes-form footer={over > 0
      ? <span role="status" className="t3-warn">講評欄に入りません。あと{over}行けずってください</span>
      : <span role="status" className="t3-num">{charCount(joinOverall(overall))}字{measure && `・講評欄 ${measure.lines} / ${measure.capacity}行`}</span>}>
      <div className="t3-card-form">
        <div className="t3-card-title"><span>講評・氏名</span>
          <IconButton label="閉じる" shortcut="Esc" onClick={() => openNotes(false)}><X aria-hidden /></IconButton></div>
        <label htmlFor="overall-text">講評</label>
        <AutoTextarea id="overall-text" data-focus="overall-text" className="is-tall" placeholder={HINT} value={joinOverall(overall)} onFocus={() => showField('overall')}
          onChange={(e) => setOverall(editOverall(overall, e.target.value))} />
        {reworded && <p role="status" className="t3-card-note">紙では{[...new Set(reworded)].map((x) => `「${x}」`).join('と')}が「各問の下の説明」になります</p>}
        <label htmlFor="student-name">氏名</label>
        <Input id="student-name" data-focus="student-name" value={student.name} placeholder="書き出しまでに必要です" onFocus={() => showField('name')}
          onChange={(e) => setAnswerInfo({ student: { ...student, name: e.target.value } })} />
        <label htmlFor="student-message">生徒からの一言</label>
        <AutoTextarea id="student-message" data-focus="student-message" rows={1} className="is-short" value={info?.student_message ?? answer.student_message}
          placeholder="答案に書いてあれば写します" onFocus={() => showField('message')}
          onChange={(e) => setAnswerInfo({ student_message: e.target.value })} />
      </div>
    </FloatingCard>
  );
}
