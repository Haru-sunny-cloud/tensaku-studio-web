/** 別紙の「あなたの答案」の、まだ写していない行の案内。texts は欄ごとの行の文（写していない行は null）。
 * 1行でも残る欄は、文字にせず、手書きの切り抜きが載る（backend の answer_picture） */
export function transcriptHint(texts: (string | null)[][]): string {
  const left = (rows: (string | null)[]) => rows.filter((t) => t === null).length;
  const rest = texts.reduce((n, rows) => n + left(rows), 0);
  if (!rest) return '';
  if (texts.every((rows) => left(rows) === rows.length)) return '打たなければ、手書きのまま載ります。';
  const partly = texts.some((rows) => left(rows) > 0 && left(rows) < rows.length);
  return partly ? `あと${rest}行。今は手書きのまま載ります。` : `残りの${rest}行は、手書きのまま載ります。`;
}
