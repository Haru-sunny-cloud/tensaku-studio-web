/**
 * 返却PDF の書き出し / 提出 ZIP。
 * 姓と氏名はこの画面で入れて、そのまま書き出す。ほかの止め・確認は件数だけ出し、下のパネルの「直す所」で見る。
 */
import { useEffect, useRef, useState, type KeyboardEvent } from 'react';
import { ArrowRight, Check as CheckIcon, ChevronRight, CircleAlert, Download, FileText, Loader2 } from 'lucide-react';
import { api, urls } from '../api/client';
import { keyOf, useStudio } from '../store/studioStore';
import { assignmentOf, screenLabel, statusLabel } from '../lib/labels';
import { markedTotal, ungradedNote } from '../lib/paperScore';
import { unmarkedOf } from '../lib/unmarked';
import type { Check, ExportJob, ExportRequest, Settings } from '../types/contract';
import { useLate } from '../lib/late';
import { groupChecks } from '../lib/groupChecks';
import { BUILD_FAILED, isInternalText, readableCheck } from '../lib/buildError';
import { isHoldingInput } from '../lib/holdingInput';
import { Box, BoxRow, Button, Dialog, Input, Kbd, Notice, SectionTitle } from '../ui';

const SPIN = <Loader2 aria-hidden className="animate-spin motion-reduce:animate-none" />;
const MAC = /Mac/.test(navigator.platform);

const DEFAULT_SETTINGS: Settings = { schema_version: 1, grader_surname: '', return_form: 'まとめた形', ocr_enabled: true };

/** この画面の入力欄で解ける物は、一覧に出さない */
const solvedHere = (c: Check, format: 'pdf' | 'zip') =>
  c.code === 'GRADER_REQUIRED' || (format === 'pdf' && c.code === 'STUDENT_NAME_REQUIRED');

/** 添削者の姓に刷れない字がある。欄が分からない古い形の知らせは、姓のこともある */
const isNameGlyph = (c: Check) => c.code === 'MISSING_GLYPH' && !c.where.issue_id && !c.where.question_id
  && (!c.where.focus_key || c.where.focus_key === 'grader_name');

const warnKey = (c: Check) => `${c.where.answer_id}|${c.code}|${c.message}`;

/** いま手元にある確認事項（送る直前の最新を読む） */
function collectChecks(ids: string[]): Check[] {
  const { project, envelopes } = useStudio.getState();
  if (!project) return [];
  return ids.flatMap((id) => (envelopes[keyOf(project.id, id)]?.checks ?? []).map((c) => ({ ...c, where: { ...c.where, answer_id: id } })));
}

/**
 * 書き出して初めて分かった止め・確認（組版の後の検査）は、書き出しの結果にしかない。
 * 下のパネルにも出せるように、結果が出たときの答案の版を控える。直して版が進んだら出さない。
 */
const seenAt = new Map<string, Record<string, number>>();

function remember(jobId: string) {
  const { project, envelopes } = useStudio.getState();
  if (!project) return;
  seenAt.set(jobId, Object.fromEntries(project.answers.flatMap((a) => {
    const revision = envelopes[keyOf(project.id, a.id)]?.answer.revision;
    return revision === undefined ? [] : [[a.id, revision]];
  })));
}

export function blockedChecks(job: ExportJob | null, answerId: string, revision: number): Check[] {
  if (job?.status !== 'blocked' || seenAt.get(job.id)?.[answerId] !== revision) return [];
  return job.checks
    // 姓と氏名は入れ直せば消える。いまの状態は、答案の確認事項のほうにある
    .filter((c) => c.code !== 'GRADER_REQUIRED' && c.code !== 'STUDENT_NAME_REQUIRED')
    .filter((c) => !c.where.answer_id || c.where.answer_id === answerId)
    .map((c) => ({ ...c, where: { ...c.where, answer_id: answerId } }));
}

