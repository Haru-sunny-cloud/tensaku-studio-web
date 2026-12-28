/** 新しい講座・課題を作る所と、答案・解答解説の PDF の取り込み */
import { useEffect, useRef, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { useStudio } from '../store/studioStore';
import { useLate } from '../lib/late';
import { emptyDraft, problemOf, toAssignmentInput } from '../lib/assignmentDraft';
import { AssignmentForm } from './AssignmentForm';
import { AnswerKeyRow, FileRow, PdfSlot, pickPdfs } from './common/PdfSlot';
import { useReceivedPdfs } from '../lib/receivedPdfs';
import { isHoldingInput } from '../lib/holdingInput';
import { useAskOnLeave } from '../lib/leaving';
import { Box, BoxRow, Button, Dialog, Notice, Segmented, Select } from '../ui';

const TABS = [
  { value: 'add', label: '答案を足す' },
  { value: 'assignment', label: '課題を足す' },
  { value: 'new', label: '新しい添削' },
] as const;

/** 窓のどこに落としても受け取る（外すと、ブラウザが PDF を開いて画面が消える） */
function useFileDrop(onFiles: (list: FileList) => void) {
  const [over, setOver] = useState(false);
  const latest = useRef(onFiles);
  latest.current = onFiles;
  useEffect(() => {
    const hasFiles = (e: DragEvent) => !!e.dataTransfer?.types.includes('Files');
    const move = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      // App の落下よけが先に 'none' を立てるので、受け取ると言い直す（言わないと drop が来ない）
      e.dataTransfer!.dropEffect = 'copy';
      setOver(true);
    };
    const leave = (e: DragEvent) => { if (!e.relatedTarget) setOver(false); };
    // 置く枠や行が受け取った時は、下の drop まで届かないので、先に面を消す
    const done = () => setOver(false);
    const drop = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      latest.current(e.dataTransfer!.files);
    };
    window.addEventListener('dragenter', move);
    window.addEventListener('dragover', move);
    window.addEventListener('dragleave', leave);
    window.addEventListener('drop', done, true);
    window.addEventListener('drop', drop);
    return () => {
      window.removeEventListener('dragenter', move);
      window.removeEventListener('dragover', move);
      window.removeEventListener('dragleave', leave);
      window.removeEventListener('drop', done, true);
      window.removeEventListener('drop', drop);
    };
  }, []);
  return over;
}

export function UploadModal() {
  const project = useStudio((s) => s.project);
  const busy = useStudio((s) => s.busy);
  const setModal = useStudio((s) => s.setModal);
  const actions = useStudio.getState();
  const [tab, setTab] = useState<'add' | 'new' | 'assignment'>(project?.assignments.length ? 'add' : 'new');
  const received = useReceivedPdfs((kept) => setFileError(`解答解説は1つだけ受け取りました（${kept.name}）。`));
  const { answers: files, answerKey } = received;
  const sorting = useLate(received.sorting);
  const [draft, setDraft] = useState(emptyDraft);
  const [blank] = useState(draft);
  const [assignmentId, setAssignmentId] = useState(project?.assignments[0]?.id ?? '');
  const [fileError, setFileError] = useState('');
  const close = () => setModal(null);
  const written = draft !== blank;
  useAskOnLeave(written);
  const chosen = tab === 'add' ? project?.assignments.find((a) => a.id === assignmentId) : undefined;

  const addFiles = (list: FileList) => {
    const { pdfs, rejected } = pickPdfs(list);
    setFileError(rejected ? 'PDF（50MB まで）だけを選べます。' : '');
    received.add(pdfs);
  };
  const addKey = (list: FileList) => {
    const { pdfs } = pickPdfs(list);
    setFileError(pdfs.length ? '' : 'PDF（50MB まで）だけを選べます。');
    received.add(pdfs.slice(0, 1), 'key');
  };
  const over = useFileDrop(addFiles);

  const problem =
    tab === 'add' ? (!assignmentId ? 'この講座には課題がありません。「課題を足す」を選んでください。' : !files.length && !answerKey ? 'PDF を選んでください。' : null)
    : problemOf(draft);

  const submit = async () => {
    if (problem || busy || received.sorting) return;
    let ok = false;
    if (tab === 'add') {
      ok = files.length ? await actions.addAnswers(assignmentId, files, answerKey) : await actions.uploadAnswerKey(assignmentId, answerKey!);
    } else {
      const assignment = toAssignmentInput(draft);
      ok = tab === 'new'
        ? await actions.createProject({ name: `${assignment.course} 第${assignment.round}回`, assignments: [assignment] }, files, answerKey)
        : await actions.addAssignment(assignment, files, answerKey);
    }
    if (ok) close();
  };

  const rows = (
    <>
      {files.map((f, i) => (
        <FileRow key={`${f.name}-${i}`} name={f.name} note={`答案・${(f.size / 1024 / 1024).toFixed(1)}MB`}
          waiting={!!busy} disabled={!!busy} unsure={received.isUnsure(f)}
          onTurn={() => received.turn(f)} onRemove={() => received.remove([f])} />
      ))}
      <AnswerKeyRow file={answerKey} waiting={!!busy} disabled={!!busy} onFiles={addKey}
        unsure={!!answerKey && received.isUnsure(answerKey)} onTurn={() => answerKey && received.turn(answerKey)} onRemove={() => answerKey && received.remove([answerKey])}
        hint={chosen?.answer_key_pdf ? '登録済み（置くと差し替えます）' : undefined} />
    </>
  );

  return (
    <Dialog title={TABS.find((t) => t.value === tab)!.label} onClose={close} canClose={() => !isHoldingInput() && !written}
      footer={<>
        <span role="status" className="t3-small is-lines t3-muted min-w-0 flex-1">{problem ?? ''}</span>
        <Button variant="ghost" onClick={close}>やめる</Button>
        <Button disabled={!!problem || !!busy || received.sorting} onClick={() => void submit()}>
          {busy ? <><Loader2 aria-hidden className="animate-spin" />{busy}</> : tab === 'add' ? '足す' : tab === 'new' ? '添削を始める' : '足す'}
        </Button>
      </>}>
      {project && <Segmented tabs label="取り込み方" className="mb-4" options={TABS} value={tab} onChange={setTab} />}
      <PdfSlot label={sorting ? '取り込み中…' : '答案 PDF をここに置く'} hint="1ファイルが1人分（A4 縦・40ページ・50MB まで）。押して選ぶこともできます" multiple
        autoFocus={tab === 'add'} over={over} className="is-short" onFiles={addFiles} />
      {fileError && <Notice className="mt-2">{fileError}</Notice>}
      {tab !== 'add' && !files.length && <p className="t3-small t3-muted mt-2">PDF は後から足すこともできます。</p>}
      <div className="mt-6">
        {tab === 'add' ? (
          <Box>
            {project && project.assignments.length > 1 && (
              <BoxRow>
                <span className="t3-box-key">課題</span>
                <Select aria-label="どの課題の答案ですか" className="min-w-0 flex-1" value={assignmentId} onChange={setAssignmentId}
                  options={project.assignments.map((a) => ({ value: a.id, label: `${a.course} 第${a.round}回` }))} />
              </BoxRow>
            )}
            {rows}
          </Box>
        ) : <AssignmentForm draft={draft} onChange={setDraft} files={rows} />}
      </div>
    </Dialog>
  );
}
