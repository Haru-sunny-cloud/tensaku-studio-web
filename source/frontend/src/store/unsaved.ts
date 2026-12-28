/**
 * まだサーバーに届いていない入力の控え。再読み込みで消えないように sessionStorage に置く。
 * 生徒の氏名・一言・答案の文（転記・対象の語句・読み取り候補）は残さない。
 */
import type { Answer, CommentInput, IssueText, OverallComment } from '../types/contract';
import type { PendingIssue } from './studioStore';

export interface Unsaved {
  unsavedDrafts: Record<string, PendingIssue[]>;
  issueDrafts: Record<string, IssueText>;
  commentDrafts: Record<string, CommentInput>;
  overallDrafts: Record<string, OverallComment>;
}

/** 書きかけの文が、何を直した物か。was は直す前に保存してあった文、at は書いた時刻 */
interface Origin { now: string; was: string; at: number }
const ORIGINS = 'tensaku_studio_unsaved_from';
let origins: Record<string, Origin> = {};
const plain = (v: object | null | undefined) => JSON.stringify(Object.entries(v ?? {}).filter(([, x]) => x !== '' && x !== null).sort(([a], [b]) => (a < b ? -1 : 1)));

/** 書きかけと同じ所の、保存してある文 */
const savedAt = (key: string, answer: Answer): object | null | undefined => {
  const [, , id] = key.split('/');
  if (!id) return answer.overall;
  const issue = answer.issues.find((i) => i.id === id);
  if (issue) return issue.text;
  const c = answer.comments.find((x) => x.question_id === id);
  return c && { question_id: c.question_id, title: c.title, body: c.body };
};

/**
 * 控えより後に、別のタブなどで書き直してあるか。複製したタブや、閉じたタブを開き直した時の古い控えで、新しい文を上書きしない。
 * 送った直後に読み込み直した分（保存の時刻が、書いた時刻とほぼ同じ）は、古い控えとみなさない。
 */
export function isOutdated(key: string, answer: Answer): boolean {
  const from = origins[key];
  const saved = savedAt(key, answer);
  if (!from || !saved) return false;
  const text = plain(saved);
  return text !== from.was && text !== from.now && Date.parse(answer.updated_at) > from.at + 10_000;
}

const KEY = 'tensaku_studio_unsaved';
const empty = (): Unsaved => ({ unsavedDrafts: {}, issueDrafts: {}, commentDrafts: {}, overallDrafts: {} });

const bare = (p: PendingIssue): PendingIssue => ({
  ...p,
  saving: false,
  resumed: true,
  target: { ...p.target, text: '', text_source: null },
  snap: { ...p.snap, target: null, alternatives: [], units: [], text_candidates: [] },
  altIndex: -1,
});

export function loadUnsaved(): Unsaved {
  try {
    origins = JSON.parse(sessionStorage.getItem(ORIGINS) ?? '{}') as typeof origins;
    const raw = sessionStorage.getItem(KEY);
    return raw ? { ...empty(), ...JSON.parse(raw) } : empty();
  } catch {
    return empty();
  }
}

export function saveUnsaved(s: Unsaved & { envelopes: Record<string, { answer: Answer }> }) {
  try {
    origins = Object.fromEntries(Object.entries({ ...s.issueDrafts, ...s.commentDrafts, ...s.overallDrafts }).flatMap(([k, draft]) => {
      const now = plain(draft);
      if (origins[k]?.now === now) return [[k, origins[k]]];
      const answer = s.envelopes[k.split('/').slice(0, 2).join('/')]?.answer;
      return answer ? [[k, { now, was: plain(savedAt(k, answer)), at: Date.now() }]] : [];
    }));
    sessionStorage.setItem(ORIGINS, JSON.stringify(origins));
    const data: Unsaved = {
      unsavedDrafts: Object.fromEntries(Object.entries(s.unsavedDrafts).map(([k, list]) => [k, list.map(bare)])),
      issueDrafts: s.issueDrafts,
      commentDrafts: s.commentDrafts,
      overallDrafts: s.overallDrafts,
    };
    if (Object.values(data).some((m) => Object.keys(m).length > 0)) sessionStorage.setItem(KEY, JSON.stringify(data));
    else sessionStorage.removeItem(KEY);
  } catch {
    /* 保存できなくても画面は動く */
  }
}
