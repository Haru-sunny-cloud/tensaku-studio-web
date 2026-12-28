/**
 * 課題を作る・直す入力（ホーム・取り込みの窓・直す窓で同じもの）。
 * ふだん出すのは「番号・配点・採点の方法」だけ。区分・減点の上限（加点・○×は基準の項目）は任意で、行の「…」で選んだ物だけ、その下に出す。
 * 設問の形式・問題文・模範解答と、減点の設問の基準の項目は出さない。保存済みの値は、下書きが持ったまま送り返す。
 */
import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import { CircleAlert, Ellipsis, Plus, X } from 'lucide-react';
import type { Method } from '../types/contract';
import {
  MAX_QUESTIONS, changeMethodFrom, hasRules, mismatchesOf, newQuestion, nextKey, nextPoints, nextQuestionId, partsOf, positive, typeQuestionId,
  type AssignmentDraft, type OpenParts, type ItemRow, type Part, type QuestionRow, type SectionRow,
} from '../lib/assignmentDraft';
import { methodLabel } from '../lib/labels';
import { Box, BoxRow, Button, IconButton, Input, Menu, SectionTitle, Select, cx, type MenuItem } from '../ui';

const METHODS: { value: Method; label: string; about: string }[] = [
  { value: '減点', label: methodLabel.減点, about: '満点から引く' },
  { value: '加点', label: methodLabel.加点, about: '項目ごとに与える' },
  { value: '一致', label: methodLabel.一致, about: '合う・合わない' },
];

const PARTS: { id: Part; label: string }[] = [
  { id: 'sections', label: '区分' },
  { id: 'cap', label: '減点の上限' },
  { id: 'items', label: '基準の項目' },
];

const blankSection = (): SectionRow => ({ key: nextKey(), id: '', name: '', max: '' });
const blankItem = (q: QuestionRow): ItemRow => ({ key: nextKey(), id: '', label: '', points: '', section: q.sections[0]?.key ?? null });
/** 何も書いていない行。続きの行をしまう時に、一緒に片付ける */
const emptySection = (s: SectionRow) => !s.id && !s.name.trim() && !s.max.trim();
const emptyItem = (i: ItemRow) => !i.id && !i.label.trim() && !i.points.trim();

const isFilled = (q: QuestionRow, part: Part) => (
  part === 'sections' ? q.sections.some((s) => !emptySection(s))
    : part === 'cap' ? !!q.cap.trim()
      : q.items.some((i) => !emptyItem(i)));

/** 設問の行の右に出す、決まりの要約（例：文構造 2・和訳 5） */
function summaryOf(q: QuestionRow): string {
  const sections = q.sections.filter((s) => !emptySection(s)).map((s) => `${s.name.trim() || '名前なし'} ${s.max}`.trim());
  const items = partsOf(q.method).includes('items') ? q.items.filter((i) => i.label.trim()) : [];
  return [
    ...sections,
    ...(sections.length && items.length ? [`基準${items.length}つ`] : items.map((i) => `${i.label.trim()} ${i.points}`.trim())),
    q.method === '減点' && q.cap.trim() && `上限 ${q.cap}`,
  ].filter(Boolean).join('・');
}

/** 配点をまだ自分で決めていない間は、100点を等分できるときだけ入れておく */
const evenPoints = (count: number) => (100 % count === 0 ? `${100 / count}` : '');

/** 設問の数を変える。減らすときに消すのは、決まりを足していない新しい設問だけ */
function resize(questions: QuestionRow[], count: number): QuestionRow[] {
  const even = questions.every((q) => !q.max || q.max === evenPoints(questions.length));
  let next = [...questions];
  while (next.length < count) {
    const last = next[next.length - 1];
    next.push(newQuestion(nextQuestionId(next), last?.max ?? '', last?.method, last?.type));
  }
  while (next.length > count) {
    const last = next[next.length - 1];
    if (last.saved !== null || hasRules(last)) break;
    next.pop();
  }
  if (even && next.every((q) => q.saved === null)) next = next.map((q) => ({ ...q, max: evenPoints(next.length) }));
  return next;
}

/** 行を足したら、その行の1つ目の欄へ入力先を移す。足したボタンに残すと、続けて打った字の行き先がない */
function useNewRow() {
  const root = useRef<HTMLDivElement>(null);
  const added = useRef(false);
  useEffect(() => {
    if (!added.current) return;
    added.current = false;
    const rows = root.current?.querySelectorAll<HTMLInputElement>('[data-row-first]');
    rows?.[rows.length - 1]?.focus();
  });
  return { root, added };
}

