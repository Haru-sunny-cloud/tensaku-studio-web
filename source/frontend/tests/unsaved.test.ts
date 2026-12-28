/** 再読み込みで戻す控え。複製したタブの古い控えで、後から書き直した文を上書きしないこと。 */
import { beforeEach, expect, it, vi } from 'vitest';
import { isOutdated, loadUnsaved, saveUnsaved } from '../src/store/unsaved';

const KEY = 'p1/a1/2';
const answer = (body: string, updated_at: string) => ({ issues: [], comments: [{ question_id: '2', title: '問2', body, legacy: {} }], overall: {}, updated_at }) as never;
const write = (saved: string, draft: string) => saveUnsaved({
  unsavedDrafts: {}, issueDrafts: {}, overallDrafts: {}, commentDrafts: { [KEY]: { question_id: '2', title: '問2', body: draft } as never },
  envelopes: { 'p1/a1': { answer: answer(saved, '2026-01-01T00:00:00Z') } },
});

beforeEach(() => { sessionStorage.clear(); vi.useFakeTimers({ now: new Date('2026-01-01T10:00:00Z') }); write('前の文', '前の文を直'); loadUnsaved(); });

it('保存してある文が、書き始めた時のままなら送る', () => expect(isOutdated(KEY, answer('前の文', '2026-01-01T12:00:00Z'))).toBe(false));
it('もう届いていた文は、古い控えとみなさない', () => expect(isOutdated(KEY, answer('前の文を直', '2026-01-01T12:00:00Z'))).toBe(false));
it('打っている途中で読み込み直した分は、続きを残す', () => expect(isOutdated(KEY, answer('前の文を', '2026-01-01T10:00:01Z'))).toBe(false));
it('後から別の文に書き直してあれば、古い控えを入れない', () => expect(isOutdated(KEY, answer('書き直した文', '2026-01-01T12:00:00Z'))).toBe(true));
