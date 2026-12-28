/**
 * 講評の1つの欄と、保存する5つの部分の行き来。
 * 返却PDFは5つを見出しなしで順につなげて刷るので、画面でも同じつなぎ方で見せる。
 * 文の検査は部分ごとに決まりが違う（契約書 §3.5）。前に分けて書いた講評は、直した所の部分だけを書きかえ、ほかの部分の区切りを動かさない。
 */
import type { OverallComment } from '../types/contract';

type Key = keyof OverallComment;

export const OVERALL_ORDER: readonly Key[] = ['reply', 'strengths', 'mistakes', 'improvement', 'next'];

/**
 * 分けずに書いた講評を入れる部分。文の終わりがほかの答案と似ていないかの検査が、分けて書いたときと同じに働く。
 * 一言への応答には入れない（生徒の一言と照らす検査が全文にかかり、書き出しが止まることがある）
 */
const WHOLE: Key = 'next';

const SENTENCE_END = /[。！？!?][」』”）)]*\s*$/;
const blank = (s: string) => !s.trim();
const only = (text: string): OverallComment => ({ ...{ reply: '', strengths: '', mistakes: '', improvement: '', next: '' }, [WHOLE]: text });

/** 画面に出す文。空白だけの部分は返却PDFに刷られないので、つながない */
export function joinOverall(o: OverallComment): string {
  const texts = OVERALL_ORDER.map((k) => o[k]);
  return texts.filter((t) => !blank(t)).join('') || texts.join('');
}

/** 1つの欄で直した文を、5つの部分に戻す。つなぐと、必ず `text` と同じになる */
export function editOverall(before: OverallComment, text: string): OverallComment {
  const shown = joinOverall(before);
  if (text === shown) return before;
  if (blank(shown) || blank(text)) return only(text);

  // 変わった所は、前後の同じ字を除いた残り。絵文字を割らないよう、字の単位で見る
  const old = Array.from(shown);
  const now = Array.from(text);
  let head = 0;
  while (head < old.length && head < now.length && old[head] === now[head]) head++;
  let tail = 0;
  while (tail < old.length - head && tail < now.length - head && old[old.length - 1 - tail] === now[now.length - 1 - tail]) tail++;
  const end = old.length - tail;
  const added = now.slice(head, now.length - tail).join('');

  let at = 0;
  const parts = OVERALL_ORDER.filter((k) => !blank(before[k])).map((key) => {
    const chars = Array.from(before[key]);
    const from = at;
    at += chars.length;
    const cut = (a: number, b: number) => chars.slice(Math.max(0, a - from), Math.max(0, b - from)).join('');
    return { key, from, to: at, left: cut(from, head), right: cut(end, at) };
  });

  if (added) {
    if (head === 0 && end === old.length) return only(text);       // 全部を書き直した
    const touched = parts.filter((p) => p.from < end && p.to > head);
    if (touched.length) {
      // 書きかえた所。字が残る部分に入れ、どれも残らなければ最後の部分に入れる
      const into = touched.find((p) => p.left || p.right) ?? touched[touched.length - 1];
      if (into.left || !into.right) into.left += added;
      else into.right = added + into.right;
    } else {
      // 部分の境目に書き足した。前の文が終わっていれば、次の部分の頭に入れる
      const i = parts.findIndex((p) => p.from === head);
      const prev = i < 0 ? parts[parts.length - 1] : parts[i - 1];
      const next = parts[i];
      if (prev && (blank(added) || !SENTENCE_END.test(prev.left))) prev.left += added;
      else if (next) next.right = added + next.right;
      else if (prev.key !== WHOLE) parts.push({ key: WHOLE, from: at, to: at, left: added, right: '' });
      else prev.left += added;
    }
  }

  // 空白だけになった部分は刷られず、字が消えて見える。となりの部分に付ける
  const out = only('');
  let last: Key | null = null;
  let waiting = '';
  for (const { key, left, right } of parts) {
    const value = left + right;
    if (!blank(value)) {
      out[key] = waiting + value;
      waiting = '';
      last = key;
    } else if (last) out[last] += value;
    else waiting += value;
  }
  return out;
}
