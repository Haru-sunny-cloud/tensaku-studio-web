/** 受け取った PDF を、課題を作る前に確かめる。壊れた物・パスワード付き・A4 縦でない物は、入れた所で分かるようにする */
import { useEffect, useState } from 'react';
import { api, toApiRequestError } from '../api/client';

const [answers, keys] = [new WeakMap<File, Promise<string | null>>(), new WeakMap<File, Promise<string | null>>()];

/** 受け取れない理由。受け取れるなら null。確かめられなかった時（つながらないなど）も null にして、次にまた確かめる */
export function whyUnreadable(file: File, answerSheet = true): Promise<string | null> {
  const known = answerSheet ? answers : keys;
  const before = known.get(file);
  if (before) return before;
  const asked = api.checkPdf(file, answerSheet).then(() => null, (e: unknown) => {
    const err = toApiRequestError(e);
    if (err.error.code.startsWith('PDF_')) return `${err.error.message}${err.error.fix}`;
    known.delete(file);
    return null;
  });
  known.set(file, asked);
  return asked;
}

export interface Checked { files: File[]; good: File[]; bad: { file: File; why: string }[] }

/** 確かめ終わるまで null */
export function useReadable(files: File[], answerSheet = true): Checked | null {
  const [done, setDone] = useState<Checked | null>(null);
  useEffect(() => {
    let alive = true;
    void Promise.all(files.map((f) => whyUnreadable(f, answerSheet))).then((whys) => {
      if (!alive) return;
      setDone({ files, good: files.filter((_, i) => !whys[i]), bad: files.flatMap((file, i) => (whys[i] ? [{ file, why: whys[i] }] : [])) });
    });
    return () => { alive = false; };
  }, [files, answerSheet]);
  return done?.files === files ? done : null;
}
