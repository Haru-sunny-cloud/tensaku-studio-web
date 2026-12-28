/** 指摘の文を書く、ただ1つの欄。書いた順に紙へ出る。囲む行は、欄の中でも四角で見せる */
import { useImperativeHandle, useLayoutEffect, useRef, useState, type Ref } from 'react';
import { BOX, boxRange, joinFinding, pickedLines, splitFinding, toggleBox } from '../../lib/findingText';
import type { IssueKind, IssueText } from '../../types/contract';
import { AutoTextarea } from '../../ui';
import { SelectionBar } from './SelectionBar';

const MAC = /Mac/.test(navigator.platform);
const KEYS = ['on_answer', 'rule', 'why'] as const;

export function FindingText({ ref, kind, text, first, onWrite, ahead }: {
  ref?: Ref<HTMLTextAreaElement>; kind: IssueKind; text: IssueText; onWrite: (patch: Partial<IssueText>) => void;
  /** 欄が出る前に打ってあった、打ったままの文（text は空の行と印を落とした物） */
  first?: string | null;
  /** 指摘ができる前の仮の欄。打ったままの文を渡す */
  ahead?: { onRaw: (raw: string) => void; onEnter: () => void; onCompose: (on: boolean) => void };
}) {
  const area = useRef<HTMLTextAreaElement>(null);
  const back = useRef<HTMLDivElement>(null);
  useImperativeHandle(ref, () => area.current!, []);
  const shown = joinFinding(kind, text);
  // 打っている途中の空の行や印の位置を保つため、欄の中身はここで持つ。外で文が変わった時（元に戻すなど）だけ入れ替える
  const [draft, setDraft] = useState(first ?? shown);
  const parts = splitFinding(kind, draft);
  const saved = splitFinding(kind, shown);
  const same = KEYS.every((k) => (parts[k] ?? '') === (saved[k] ?? ''));
  const raw = ahead || same ? draft : shown;
  /** 選んでいる範囲（文字の位置）。書く手を止めて文を選んだ時だけ、すぐ上に操作を出す */
  const [picked, setPicked] = useState<[number, number] | null>(null);
  const caret = useRef<number | null>(null);

  const lines = raw.split('\n');
  const box = kind === 'うっかり' ? null : boxRange(lines);
  const rows = picked && pickedLines(raw, ...picked);
  const boxed = !!box && !!rows && rows.from >= box[0] && rows.to <= box[1];

  const write = (next: string) => {
    setDraft(next);
    ahead?.onRaw(next);
    onWrite(splitFinding(kind, next));
  };
  const see = () => {
    const el = area.current;
    if (!el) return;
    const { selectionStart: a, selectionEnd: b, value } = el;
    setPicked(document.activeElement === el && value.slice(a, b).replaceAll(BOX, '').trim() ? [a, b] : null);
  };
  const wrap = () => {
    const el = area.current;
    if (!el) return;
    const next = toggleBox(raw, el.selectionStart, el.selectionEnd);
    caret.current = next.caret;
    write(next.text);
  };
  useLayoutEffect(() => {
    const el = area.current;
    if (el && caret.current !== null) {
      el.focus({ preventScroll: true });
      el.setSelectionRange(caret.current, caret.current);
      caret.current = null;
      see();
    }
    if (el && back.current) {
      // 送りの棒が出ると、打つ欄だけ字の幅が狭まる。同じ幅で折り返さないと、四角の行の数が合わない
      back.current.style.right = `${1 + el.offsetWidth - 2 - el.clientWidth}px`;
      back.current.scrollTop = el.scrollTop;
    }
  });

  return (
    <>
      <div className="t3-writing">
        <div ref={back} aria-hidden className="t3-writing-back">
          {lines.map((l, i) => (
            <div key={i} className={box && i >= box[0] && i <= box[1]
              ? `is-boxed${i === box[0] ? ' is-first' : ''}${i === box[1] ? ' is-last' : ''}` : undefined}>{l || '\u200b'}</div>
          ))}
        </div>
        <AutoTextarea id="finding-text" ref={area} data-focus="issue-text" aria-label="指摘の文" value={raw}
          style={ahead && { minHeight: 116 }}
          onCompositionStart={ahead && (() => ahead.onCompose(true))} onCompositionEnd={ahead && (() => ahead.onCompose(false))}
          placeholder={ahead ? undefined : kind === '減点なし' ? '点を引かない理由' : kind === 'うっかり' ? '例：つづりの誤りです。“went” と直しましょう。'
            : `例：主語の訳の誤りです。「だれでも」としましょう。\n続けて、覚える決まりや理由（${MAC ? '⌘E' : 'Ctrl E'} でその行を四角に）`}
          onChange={(e) => { write(e.target.value); see(); }} onSelect={see} onBlur={() => setPicked(null)}
          onScroll={(e) => { if (back.current) back.current.scrollTop = e.currentTarget.scrollTop; }}
          onKeyDown={(e) => {
            if (e.nativeEvent.isComposing || e.keyCode === 229) return;
            // 点を選ぶと、もうこの欄に居る。続けて押した「文へ進む」Enter で、頭に空の行を作らない
            if (e.key === 'Enter' && !e.metaKey && !e.ctrlKey && !e.altKey && !e.currentTarget.value) { e.preventDefault(); ahead?.onEnter(); return; }
            if (kind !== 'うっかり' && (MAC ? e.metaKey && !e.ctrlKey : e.ctrlKey) && !e.shiftKey && !e.altKey && e.code === 'KeyE') {
              e.preventDefault();
              e.stopPropagation();
              wrap();
            }
          }} />
      </div>
      {kind !== 'うっかり' && picked && <SelectionBar layer={back} area={area} from={picked[0]} to={picked[1]} boxed={boxed} onBox={wrap} onClose={() => setPicked(null)} />}
    </>
  );
}