/** 続きの行の左の名前。2行目からは、場所だけ空ける */
const Key = ({ children }: { children?: ReactNode }) => <span className="t3-question-key">{children}</span>;

function Sections({ q, previous, onChange }: { q: QuestionRow; previous: QuestionRow | null; onChange: (q: QuestionRow) => void }) {
  const { root, added } = useNewRow();
  const set = (sections: SectionRow[]) => onChange({ ...q, sections });
  const edit = (key: number, patch: Partial<SectionRow>) => set(q.sections.map((x) => (x.key === key ? { ...x, ...patch } : x)));
  const remove = (key: number) => onChange({
    ...q,
    sections: q.sections.filter((x) => x.key !== key),
    items: q.items.map((i) => (i.section === key ? { ...i, section: null } : i)),
  });
  const copy = () => {
    const sections = previous!.sections.map((s) => ({ key: nextKey(), id: '', name: s.name, max: s.max }));
    const byName = new Map(q.sections.map((s) => [s.key, s.name.trim()]));
    // 名前が同じ区分があれば、項目の結び付きは残す
    const items = q.items.map((i) => ({ ...i, section: sections.find((s) => s.name.trim() === byName.get(i.section ?? -1))?.key ?? null }));
    onChange({ ...q, sections: sections.map((s) => ({ ...s, id: q.sections.find((x) => x.name.trim() === s.name.trim())?.id ?? '' })), items });
  };
  return (
    <div ref={root} role="group" aria-label={`問${q.id}の区分`} data-part="sections">
      {q.sections.map((s, i) => (
        <BoxRow key={s.key} kind="sub">
          <Key>{i === 0 && '区分'}</Key>
          <Input className="min-w-0 flex-1" data-row-first aria-label={`区分${i + 1}の名前`} placeholder="例：文構造、和訳" value={s.name}
            onChange={(e) => edit(s.key, { name: e.target.value })} />
          <Input inputMode="numeric" className="is-points t3-num" aria-label={`区分${i + 1}の配点`} placeholder="配点" value={s.max}
            onChange={(e) => edit(s.key, { max: e.target.value })} />
          <span className="t3-small t3-muted shrink-0">点まで</span>
          <IconButton label="この区分を消す" onClick={() => remove(s.key)}><X aria-hidden /></IconButton>
        </BoxRow>
      ))}
      <BoxRow kind="sub" className="flex-wrap">
        <Key>{!q.sections.length && '区分'}</Key>
        <Button size="small" variant="ghost" onClick={() => {
          added.current = q.sections.length > 0;
          set(q.sections.length ? [...q.sections, blankSection()] : [blankSection(), blankSection()]);
        }}>
          <Plus aria-hidden />{q.sections.length ? '区分を足す' : '区分に分ける'}
        </Button>
        {previous && <Button size="small" variant="ghost" onClick={copy}>問{previous.id}の区分を写す</Button>}
        {q.sections.length > 0 && <span className="t3-small t3-muted ml-auto">{q.method === '減点' ? '区分ごとの配点です。引ける上限になります。' : '区分ごとの配点です。'}</span>}
      </BoxRow>
    </div>
  );
}

