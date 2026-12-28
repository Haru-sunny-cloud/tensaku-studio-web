/** PDF を受け取る所（置く枠・箱の中の行）。押して選ぶ・ドロップするの両方を受ける */
import { useRef, useState, type DragEvent, type ReactNode } from 'react';
import { BookOpen, FileText, Loader2, X } from 'lucide-react';
import { useLate } from '../../lib/late';
import { BoxRow, Button, IconButton, cx } from '../../ui';

const MAX_BYTES = 50 * 1024 * 1024;

/** 受け取れる PDF だけに分ける */
export function pickPdfs(list: FileList | null) {
  const all = Array.from(list ?? []);
  const pdfs = all.filter((f) => f.name.toLowerCase().endsWith('.pdf') && f.size <= MAX_BYTES);
  return { pdfs, rejected: all.length - pdfs.length };
}

/** 名前に「解説」があれば解答解説。置き場の外に落とされたときの見分けに使う */
export const looksLikeAnswerKey = (name: string) => name.normalize('NFC').includes('解説');

function usePdfInput({ multiple, disabled, onFiles }: { multiple?: boolean; disabled?: boolean; onFiles: (list: FileList) => void }) {
  const ref = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const accepts = (e: DragEvent) => !disabled && e.dataTransfer.types.includes('Files');
  return {
    over,
    open: () => ref.current?.click(),
    drop: {
      onDragOver: (e: DragEvent) => {
        if (!accepts(e)) return;
        // 窓全体の受け口へは渡さない（どちらの置き場に入れたかを、ここで決める）
        e.preventDefault();
        e.stopPropagation();
        e.dataTransfer.dropEffect = 'copy';
        setOver(true);
      },
      onDragLeave: (e: DragEvent) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOver(false); },
      onDrop: (e: DragEvent) => {
        if (!accepts(e)) return;
        e.preventDefault();
        e.stopPropagation();
        setOver(false);
        onFiles(e.dataTransfer.files);
      },
    },
    input: (
      <input ref={ref} type="file" accept="application/pdf,.pdf" multiple={multiple} hidden
        onChange={(e) => { if (e.target.files?.length) onFiles(e.target.files); e.target.value = ''; }} />
    ),
  };
}

/** 点線の置く枠 */
export function PdfSlot({ label, hint, multiple, disabled, autoFocus, over, className, onFiles, children }: {
  label: string; hint?: ReactNode; multiple?: boolean; disabled?: boolean; autoFocus?: boolean; className?: string;
  /** 窓のどこかに PDF を持ってきている間は true（枠に面を付けて、受け取ることを見せる） */
  over?: boolean;
  onFiles: (list: FileList) => void; children?: ReactNode;
}) {
  const pdf = usePdfInput({ multiple, disabled, onFiles });
  return (
    <>
      <button type="button" disabled={disabled} data-autofocus={autoFocus || undefined} onClick={pdf.open} {...pdf.drop}
        className={cx('t3-drop', (over || pdf.over) && 'is-over', className)}>
        <FileText aria-hidden />
        <span className="t3-box-title">{pdf.over ? 'ここで離すと取り込みます' : label}</span>
        {hint && <span className="t3-small t3-muted">{hint}</span>}
        {children}
      </button>
      {pdf.input}
    </>
  );
}

const SPIN = <Loader2 aria-hidden className="animate-spin" />;
const TAKING = '取り込み中…';

/** 箱の中の、受け取った PDF の行。waiting は、いまその PDF を渡している間 */
export function FileRow({ name, title = name, note, icon = <FileText aria-hidden />, removeLabel = `${name} を取り除く`, disabled, waiting = false, onRemove, children }: {
  name: string; title?: string; note?: ReactNode; icon?: ReactNode; removeLabel?: string; disabled?: boolean; waiting?: boolean; onRemove: () => void; children?: ReactNode;
}) {
  const late = useLate(waiting);
  return (
    <BoxRow>
      {late ? SPIN : icon}
      <span className="flex min-w-0 flex-1 gap-1" title={title}>
        <span className="truncate">{name}</span>
        {(late || note) && <span className="t3-muted t3-num shrink-0">{late ? TAKING : note}</span>}
      </span>
      {children}
      <IconButton label={removeLabel} disabled={disabled} onClick={onRemove}><X aria-hidden /></IconButton>
    </BoxRow>
  );
}

/** 箱の中の、解答解説の行。まだない時は「選ぶ」を出す。どちらの時も、行に置けば入る（あれば差し替わる） */
export function AnswerKeyRow({ file, hint = 'あとでも足せます', disabled, waiting = false, onFiles, onRemove }: {
  file: File | null; hint?: string; disabled?: boolean; waiting?: boolean; onFiles: (list: FileList) => void; onRemove: () => void;
}) {
  const pdf = usePdfInput({ disabled, onFiles });
  const late = useLate(waiting && !!file);
  return (
    <BoxRow {...pdf.drop} className={cx(pdf.over && 'is-over')}>
      {late ? SPIN : <BookOpen aria-hidden />}
      <span className="flex min-w-0 flex-1 gap-1" title={file?.name}>
        <span className="truncate">{pdf.over ? 'ここで離すと取り込みます' : file?.name ?? '解答解説 PDF'}</span>
        {!pdf.over && <span className="t3-muted shrink-0">{late ? TAKING : file ? '解答解説' : hint}</span>}
      </span>
      {file
        ? <IconButton label={`${file.name} を取り除く`} disabled={disabled} onClick={onRemove}><X aria-hidden /></IconButton>
        : <Button size="small" aria-label="解答解説 PDF を選ぶ" disabled={disabled} onClick={pdf.open}>選ぶ</Button>}
      {pdf.input}
    </BoxRow>
  );
}
