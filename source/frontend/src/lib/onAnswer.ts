/** 「答案の上」の自動の文（契約書 §3.3。サーバーと同じ式で先に表示する） */
export function composeOnAnswer(errorKind: string, corrected: string): string {
  let k = errorKind.trim();
  if (k && !k.endsWith('。')) k += '。';
  const c = corrected.trim();
  if (!c) return k;
  if (c.includes('。')) return k + c; // 文で書いてあれば、そのまま刷る
  const japanese = /[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff々]/.test(c);
  return japanese ? `${k}「${c}」と直しましょう。` : `${k}“${c}” と直しましょう。`;
}

/** 記号や点数を人が打っていないか（自動で付くので、文には書かない） */
export function hasReservedMark(text: string): boolean {
  return /（[ア-ン]）|[−\-－]\s*[0-9０-９]+\s*点/.test(text);
}

export const charCount = (text: string): number => Array.from(text.replace(/\s/g, '')).length;

/** 「判読できない」のときに紙へ刷る文（サーバーの printed_text と同じ） */
export const UNREADABLE_TEXT = '判読できない字は採点しません。';
