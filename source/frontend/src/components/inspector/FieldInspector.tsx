/** 枠を直している間のカード。紙の右上か、右の列の上に出す */
import { useEffect, useRef, useState, type CSSProperties } from 'react';
import { Check, Plus, X } from 'lucide-react';
import { useCurrent, useStudio } from '../../store/studioStore';
import { fieldName, questionName, roleLabel } from '../../lib/labels';
import type { FieldContent, FieldRole, Script } from '../../types/contract';
import { isHoldingInput } from '../../lib/holdingInput';
import { Button, CardRow, CardSection, Dialog, FloatingCard, IconButton, Input, Select } from '../../ui';

const ROLES = (Object.keys(roleLabel) as FieldRole[]).map((r) => ({ value: r, label: roleLabel[r] }));
const PER_QUESTION: FieldRole[] = ['answer', 'score', 'number'];
const CONTENTS = (['文', '記号', '空欄'] as FieldContent[]).map((c) => ({ value: c, label: c }));
const SCRIPTS: { value: Script; label: string }[] = [{ value: 'en', label: '英語' }, { value: 'ja', label: '日本語' }, { value: 'mixed', label: '混在' }];

const LABEL: CSSProperties = { display: 'block', margin: '10px 0 6px', color: 'var(--t3-muted)', fontSize: 12, lineHeight: '16px', fontWeight: 500 };
const NOTE: CSSProperties = { margin: 0, color: 'var(--t3-muted-on-gray)', fontSize: 12, lineHeight: '18px' };
const FULL: CSSProperties = { width: '100%' };
const PAIR: CSSProperties = { display: 'flex', gap: 6 };
const HALF: CSSProperties = { flex: 1, minWidth: 0 };
const INSET: CSSProperties = { padding: '0 10px' };

