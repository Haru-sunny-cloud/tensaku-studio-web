/** 設定は4つ: 添削者の姓・返却の形・答案の字の読み取り（OCR）・テーマ */
import { useState } from 'react';
import { useStudio } from '../store/studioStore';
import { isHoldingInput } from '../lib/holdingInput';
import type { ReturnForm, Settings } from '../types/contract';
import { Box, BoxRow, Button, Dialog, Input, Notice, SectionTitle, Segmented, Select, Switch } from '../ui';

const FORMS: { value: ReturnForm; label: string; note: string }[] = [
  { value: 'まとめた形', label: 'まとめた形', note: '答案のページに説明をまとめて返します（標準）' },
  { value: '今の形', label: '今の形', note: '続きのページを使う形で返します' },
];

const THEMES = [
  { value: 'light', label: '明るい' },
  { value: 'dark', label: '暗い' },
] as const;

const OCR_STATE = { ready: '使えます', loading: '読み込み中です', disabled: '切っています', unavailable: '使えません（切っても全機能が動きます）' };

export function SettingsModal() {
  const saved = useStudio((s) => s.settings);
  const health = useStudio((s) => s.health);
  const theme = useStudio((s) => s.layout.theme);
  const setLayout = useStudio((s) => s.setLayout);
  const setModal = useStudio((s) => s.setModal);
  const save = useStudio((s) => s.saveSettings);
  const [form, setForm] = useState<Settings>(saved ?? { schema_version: 1, grader_surname: '', return_form: 'まとめた形', ocr_enabled: true });
  const [saving, setSaving] = useState(false);
  const close = () => setModal(null);
  // パソコンの設定に合わせているときは、いま見えている方を選んだ形で示す
  const shownTheme = theme === 'system' ? (document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light') : theme;

  const submit = async () => {
    setSaving(true);
    const ok = await save({ ...form, grader_surname: form.grader_surname.trim() });
    setSaving(false);
    if (ok) close();
  };

  return (
    <Dialog title="設定" onClose={close} canClose={() => !isHoldingInput()}
      footer={<>
        <Button variant="ghost" onClick={close}>やめる</Button>
        <Button type="submit" form="settings-form" disabled={saving}>保存</Button>
      </>}>
      <form id="settings-form" onSubmit={(e) => { e.preventDefault(); void submit(); }}>
        {health?.status === 'degraded' && (
          <Notice className="mb-6"><ul>{health.problems.map((p, i) => <li key={i}>{p}</li>)}</ul></Notice>
        )}

        <SectionTitle>返却PDF</SectionTitle>
        <Box>
          <BoxRow title={<label htmlFor="settings-grader">添削者の姓</label>} description="返却PDFに印字されます。空のままでも、書き出すときに入れられます。">
            <Input id="settings-grader" data-focus="grader" className="shrink-0" style={{ width: 180 }} value={form.grader_surname} placeholder="例：山田"
              onKeyDown={(e) => { if (e.key === 'Enter' && (e.nativeEvent.isComposing || e.keyCode === 229)) e.preventDefault(); }}
              onChange={(e) => setForm({ ...form, grader_surname: e.target.value })} />
          </BoxRow>
          <BoxRow title="返却の形" description={FORMS.find((f) => f.value === form.return_form)?.note}>
            <Select aria-label="返却の形" className="shrink-0" style={{ width: 180 }} options={FORMS} value={form.return_form}
              onChange={(return_form) => setForm({ ...form, return_form })} />
          </BoxRow>
        </Box>

        <section className="mt-8">
          <SectionTitle>読み取り</SectionTitle>
          <Box>
            <BoxRow title="答案の字を読み取る（OCR）"
              description={<>このパソコンの中だけで動きます。切っても添削はできます。{health && `今の状態: ${OCR_STATE[health.ocr]}`}</>}>
              <Switch label="答案の字を読み取る（OCR）" checked={form.ocr_enabled} onChange={(ocr_enabled) => setForm({ ...form, ocr_enabled })} />
            </BoxRow>
          </Box>
        </section>

        <section className="mt-8">
          <SectionTitle>画面</SectionTitle>
          <Box>
            <BoxRow title="テーマ" description={theme === 'system' ? 'いまはパソコンの設定に合わせています。' : '押すとすぐに切り替わります。'}>
              <Segmented label="テーマ" className="shrink-0" options={THEMES} value={shownTheme} onChange={(id) => setLayout({ theme: id })} />
            </BoxRow>
          </Box>
        </section>
      </form>
    </Dialog>
  );
}
