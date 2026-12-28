/** 受け取った PDF を、答案と解答解説に分ける。配られる名前は毎回ちがうので、中身で決める。名前を見るのは、中身で決まらない時だけ */
import { useMemo, useRef, useState } from 'react';
import { api } from '../api/client';

/** scan は、字の入っていない絵だけの物（ふつうは手書きの答案）。確かめられなかった時は null */
export type PdfKind = 'answer' | 'scan' | 'answer_key' | 'unsure' | null;
export interface Received {
  file: File; kind: PdfKind; as: 'answer' | 'key';
  /** どちらか言い切れない。行に出して、人に確かめてもらう */
  unsure?: boolean;
  /** 人が決めた。後から何が来ても動かさない */
  fixed?: boolean;
}

const named = (f: File) => /解説|模範解答|解答例/.test(f.name.normalize('NFC'));
const sameFile = (a: File, b: File) => a.name === b.name && a.size === b.size && a.lastModified === b.lastModified;
/** 手書きの紙に見え、名前も解答解説ではない */
const handwritten = ({ kind, file }: Pick<Received, 'kind' | 'file'>) => kind === 'answer' || (kind === 'scan' && !named(file));

function sort(file: File, kind: PdfKind, trustName: boolean): Received {
  if (kind === 'answer_key') return { file, kind, as: 'key' };
  if (kind === 'answer') return { file, kind, as: 'answer' };
  const key = trustName && named(file);
  return { file, kind, as: key ? 'key' : 'answer', unsure: kind === 'unsure' && !key };
}

/** 言い切れない物は、答案があって解答解説だけがない時に、1つだけなら解答解説とみる */
function settle(items: Received[]): Received[] {
  const open = items.filter((x) => x.unsure && !x.fixed);
  if (!open.length) return items;
  const rest = items.filter((x) => !open.includes(x));
  const as = open.length === 1 && rest.some((x) => x.as === 'answer') && !rest.some((x) => x.as === 'key') ? 'key' : 'answer';
  return items.map((x) => (open.includes(x) ? { ...x, as } : x));
}

/** 置いた物を足す。解答解説は1つだけなので、新しい物に替わる。入れなかった解答解説は left に返す */
export function receive(items: Received[], files: File[], kinds: PdfKind[], to?: 'key'): { items: Received[]; left: File[] } {
  // 全部の名前に「解説」が付く時は、課題の名前とみる
  const trustName = files.length === 1 || !files.every(named);
  const fresh = files.map((f, i) => sort(f, kinds[i], trustName)).filter((x) => to || !items.some((o) => sameFile(o.file, x.file)));
  const now = items.find((x) => x.as === 'key');
  if (to) {
    const x = fresh[0];
    if (!x) return { items, left: [] };
    const others = items.filter((o) => !sameFile(o.file, x.file));
    // 解答解説がもうある所に、手書きの答案を置いた。置き場の間違いなので、答案に足す
    if (now?.kind === 'answer_key' && handwritten(x) && !sameFile(now.file, x.file)) return { items: settle([...others, { ...x, as: 'answer' }]), left: [] };
    return { items: [...others.filter((o) => o !== now), { ...x, as: 'key', unsure: x.kind === 'answer', fixed: true }], left: [] };
  }
  const [key, ...left] = fresh.filter((x) => x.as === 'key');
  if (!key) return { items: settle([...items, ...fresh]), left: [] };
  // 先に解答解説の所へ入っていた物が手書きなら、答案へ戻す
  const kept = items.flatMap((x): Received[] => (x !== now ? [x] : handwritten(x) || x.unsure ? [{ ...x, as: 'answer', fixed: false }] : []));
  return { items: settle([...kept, ...fresh.filter((x) => x.as === 'answer'), key]), left: left.map((x) => x.file) };
}

/** 答案と解答解説を入れ替える。解答解説にした時は、今の解答解説が答案になる */
export function turnOver(items: Received[], file: File): Received[] {
  const it = items.find((x) => x.file === file);
  if (!it) return items;
  return items.map((x) => (x === it || (it.as === 'answer' && x.as === 'key')
    ? { ...x, as: x.as === 'key' ? 'answer' : 'key', fixed: true, unsure: false } : x));
}

const kindOf = (file: File): Promise<PdfKind> => api.checkPdf(file, false).then((r) => r.kind, () => null);

/** left は、2つ目からの解答解説（受け取れなかった物） */
export function useReceivedPdfs(onLeft: (kept: File, left: File[]) => void) {
  const [items, setItems] = useState<Received[]>([]);
  const [sorting, setSorting] = useState(false);
  const now = useRef(items);
  /** 見分けは順に行う。先に置いた物が、後から置いた物を追い越されて消えないように */
  const line = useRef<{ last: Promise<void>; waiting: number }>({ last: Promise.resolve(), waiting: 0 });
  const put = (next: Received[]) => { now.current = next; setItems(next); };

  const add = (files: File[], to?: 'key') => {
    if (!files.length) return;
    const mine = line.current;
    mine.waiting += 1;
    setSorting(true);
    const kinds = Promise.all(files.map(kindOf));
    mine.last = mine.last.then(async () => {
      const found = await kinds;
      if (line.current !== mine) return;
      const { items: next, left } = receive(now.current, files, found, to);
      put(next);
      mine.waiting -= 1;
      if (!mine.waiting) setSorting(false);
      const key = next.find((x) => x.as === 'key');
      if (left.length && key) onLeft(key.file, left);
    });
  };
  const clear = () => {
    line.current = { last: Promise.resolve(), waiting: 0 };
    setSorting(false);
    put([]);
  };
  const remove = (files: File[]) => put(settle(now.current.filter((x) => !files.includes(x.file))));
  const turn = (file: File) => put(turnOver(now.current, file));
  const doubt = (file: File) => put(now.current.map((x) => (x.file === file && !x.fixed ? { ...x, unsure: true, fixed: true } : x)));

  // 解答解説だけが変わった時に、答案の読み取りをやり直さないよう、中身が同じ間は同じ並びを返す
  const last = useRef<File[]>([]);
  const answers = useMemo(() => {
    const next = items.filter((x) => x.as === 'answer').map((x) => x.file);
    if (next.length !== last.current.length || next.some((f, i) => f !== last.current[i])) last.current = next;
    return last.current;
  }, [items]);
  return {
    answers, answerKey: items.find((x) => x.as === 'key')?.file ?? null, sorting,
    isUnsure: (file: File) => items.some((x) => x.file === file && !!x.unsure),
    add, clear, remove, turn, doubt,
  };
}
export type ReceivedPdfs = ReturnType<typeof useReceivedPdfs>;
