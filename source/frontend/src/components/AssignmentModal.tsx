/** 作った後の課題を直す窓（設問・配点・区分・上限・基準） */
import { useState } from 'react';
import { Loader2 } from 'lucide-react';
import { useStudio } from '../store/studioStore';
import { draftFrom, problemOf, toAssignmentInput } from '../lib/assignmentDraft';
import { api, urls } from '../api/client';
import { KeyPages } from './ReferencePane';
import { isHoldingInput } from '../lib/holdingInput';
import { AssignmentForm } from './AssignmentForm';
import { Box, BoxRow, Button, Dialog, Select } from '../ui';

export function AssignmentModal() {
  const project = useStudio((s) => s.project);
  const current = useStudio((s) => s.project?.answers.find((a) => a.id === s.answerId)?.assignment_id);
  const busy = useStudio((s) => s.busy);
  const setModal = useStudio((s) => s.setModal);
  const [chosen, setChosen] = useState(current ?? project?.assignments[0]?.id ?? '');
  const assignment = project?.assignments.find((a) => a.id === chosen);
  const [draft, setDraft] = useState(() => (assignment ? draftFrom(assignment) : null));
  const [active, setActive] = useState<string | null>(null);
  const close = () => setModal(null);

  if (!project || !assignment || !draft) {
    return <Dialog title="設問と配点を直す" onClose={close}><p className="t3-muted">この案件には課題がありません。</p></Dialog>;
  }

  const problem = problemOf(draft);
  const scored = project.answers.filter((a) => a.assignment_id === assignment.id).length;
  const choose = (id: string) => {
    if (id === chosen) return;
    setChosen(id);
    setDraft(draftFrom(project.assignments.find((a) => a.id === id)!));
  };
  const save = async () => {
    if (problem || busy) return;
    if (await useStudio.getState().updateAssignment(assignment.id, toAssignmentInput(draft))) close();
  };

  const key = assignment.answer_key_pdf;
  const form = <AssignmentForm key={assignment.id} draft={draft} onChange={setDraft} onQuestion={setActive} />;

  return (
    <Dialog title="設問と配点を直す" width={key ? 1240 : undefined} onClose={close} canClose={() => !isHoldingInput()}
      footer={<>
        <span role="status" className="t3-small is-lines t3-muted min-w-0 flex-1">
          {problem ?? (scored > 0 ? `この課題の答案${scored}件は、新しい配点で点を計算し直します。` : '')}
        </span>
        <Button variant="ghost" onClick={close}>やめる</Button>
        <Button disabled={!!problem || !!busy} onClick={() => void save()}>
          {busy ? <><Loader2 aria-hidden className="animate-spin" />{busy}</> : '保存する'}
        </Button>
      </>}>
      {project.assignments.length > 1 && (
        <Box className="mb-8">
          <BoxRow>
            <span className="t3-box-key">直す課題</span>
            <Select aria-label="どの課題を直しますか" className="min-w-0 flex-1" value={chosen} onChange={choose}
              options={project.assignments.map((a) => ({ value: a.id, label: `${a.course} 第${a.round}回` }))} />
          </BoxRow>
        </Box>
      )}
      {key ? (
        // 配点を直す間も、横で解答解説を見る。窓の中で、左右は別々に送れる
        <div className="flex h-[calc(100dvh-200px)] gap-6">
          <div className="t3-scroll min-w-0 flex-1 pr-2">{form}</div>
          <aside aria-label="解答解説" className="flex min-w-0 flex-1 flex-col overflow-hidden rounded-xl border border-(--t3-line)">
            <KeyPages key={assignment.id} place={`edit/${project.id}/${assignment.id}/${key.filename}-${key.page_count}`} count={key.page_count}
              active={active} ids={assignment.questions.map((q) => q.id)} find={() => api.answerKeyPlaces(project.id, assignment.id)}
              url={(n, dpi) => urls.answerKeyPage(project.id, assignment.id, n, dpi, `${key.filename}-${key.page_count}`)} />
          </aside>
        </div>
      ) : form}
    </Dialog>
  );
}