function Items({ q, onChange }: { q: QuestionRow; onChange: (q: QuestionRow) => void }) {
  const { root, added } = useNewRow();
  const set = (items: ItemRow[]) => onChange({ ...q, items });
  const edit = (key: number, patch: Partial<ItemRow>) => set(q.items.map((x) => (x.key === key ? { ...x, ...patch } : x)));
  const sections = q.sections.map((s, n) => ({ value: `${s.key}`, label: s.name.trim() || `区分${n + 1}` }));
  return (
    <div ref={root} role="group" aria-label={`問${q.id}の基準の項目`} data-part="items">
      {q.items.map((item, i) => (
        <BoxRow key={item.key} kind="sub">
          <Key>{i === 0 && '基準の項目'}</Key>
          {sections.length > 0 && (
            <Select className="is-method" aria-label="基準の区分" options={sections}
              value={(sections.find((s) => s.value === `${item.section}`) ?? sections[0]).value}
              onChange={(v) => edit(item.key, { section: Number(v) })} />
          )}
          <Input className="min-w-0 flex-1" data-row-first aria-label="基準の内容" placeholder="例：時制を正しく訳せている" value={item.label}
            onChange={(e) => edit(item.key, { label: e.target.value })} />
          <Input inputMode="numeric" className="is-points t3-num" aria-label="基準の点" placeholder="点" value={item.points}
            onChange={(e) => edit(item.key, { points: e.target.value })} />
          <IconButton label="この基準を消す" onClick={() => set(q.items.filter((x) => x.key !== item.key))}><X aria-hidden /></IconButton>
        </BoxRow>
      ))}
      <BoxRow kind="sub" className="flex-wrap">
        <Key>{!q.items.length && '基準の項目'}</Key>
        <Button size="small" variant="ghost" onClick={() => { added.current = true; set([...q.items, blankItem(q)]); }}><Plus aria-hidden />基準の項目を足す</Button>
        {!q.items.some((i) => i.label.trim()) && (
          <span className="t3-small t3-muted ml-auto">足さなければ「正答」で採点します</span>
        )}
      </BoxRow>
    </div>
  );
}

/** 用紙を読んでいる間の、これから埋まる欄。打てばふつうの欄になる。late になるまでは、空のまま待つ */
const readingField = (on: boolean, late: boolean, className: string, placeholder = '') => (on ? {
  className: cx(className, late && 't3-reading'), 'aria-busy': true, placeholder: late ? placeholder : '',
} : { className });

function QuestionLine({ q, reading, late, previous, initialOpen, onChange, onMethod, onTypeId, onPointsEnter, onRemove }: {
  q: QuestionRow; reading: boolean; late: boolean; previous: QuestionRow | null; initialOpen: boolean;
  onChange: (q: QuestionRow) => void; onMethod: (method: Method) => void; onTypeId: (id: string) => void; onPointsEnter: (back: boolean) => void; onRemove?: () => void;
}) {
  const root = useRef<HTMLDivElement>(null);
  const [menu, setMenu] = useState<HTMLElement | null>(null);
  /** いま下に出している決まり。中身を消しても、「…」でしまうまでは出しておく */
  const [open, setOpen] = useState<Part[]>(() => (initialOpen ? PARTS.map((p) => p.id).filter((id) => isFilled(q, id)) : []));
  const entering = useRef<Part | null>(null);
  // 「…」で選んだ決まりの、最初の欄へ移る
  useEffect(() => {
    if (!entering.current) return;
    root.current?.querySelector<HTMLElement>(`[data-part="${entering.current}"] :is(input, textarea)`)?.focus();
    entering.current = null;
  });

  const usable = PARTS.filter((p) => partsOf(q.method).includes(p.id));
  const shows = (part: Part) => open.includes(part) && usable.some((p) => p.id === part);
  const toggle = (part: Part) => {
    if (open.includes(part)) {
      setOpen(open.filter((p) => p !== part));
      if (part === 'sections' && q.sections.some(emptySection)) onChange({ ...q, sections: q.sections.filter((s) => !emptySection(s)) });
      if (part === 'items' && q.items.some(emptyItem)) onChange({ ...q, items: q.items.filter((i) => !emptyItem(i)) });
      return;
    }
    setOpen([...open, part]);
    entering.current = part;
    if (part === 'sections' && !q.sections.length) onChange({ ...q, sections: [blankSection(), blankSection()] });
    if (part === 'items' && !q.items.length) onChange({ ...q, items: [blankItem(q)] });
  };
  const changeMethod = (method: Method) => {
    onMethod(method);
    // 減点の間は出していなかった項目が、採点に使われるようになる
    if (partsOf(method).includes('items') && isFilled(q, 'items') && !open.includes('items')) setOpen([...open, 'items']);
  };
  const items: (MenuItem | 'line')[] = usable.map((p) => ({
    label: p.label, checked: open.includes(p.id), onSelect: () => toggle(p.id),
    // しまってあるだけで、採点には使われる
    hint: !open.includes(p.id) && isFilled(q, p.id) ? '入力済み' : undefined,
  }));
  if (onRemove) items.push('line', { label: <span style={{ paddingLeft: 24 }}>この設問を消す</span>, onSelect: onRemove });

  /** 配点を打って Enter で、次の設問の配点へ。窓の「添削を始める」は押さない */
  const pointsKey = (e: KeyboardEvent) => {
    if (e.key !== 'Enter') return;
    e.preventDefault();
    // 日本語の変換を確定する Enter では動かない
    if (!e.nativeEvent.isComposing && e.keyCode !== 229) onPointsEnter(e.shiftKey);
  };

  const summary = summaryOf(q);
  const wrong = mismatchesOf(q);
  const method = METHODS.find((m) => m.value === q.method);
  return (
    <div ref={root} role="group" aria-label={`問${q.id}`} className="t3-question">
      <BoxRow kind="tight">
        <Input aria-label="番号" placeholder="番号" value={reading ? '' : q.id} {...readingField(reading, late, 'is-id')} onChange={(e) => onTypeId(e.target.value)} />
        <Input inputMode="numeric" data-question-points aria-label={`問${q.id}の配点`} placeholder="配点" value={q.max}
          {...readingField(reading && !q.max, late, 'is-points t3-num')}
          enterKeyHint="next" onKeyDown={pointsKey}
          onChange={(e) => onChange({ ...q, max: e.target.value })} />
        <Select className={cx('is-method', reading && late && q.method === '減点' && 't3-reading')} aria-label={`問${q.id}の採点のしかた`} title={method && `${method.label}（${method.about}）`}
          options={METHODS} value={q.method} onChange={changeMethod} />
        {/* 合わない所も、決まりの要約と同じ場所に出す。行を差し込むと、打っている欄が下へ動く */}
        <span role="status" className="t3-small t3-muted flex min-w-0 flex-1 items-center gap-1.5" title={wrong.join('\n') || summary || undefined}>
          {wrong.length > 0 && <CircleAlert aria-hidden className="t3-warn" />}
          <span className={cx('min-w-0 truncate', wrong.length > 0 && 'text-(--t3-ink)')}>{wrong.length > 1 ? `${wrong[0]} ほか${wrong.length - 1}つ` : wrong[0] ?? summary}</span>
        </span>
        <IconButton label={`問${q.id}の決まりと操作`} aria-haspopup="menu" aria-expanded={!!menu} on={!!menu}
          onClick={(e) => setMenu(menu ? null : e.currentTarget)}><Ellipsis aria-hidden /></IconButton>
        {menu && <Menu anchor={menu} label={`問${q.id}の決まりと操作`} items={items} onClose={() => setMenu(null)} />}
      </BoxRow>

      {shows('sections') && <Sections q={q} previous={previous} onChange={onChange} />}
      {shows('cap') && (
        <label className="t3-box-row is-sub" data-part="cap">
          <Key>減点の上限</Key>
          <Input inputMode="numeric" className="is-points t3-num" aria-label="設問の減点の上限" placeholder="なし" value={q.cap}
            onChange={(e) => onChange({ ...q, cap: e.target.value })} />
          <span className="t3-small t3-muted">点</span>
        </label>
      )}
      {shows('items') && <Items q={q} onChange={onChange} />}
    </div>
  );
}