export function ExportDialog({ format }: { format: 'pdf' | 'zip' }) {
  const project = useStudio((s) => s.project);
  const answerId = useStudio((s) => s.answerId);
  const envelopes = useStudio((s) => s.envelopes);
  const settings = useStudio((s) => s.settings);
  const job = useStudio((s) => s.exportJob);
  const drafts = useStudio((s) => s.unsavedDrafts);
  const builds = useStudio((s) => s.builds);
  const setModal = useStudio((s) => s.setModal);
  const actions = useStudio.getState();
  const [chosen, setChosen] = useState<string[]>(() =>
    format === 'pdf' ? (answerId ? [answerId] : []) : project?.answers.map((a) => a.id) ?? []);
  const [preparing, setPreparing] = useState(true);
  const [sending, setSending] = useState(false);
  const [surname, setSurname] = useState(() => useStudio.getState().settings?.grader_surname ?? '');
  const [studentName, setStudentName] = useState('');
  // 一度出した入力欄は、保存した後も消さない（直せるように）
  const [askSurname] = useState(() => !useStudio.getState().settings?.grader_surname.trim());
  const [askName, setAskName] = useState(false);
  const downloaded = useRef<string | null>(null);
  const close = () => setModal(null);

  // 書きかけを送り、選ぶ対象の最新の版と確認事項を取り直す
  useEffect(() => {
    void (async () => {
      const s = useStudio.getState();
      await s.flushDrafts();
      await s.refreshProject();
      const ids = format === 'pdf' ? [s.answerId] : useStudio.getState().project?.answers.map((a) => a.id) ?? [];
      await Promise.all(ids.map((id) => (id ? s.refreshAnswer(id) : undefined)));
      if (format === 'pdf' && s.answerId && collectChecks([s.answerId]).some((c) => c.code === 'STUDENT_NAME_REQUIRED')) {
        setAskName(true);
      }
      setPreparing(false);
    })();
  }, [format]);

  const running = job?.status === 'queued' || job?.status === 'running';
  const late = useLate(preparing || running || sending);
  useEffect(() => {
    if (!running) return;
    const t = window.setInterval(() => void useStudio.getState().refreshExport(), 1200);
    return () => window.clearInterval(t);
  }, [running]);

  useEffect(() => {
    if (!project || job?.status !== 'succeeded' || downloaded.current === job.id) return;
    downloaded.current = job.id;
    const a = document.createElement('a');
    a.href = urls.exportDownload(project.id, job.id);
    a.download = job.file_name ?? '';
    a.click();
  }, [job, project]);

  useEffect(() => {
    if (job?.status === 'blocked') remember(job.id);
  }, [job]);

  if (!project) return null;

  const envOf = (id: string) => envelopes[keyOf(project.id, id)];
  const draftCount = chosen.reduce((n, id) => n + (drafts[keyOf(project.id, id)]?.length ?? 0), 0);
  const nameOf = (id: string) => {
    const a = project.answers.find((x) => x.id === id);
    return a ? screenLabel(a, project.answers) : '';
  };
  /** だれの、何点の、何ページの物か。ページ数は、いまの内容で組んであって分かる時だけ */
  const aboutOf = (id: string) => {
    const env = envOf(id);
    const answer = env?.answer ?? project.answers.find((a) => a.id === id)!;
    const questions = assignmentOf(project, answer)?.questions ?? [];
    const unmarked = unmarkedOf(useStudio.getState(), project.id, answer, questions);
    const build = builds[keyOf(project.id, id)];
    const pages = build?.up_to_date ? build.last_success?.page_count : null;
    const name = (format === 'pdf' && studentName.trim()) || answer.student.name.trim();
    return {
      name: name === nameOf(id) ? '' : name,
      points: [env?.score && `${markedTotal(env.score, unmarked)} / ${env.score.max_points}点`, ungradedNote(env?.score, questions, unmarked), pages && `${pages}ページ`].filter(Boolean).join('・'),
    };
  };
  /** 答案の行の中身。氏名は折り返してもよいが、点は1行のまま見せる */
  const about = (id: string) => {
    const { name, points } = aboutOf(id);
    return <>
      <span className="t3-box-main [overflow-wrap:anywhere]">{nameOf(id)}{name && `　${name}`}</span>
      {points && <span className="t3-small t3-num t3-muted shrink-0">{points}</span>}
    </>;
  };
  const checks = (job?.status === 'blocked' ? job.checks : collectChecks(chosen)).map(readableCheck);
  const listed = checks.filter((c) => !solvedHere(c, format));
  const stops = listed.filter((c) => c.severity === 'stop').length;
  const warns = listed.length - stops;
  const done = job?.status === 'succeeded';

  const savedSurname = settings?.grader_surname.trim() ?? '';
  const currentName = (chosen.length === 1 ? envOf(chosen[0])?.answer.student.name : '')?.trim() ?? '';
  const surnameNeeded = !savedSurname || checks.some((c) => c.code === 'GRADER_REQUIRED');
  const showSurname = askSurname || surnameNeeded || checks.some(isNameGlyph);
  const surnameMissing = surnameNeeded && !surname.trim();
  const nameMissing = askName && !currentName && !studentName.trim();
  const surnameDirty = showSurname && !!surname.trim() && surname.trim() !== savedSurname;
  const nameDirty = askName && !!studentName.trim() && studentName.trim() !== currentName;
  const dirty = surnameDirty || nameDirty;
  const incomplete = surnameMissing || nameMissing;
  // 入力を直した直後は、古い止めが残っていても押せる（保存して確かめ直す）
  const canSubmit = !preparing && !running && !sending && !done && chosen.length > 0 && !incomplete && (stops === 0 || dirty);

  const saveSurname = async () => {
    const base = useStudio.getState().settings ?? (await api.getSettings().catch(() => null)) ?? DEFAULT_SETTINGS;
    return useStudio.getState().saveSettings({ ...base, grader_surname: surname.trim() });
  };

  /** 入力欄の中身を保存する。失敗したら false */
  const saveInputs = async (): Promise<boolean> => {
    if (surnameDirty && !(await saveSurname())) return false;
    if (nameDirty) {
      const s = useStudio.getState();
      const answer = s.answerId ? s.envelopes[keyOf(project.id, s.answerId)]?.answer : undefined;
      if (!answer || answer.id !== chosen[0]) return false;
      s.setAnswerInfo({ student: { ...answer.student, name: studentName.trim() } });
      await s.flushDrafts();
      const after = useStudio.getState().envelopes[keyOf(project.id, answer.id)]?.answer;
      if (after?.student.name.trim() !== studentName.trim()) return false;
    }
    return true;
  };

  const run = async (acknowledge: boolean) => {
    const s = useStudio.getState();
    const answers = chosen.map((id) => ({
      answer_id: id,
      revision: s.envelopes[keyOf(project.id, id)]?.answer.revision ?? s.project!.answers.find((a) => a.id === id)!.revision,
    }));
    const body: ExportRequest = { answers, format, acknowledge_warnings: acknowledge };
    await actions.startExport(body);
  };

  const submit = async () => {
    if (!canSubmit) return;
    setSending(true);
    try {
      if (!dirty) {
        await run(warns > 0);
        return;
      }
      const seen = new Set(listed.filter((c) => c.severity === 'warn').map(warnKey));
      if (!(await saveInputs())) return;
      useStudio.setState({ exportJob: null }); // 保存前の結果は古い
      await useStudio.getState().refreshProject();
      await Promise.all(chosen.map((id) => useStudio.getState().refreshAnswer(id)));
      const fresh = collectChecks(chosen).map(readableCheck).filter((c) => !solvedHere(c, format));
      // 新しい止めや、まだ見せていない確認が出たら、書き出さずに見せる
      if (fresh.some((c) => c.severity === 'stop' || !seen.has(warnKey(c)))) return;
      await run(fresh.length > 0);
    } finally {
      setSending(false);
    }
  };

  /** 窓を閉じて、下のパネルの「直す所」を開く */
  const showInPanel = async (id: string | undefined) => {
    // 入れた姓と氏名は、移動しても捨てない
    if (dirty) {
      if (!(await saveInputs())) return;
      if (job?.status === 'blocked') remember(job.id);
    }
    close();
    if (id && id !== useStudio.getState().answerId) await useStudio.getState().openAnswer(id);
    useStudio.getState().setLayout({ bottomOpen: true, bottomTab: 'stops' });
  };

  /** その答案の確認事項の件数（答案が分からない物は、先頭の答案に数える）。下のパネルと同じ数え方で見せる */
  const countOf = (id: string, severity: Check['severity']) => groupChecks(listed.filter((c) =>
    c.severity === severity && (c.where.answer_id === id || (!c.where.answer_id && id === chosen[0])))).length;
  const stopCount = chosen.reduce((n, id) => n + countOf(id, 'stop'), 0);
  const stopped = chosen.filter((id) => countOf(id, 'stop') > 0);
  const warned = chosen.filter((id) => countOf(id, 'warn') > 0);
  const warnedFirst = answerId && warned.includes(answerId) ? answerId : warned[0];
  const nameGlyph = checks.find(isNameGlyph);

  const at = project.answers.findIndex((a) => a.id === answerId);
  const next = format === 'pdf' && at >= 0 ? project.answers[at + 1] : undefined;

  const label = () => {
    if (preparing) return late ? <>{SPIN}確認中…</> : '返却PDFを書き出す';
    if (running) return <>{SPIN}作成中 {Math.round((job?.progress ?? 0) * 100)}%</>;
    if (sending) return <>{SPIN}送っています…</>;
    // 残っている物を全部言う。1つだけ言うと、それを済ませれば書き出せると思わせてしまう
    const left = [surnameMissing && '姓', nameMissing && '氏名', stops > 0 && `直す所${stopCount}件`].filter(Boolean);
    if (incomplete && left.length > 1) return `${left.join('・')}が残っています`;
    if (incomplete) return `${left[0]}を入れると書き出せます`;
    if (dirty) return stops ? '保存して確かめる' : '保存して書き出す';
    if (stops) return '直す所を直すと書き出せます';
    if (job?.status === 'failed') return 'もう一度書き出す';
    return format === 'pdf' ? '返却PDFを書き出す' : `${chosen.length}件をZIPにする`;
  };

  // 日本語の変換を確定する Enter では送らない
  const holdComposing = (e: KeyboardEvent) => {
    if (e.key === 'Enter' && (e.nativeEvent.isComposing || e.keyCode === 229)) e.preventDefault();
  };

  const footer = done ? <>
    <Button variant="ghost" onClick={close}>閉じる</Button>
    <a className="t3-btn" href={urls.exportDownload(project.id, job.id)} download={job.file_name ?? ''}>
      <Download aria-hidden />ダウンロード
    </a>
    {next && (
      <Button autoFocus onClick={() => { close(); void useStudio.getState().openAnswer(next.id); }}>
        次の答案へ進む<ArrowRight aria-hidden />
      </Button>
    )}
  </> : <>
    <Button variant="ghost" onClick={close}>閉じる</Button>
    <Button type="submit" form="export-form" disabled={!canSubmit}>
      {label()}{canSubmit && showSurname && <Kbd>{MAC ? '↩' : 'Enter'}</Kbd>}
    </Button>
  </>;

  return (
    <Dialog width={format === 'pdf' ? 560 : undefined} title={format === 'pdf' ? '返却PDFを書き出す' : '提出ZIPを作る'}
      onClose={close} canClose={() => !isHoldingInput()} footer={footer}>
      <div className="space-y-4">
        {!done && draftCount > 0 && <Notice>紙の上の「書きかけ・未保存」{draftCount}件は、返却PDFに入りません。</Notice>}
        {done ? (
          <Box>
            <BoxRow>
              <CheckIcon aria-hidden />
              <div role="status" className="t3-box-main">
                <div className="t3-box-title">書き出しました</div>
                <div className="t3-box-desc">
                  <a className="t3-link [overflow-wrap:anywhere]" href={urls.exportDownload(project.id, job.id)} download={job.file_name ?? ''}>{job.file_name ?? 'ダウンロード'}</a>
                  <br />ダウンロードが始まらないときは、ファイル名を押してください。
                </div>
              </div>
            </BoxRow>
          </Box>
        ) : (
          <>
            {format === 'zip' && (
              <section>
                <SectionTitle>入れる答案（{chosen.length}件）</SectionTitle>
                <Box role="group" aria-label="入れる答案">
                  {project.answers.map((a) => (
                    <label key={a.id} className="t3-box-row is-tight cursor-pointer">
                      <input type="checkbox" className="t3-check" checked={chosen.includes(a.id)} disabled={running || sending}
                        onChange={(e) => {
                          setChosen(e.target.checked ? [...chosen, a.id] : chosen.filter((x) => x !== a.id));
                          useStudio.setState({ exportJob: null });
                        }} />
                      {about(a.id)}
                      <span className="t3-small t3-muted shrink-0">{statusLabel[a.status].text}</span>
                    </label>
                  ))}
                </Box>
              </section>
            )}

            {/* 入力欄がないときも、足元のボタンから送れるように、form はいつも置く */}
            <form id="export-form" onSubmit={(e) => { e.preventDefault(); void submit(); }}>
              {(format === 'pdf' || showSurname || askName) && (
                <Box>
                  {format === 'pdf' && chosen.map((id) => (
                    <BoxRow key={id}>
                      {late ? SPIN : <FileText aria-hidden className="t3-muted" />}
                      {about(id)}
                      {late && <span className="t3-small t3-muted shrink-0">{preparing ? '確認中' : '書き出し中'}</span>}
                    </BoxRow>
                  ))}
                  {showSurname && (
                    <BoxRow title={<label htmlFor="export-surname">添削者の姓</label>}
                      description={<>
                        返却PDFに印字されます。このパソコンに保存し、次からは聞きません。
                        {nameGlyph && <span role="alert" className="t3-warn block">{readableCheck(nameGlyph).message}</span>}
                      </>}>
                      <Input id="export-surname" className="shrink-0" style={{ width: 180 }} value={surname} disabled={running || sending} data-autofocus
                        placeholder="例：山田" onKeyDown={holdComposing} onChange={(e) => setSurname(e.target.value)} />
                    </BoxRow>
                  )}
                  {askName && (
                    <BoxRow title={<label htmlFor="export-student">生徒の氏名</label>} description="この答案の返却PDFに印字されます。">
                      <Input id="export-student" className="shrink-0" style={{ width: 180 }} value={studentName} disabled={running || sending}
                        autoFocus={!showSurname} onKeyDown={holdComposing} onChange={(e) => setStudentName(e.target.value)} />
                    </BoxRow>
                  )}
                </Box>
              )}
            </form>

            {running && (
              <div role="status" className="space-y-2">
                <div className="t3-progress"><span style={{ width: `${Math.max(4, (job?.progress ?? 0) * 100)}%` }} /></div>
                <p className="t3-small is-lines t3-muted">返却PDFを組んでいます。1件あたり10〜40秒ほどかかります。この画面を開いたまま待つと、自動でダウンロードします。</p>
              </div>
            )}
            {job?.status === 'failed' && (
              <Notice>
                <p className="font-medium">書き出せませんでした。</p>
                {isInternalText(job.error?.message ?? '') ? <p>{BUILD_FAILED}</p> : <p>{job.error?.message} {job.error?.fix}</p>}
                {(job.error?.detail || isInternalText(job.error?.message ?? '')) && (
                  <details className="mt-1">
                    <summary className="t3-fold is-inline">くわしく見る<ChevronRight aria-hidden /></summary>
                    <p className="whitespace-pre-wrap break-all" style={{ color: 'var(--t3-muted-on-gray)' }}>{job.error?.detail || job.error?.message}</p>
                  </details>
                )}
              </Notice>
            )}

            {!preparing && !running && (stopped.length > 0 || warns > 0) && (
              <Box>
                {stopped.map((id) => (
                  <button key={id} type="button" className="t3-box-row t3-box-press" onClick={() => void showInPanel(id)}>
                    <CircleAlert aria-hidden className="t3-warn" />
                    <span className="t3-box-main truncate">{format === 'zip' && `${nameOf(id)}：`}{showSurname || askName ? 'ほかに直す所' : '直す所'} {countOf(id, 'stop')}件</span>
                    <ChevronRight aria-hidden className="t3-muted" />
                  </button>
                ))}
                {stops === 0 && warns > 0 && (
                  <button type="button" className="t3-box-row t3-box-press" onClick={() => void showInPanel(warnedFirst)}>
                    <CircleAlert aria-hidden className="t3-muted" />
                    <span className="t3-box-main">確認が{warns}件あります<span className="t3-small t3-muted">　このままでも書き出せます</span></span>
                    <ChevronRight aria-hidden className="t3-muted" />
                  </button>
                )}
              </Box>
            )}
          </>
        )}
      </div>
    </Dialog>
  );
}
