/** 組版の失敗を、画面に出せる日本語にする。内部の文は「くわしく見る」の中だけに出す */
import type { Check } from '../types/contract';

export const BUILD_FAILED = '返却 PDF を作れませんでした。入力は残っています。';

const INTERNAL = /組版が止まりました[:：]|warnings\.warn|Traceback|File "|\.py\b|\w(Error|Exception|Warning)\b|(Error|Exception):|\/(Users|home|private|var|tmp)\//;
const JAPANESE = /[ぁ-んァ-ヶ一-龠]/;

export const isInternalText = (text: string) => !!text && (INTERNAL.test(text) || !JAPANESE.test(text));

/** 説明のない専門用語は、画面の欄の呼び名に直す */
const plain = (text: string) => text.replace(/大前提/g, '決まり');

export function readableCheck(raw: Check): Check {
  const check = { ...raw, message: plain(raw.message), fix: plain(raw.fix) };
  const message = isInternalText(check.message);
  const fix = isInternalText(check.fix);
  if (!message && !fix) return check;
  // 文の頭の「問1（ア）: 」は、場所の名前なので残す
  const name = /^(.{1,40}?)[:：]\s*組版が止まりました/.exec(check.message)?.[1];
  return {
    ...check,
    message: !message ? check.message : name ? `${name}: この所で返却 PDF を作れませんでした。` : BUILD_FAILED,
    fix: fix ? '' : check.fix,
  };
}

/** 1回押して直す場所へ移れる確認 */
export const canFix = ({ code, where, message }: Check) =>
  !!(where.issue_id || where.question_id || where.field_id || where.focus_key) || code.startsWith('OVERALL')
  || ['FIELD_REQUIRED', 'LAYOUT_UNCONFIRMED', 'NEEDS_TRANSCRIPTION', 'STUDENT_NAME_REQUIRED', 'GRADER_REQUIRED'].includes(code)
  || (code === 'MISSING_GLYPH' && /講評|氏名|一言|添削者|姓/.test(message));