export function FieldInspector() {
  const { answer, assignment } = useCurrent();
  const selectedId = useStudio((s) => s.selectedFieldId);
  const creating = useStudio((s) => s.creatingField);
  const templates = useStudio((s) => s.templates);
  const page = useStudio((s) => s.page);
  const actions = useStudio.getState();
  const [role, setRole] = useState<FieldRole>('answer');
  const [questionId, setQuestionId] = useState('');
  const [templateId, setTemplateId] = useState('');
  const [templateName, setTemplateName] = useState('');
  const [redetecting, setRedetecting] = useState(false);
  // 紙の枠を押した時や、上の欄が開いて一覧が縮んだ時も、選んだ枠の行を見える所へ寄せる
  const row = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    // 一覧の高さが決まり、送りを保つ処理（steadyScroll）が済んだ次のコマで送る
    let frame = requestAnimationFrame(() => { frame = requestAnimationFrame(() => row.current?.scrollIntoView({ block: 'nearest' })); });
    return () => cancelAnimationFrame(frame);
  }, [selectedId]);
  if (!answer) return null;

  const field = answer.fields.find((f) => f.id === selectedId && !f.deleted) ?? null;
  const qid = questionId || assignment?.questions[0]?.id || '';
  const questions = (assignment?.questions ?? []).map((q) => ({ value: q.id, label: questionName(q, q.id) }));
  const startCreating = (nextRole: FieldRole, nextQid: string) =>
    actions.setCreatingField({ role: nextRole, question_id: PER_QUESTION.includes(nextRole) ? nextQid || null : null });
  const onPage = answer.fields.filter((f) => !f.deleted && f.page === page);
  const unconfirmed = answer.fields.filter((f) => !f.deleted && !f.confirmed).length;
  const relabel = (patch: { role?: FieldRole; question_id?: string | null; content?: FieldContent; script?: Script }) => {
    if (field) void actions.editLayout([{ id: field.id, action: 'relabel', snap: false, ...patch }]);
  };

  return (
    <>
      <FloatingCard aria-label="枠を直す"
        footer={<>
          <span role="status">{unconfirmed ? `未確認の枠 ${unconfirmed}` : 'すべて確定しました'}</span>
          <span style={{ flex: 1 }} />
          <Button size="small" style={{ fontSize: 12 }} disabled={unconfirmed === 0 && answer.layout_status === 'confirmed'}
            onClick={() => void actions.confirmLayout(null)}>すべて確定する</Button>
        </>}
        head={<CardSection style={{ padding: 12 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, height: 28, margin: '-4px -4px 6px 0' }}>
            <span style={{ flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', fontWeight: 500 }}>
              {field ? fieldName(field, assignment) : '枠を直す'}
            </span>
            <IconButton label="枠を直すのを終える" shortcut="Esc" onClick={() => actions.setMode('annotate')}><X aria-hidden /></IconButton>
          </div>
          {field ? (
            <>
              <p style={NOTE}>
                {field.origin === 'manual' ? '人が直した位置' : field.origin === 'template' ? '用紙の型の位置' : '自動で検出した位置'}
                {field.confirmed ? '・確認済み' : '・未確認'}
              </p>
              <span style={LABEL}>枠の役割</span>
              <Select aria-label="枠の役割" style={FULL} value={field.role} options={ROLES} onChange={(v) => relabel({ role: v })} />
              <span style={LABEL}>設問</span>
              <Select aria-label="設問" style={FULL} value={field.question_id ?? ''} options={[{ value: '', label: 'なし' }, ...questions]}
                onChange={(v) => relabel({ question_id: v || null })} />
              {field.role === 'answer' && (
                <>
                  <span style={LABEL}>中身と言語</span>
                  <div style={PAIR}>
                    <Select aria-label="中身" style={HALF} value={field.content ?? '文'} options={CONTENTS} onChange={(v) => relabel({ content: v })} />
                    <Select aria-label="言語" style={HALF} value={field.script ?? 'en'} options={SCRIPTS} onChange={(v) => relabel({ script: v })} />
                  </div>
                </>
              )}
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4, marginTop: 12 }}>
                {!field.confirmed && <Button size="small" style={{ fontSize: 12 }} onClick={() => void actions.confirmLayout([field.id])}>この枠を確定</Button>}
                <Button size="small" style={{ fontSize: 12 }} disabled={!field.edit}
                  onClick={() => void actions.editLayout([{ id: field.id, action: 'revert', snap: false }])}>自動の位置に戻す</Button>
                <Button size="small" variant="ghost" style={{ fontSize: 12 }} onClick={() => {
                  void actions.editLayout([{ id: field.id, action: 'delete', snap: false }]);
                  actions.selectField(null);
                }}>消す</Button>
              </div>
            </>
          ) : (
            <p style={NOTE}>紙の上の枠を押すと、ここで直せます。引くと動き、角で大きさが変わります。</p>
          )}
        </CardSection>}>

        <CardSection heading={`このページの枠（${onPage.length}）`}>
          {onPage.map((f) => (
            <CardRow key={f.id} ref={selectedId === f.id ? row : undefined} label={fieldName(f, assignment)} on={selectedId === f.id}
              value={f.confirmed ? <Check aria-label="確認済み" /> : '未確認'} onClick={() => actions.selectField(f.id)} />
          ))}
          {!onPage.length && <p style={{ ...NOTE, ...INSET }}>枠はありません。</p>}
        </CardSection>

        <CardSection heading="枠を足す">
          <div style={INSET}>
            <div style={PAIR}>
              <Select aria-label="足す枠の役割" style={HALF} value={role} options={ROLES} onChange={(next) => {
                setRole(next);
                if (creating) startCreating(next, qid);
              }} />
              {PER_QUESTION.includes(role) && (
                <Select aria-label="足す枠の設問" style={HALF} value={qid} options={questions} onChange={(next) => {
                  setQuestionId(next);
                  if (creating) startCreating(role, next);
                }} />
              )}
            </div>
            <Button aria-pressed={!!creating} style={{ ...FULL, marginTop: 6, ...(creating ? { borderColor: 'var(--t3-ink)', background: 'var(--t3-press)' } : {}) }}
              onClick={() => (creating ? actions.setCreatingField(null) : startCreating(role, qid))}>
              {creating ? 'やめる' : <><Plus aria-hidden />紙の上で囲む</>}
            </Button>
          </div>
        </CardSection>

        <CardSection heading="用紙の型">
          <div style={INSET}>
            <div style={PAIR}>
              <Select aria-label="用紙の型" style={HALF} value={templateId || null} placeholder={templates.length ? '型を選ぶ' : '型なし'}
                disabled={!templates.length} options={templates.map((t) => ({ value: t.id, label: `${t.name}（${t.page_count}ページ）` }))} onChange={setTemplateId} />
              <Button disabled={!templateId} onClick={() => void actions.applyTemplate(templateId)}>当てる</Button>
            </div>
            <div style={{ ...PAIR, marginTop: 6 }}>
              <Input aria-label="型の名前" placeholder="型の名前" title="氏名は入れないでください" style={HALF} value={templateName}
                onChange={(e) => setTemplateName(e.target.value)} />
              <Button disabled={!templateName.trim() || unconfirmed > 0}
                onClick={() => void actions.saveTemplate(templateName.trim()).then(() => setTemplateName(''))}>保存</Button>
            </div>
            {unconfirmed > 0 && <p style={{ ...NOTE, marginTop: 6 }}>すべての枠を確定すると、型として保存できます。</p>}
            <Button variant="ghost" size="small" style={{ marginTop: 8, fontSize: 12 }} onClick={() => setRedetecting(true)}>枠を検出し直す</Button>
          </div>
        </CardSection>
      </FloatingCard>
      {redetecting && (
        <Dialog title="枠を検出し直しますか" width={440} canClose={() => !isHoldingInput()} onClose={() => setRedetecting(false)}
          footer={<>
            <Button onClick={() => setRedetecting(false)}>やめる</Button>
            <Button onClick={() => { setRedetecting(false); void actions.detectLayout(false); }}>検出し直す</Button>
          </>}>
          <p>この答案の枠を、自動でもう一度探します。人が直した位置は残ります。</p>
          <p className="mt-2">確定した枠が未確認に戻ることがあります。その場合は、書き出しの前にもう一度確かめて確定してください。</p>
        </Dialog>
      )}
    </>
  );
}
