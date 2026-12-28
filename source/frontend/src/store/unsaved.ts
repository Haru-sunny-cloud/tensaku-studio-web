/**
 * まだサーバーに届いていない入力の控え。再読み込みで消えないように sessionStorage に置く。
 * 生徒の氏名・一言・答案の文（転記・対象の語句・読み取り候補）は残さない。
 */
import type { CommentInput, IssueText, OverallComment } from '../types/contract';
import type { PendingIssue } from './studioStore';

export interface Unsaved {
  unsavedDrafts: Record<string, PendingIssue[]>;
  issueDrafts: Record<string, IssueText>;
  commentDrafts: Record<string, CommentInput>;
  overallDrafts: Record<string, OverallComment>;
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
    const raw = sessionStorage.getItem(KEY);
    return raw ? { ...empty(), ...JSON.parse(raw) } : empty();
  } catch {
    return empty();
  }
}

export function saveUnsaved(s: Unsaved) {
  try {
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