export function AssignmentForm({ draft, onChange, files, reading, missed, guessed, place, joined }: {
  /** 用紙を読んでいる間だけ渡す。これから埋まる所と、待ちを見せ始めてよいか */
  reading?: OpenParts & { late: boolean };
  /** 採点のしかたを、用紙の配点から仮に入れてある */
  guessed?: boolean;
  /** 答案から設問を読み取れず、まだ何も入れていない */
  missed?: boolean;
  draft: AssignmentDraft; onChange: (next: AssignmentDraft) => void;
  /** 「課題」の箱の先頭に置く、受け取った PDF の行 */
  files?: ReactNode;
  /** 同じ講座がもうある時の、入れ先を選ぶ行 */
  place?: ReactNode;
  /** 今ある講座に足す。設問はその講座の物を使うので、出さない */
  joined?: boolean;
}) {
  const { questions } = draft;
  const late = !!reading?.late;
  const list = useRef<HTMLDivElement>(null);
  const movePoints = (at: number, back: boolean) => {
    const to = nextPoints(at, questions.length, back);
    const input = to === null ? undefined : list.current?.querySelectorAll<HTMLInputElement>('[data-question-points]')[to];
    input?.focus();
    input?.select();
  };
  const [count, setCount] = useState(`${questions.length}`);
  useEffect(() => { setCount(`${questions.length}`); }, [questions.length]);
  const set = (next: QuestionRow[]) => onChange({ ...draft, questions: next });
  const total = questions.reduce((sum, q) => sum + (positive(q.max) ?? 0), 0);
  const first = questions[0];
  const canSpread = questions.length > 1 && !!first && positive(first.max) !== null && questions.some((q) => !q.max.trim());

  const changeCount = (value: string) => {
    setCount(value);
    const n = positive(value);
    // 打っている途中の小さい数では消さない（「12」の「1」で消えないように、減らすのは欄を出たとき）
    if (n !== null && n > questions.length && n <= MAX_QUESTIONS) set(resize(questions, n));
  };
  const settleCount = () => {
    const n = positive(count);
    if (n !== null && n < questions.length) {
      const next = resize(questions, n);
      set(next);
      setCount(`${next.length}`);
    } else setCount(`${questions.length}`);
  };

  return (
    <>
      <SectionTitle>課題</SectionTitle>
      <Box>
        {files}
        <label className="t3-box-row">
          <span className="t3-box-key">講座の名前</span>
          <Input data-autofocus autoFocus placeholder="例：英語 基礎演習" value={draft.course}
            {...readingField(!!reading?.course, late, 'min-w-0 flex-1', '読み取り中')}
            onChange={(e) => onChange({ ...draft, course: e.target.value })} />
        </label>
        <label className="t3-box-row">
          <span className="t3-box-key">第何回</span>
          <Input inputMode="numeric" value={reading?.round ? '' : draft.round} {...readingField(!!reading?.round, late, 'is-round t3-num')}
            onChange={(e) => onChange({ ...draft, round: e.target.value, roundSet: true })} />
        </label>
        {place}
      </Box>
      {!joined && <>

      <SectionTitle className="is-split"><span>設問</span><span role="status" className="t3-muted t3-num">{reading?.questions ? late && '読み取り中' : missed && !total ? '読み取れませんでした。手で入れてください' : `合計 ${total}点`}</span></SectionTitle>
      {questions.length > 1 && (
        <p className="t3-small is-lines t3-muted mb-2 px-4">{guessed ? '採点のしかたは、配点から仮に入れています。解答解説と違う所だけ直してください。直すと、同じ大問の続きにも入ります。' : '番号と採点のしかたは、同じ大問の続きにも入ります。違う所だけ直してください。'}</p>
      )}
      <Box ref={list}>
        {questions.map((q, i) => (
          <QuestionLine key={q.key} q={q} reading={!!reading?.questions} late={late}
            previous={questions.slice(0, i).reverse().find((x) => x.sections.length > 0) ?? null}
            initialOpen={q.saved !== null && (q.sections.length > 0 || q.items.length > 0 || !!q.cap) && questions.length <= 3}
            onChange={(next) => set(questions.map((x) => (x.key === q.key ? next : x)))}
            onMethod={(method) => set(changeMethodFrom(questions, i, method))}
            onTypeId={(id) => set(typeQuestionId(questions, i, id))}
            onPointsEnter={(back) => movePoints(i, back)}
            onRemove={questions.length > 1 ? () => set(questions.filter((x) => x.key !== q.key)) : undefined} />
        ))}
        {reading?.questions && late && [1, 2].map((n) => (
          <BoxRow key={n} kind="tight" aria-hidden>
            {[80, 64, 112].map((width) => <span key={width} className="t3-reading t3-reading-block" style={{ width }} />)}
          </BoxRow>
        ))}
        <BoxRow className="is-last">
          <Button size="small" variant="ghost" disabled={questions.length >= MAX_QUESTIONS} onClick={() => set(resize(questions, questions.length + 1))}>
            <Plus aria-hidden />設問を足す
          </Button>
          {canSpread && (
            <Button size="small" variant="ghost"
              onClick={() => set(questions.map((q) => (q.max.trim() ? q : { ...q, max: first.max, method: first.method })))}>
              空いている配点を問{first.id}と同じにする
            </Button>
          )}
          <label className="t3-small t3-muted ml-auto flex items-center gap-2">
            設問の数
            <Input inputMode="numeric" className="is-count t3-num" value={reading?.questions && count === '1' ? '' : count}
              onChange={(e) => changeCount(e.target.value)} onBlur={settleCount}
              onKeyDown={(e) => { if (e.key === 'Enter' && !e.nativeEvent.isComposing) { e.preventDefault(); settleCount(); } }} />
          </label>
        </BoxRow>
      </Box>
      </>}
    </>
  );
}
