/** 保存できなかった物を、保存できたように見せないこと。サーバーは偽物で、架空の答案だけを使う。 */
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../src/api/client', async (original) => {
  const real = await original<typeof import('../src/api/client')>();
  const api = new Proxy({} as Record<string, unknown>, { get: (t, k: string) => (t[k] ??= vi.fn()) });
  return { ...real, api };
});
vi.mock('../src/api/events', () => ({ probeServer: vi.fn(async () => true), whenServerUp: vi.fn(async () => undefined) }));

import { api, ApiRequestError } from '../src/api/client';
import { losesOnLeave, watchLeaving } from '../src/lib/leaving';
import { useStudio } from '../src/store/studioStore';

const server = api as unknown as Record<string, ReturnType<typeof vi.fn>>;
const studio = () => useStudio.getState();
const refuse = (status: number, code: string) => new ApiRequestError(status, { code, message: '断られました。', fix: code === 'STORAGE_FAILED' ? '空き容量を作ってください。' : '', where: null, current_revision: null });
const KEY = 'p1/a1';
const seed = () => {
  const answer = { id: 'a1', assignment_id: 'as1', revision: 1, page_count: 1, layout_status: 'confirmed', status: 'editing', fields: [], issues: [], comments: [], judgements: [], correct: [], overall: null, source_name: '答案01' };
  const questions = ['1', '2'].map((id) => ({ id, title: '', max_points: 5, method: '減点', sections: [], items: [] }));
  useStudio.setState({
    project: { id: 'p1', name: '作り話', answers: [answer], assignments: [{ id: 'as1', course: '作り話', round: 1, questions }] }, answerId: 'a1', envelopes: { [KEY]: { answer, score: null, checks: [] } },
    commentDrafts: {}, issueDrafts: {}, unsavedDrafts: {}, toasts: [], saveState: 'idle', storage: null, inflight: 0, busy: null,
  } as never);
};
const saved = async (_p: string, _a: string, revision: number, body: { comments: object[] }) => {
  const env = studio().envelopes[KEY];
  return { ...env, answer: { ...env.answer, revision: revision + 1, comments: body.comments } };
};

beforeEach(() => {
  vi.useRealTimers();
  sessionStorage.clear();
  for (const fn of Object.values(server)) fn.mockReset();
  seed();
});

describe('保存先が断った時', () => {
  it('帯を出し、順番のままやり直し、書けたら帯が消える', async () => {
    vi.useFakeTimers();
    server.putComments.mockRejectedValueOnce(refuse(507, 'STORAGE_FAILED')).mockImplementation(saved);
    studio().setComment('1', { body: '短評' });
    await vi.advanceTimersByTimeAsync(700);
    expect(studio().storage).toBe('full');
    expect(losesOnLeave()).toBe(true);
    expect(studio().commentDrafts[`${KEY}/1`].body).toBe('短評');
    await vi.advanceTimersByTimeAsync(3100);
    expect(server.putComments).toHaveBeenCalledTimes(2);
    expect(studio().storage).toBeNull();
    expect(losesOnLeave()).toBe(false);
  });

  it('断られている間は「保存しました」と言わない。止まった知らせは出す', () => {
    useStudio.setState({ storage: 'full' });
    studio().toast({ tone: 'success', message: '設定を保存しました。' });
    expect(studio().toasts).toHaveLength(0);
    studio().toast({ tone: 'stop', message: '止まりました。' });
    expect(studio().toasts).toHaveLength(1);
  });
});

describe('サーバーが失敗した時', () => {
  const correct = async (_p: string, _a: string, r: number) => saved('', '', r, { comments: [] });

  it('後の保存ができても、残っている文があれば保存済みとは言わず、もう一度で送り直す', async () => {
    server.putComments.mockRejectedValueOnce(refuse(500, 'INTERNAL_ERROR')).mockImplementation(saved);
    server.putCorrect.mockImplementation(correct);
    studio().setComment('1', { body: '残る文' });
    await vi.waitFor(() => expect(studio().saveState).toBe('error'), { timeout: 2000 });
    studio().markCorrect('2', true);
    await vi.waitFor(() => expect(server.putCorrect).toHaveBeenCalled());
    await vi.waitFor(() => expect(studio().inflight).toBe(0));
    expect(studio().saveState).toBe('error');
    await studio().flushDrafts();
    expect(studio().commentDrafts).toEqual({});
    expect(studio().saveState).toBe('saved');
  });

  it('届かなかった ○ は「もう一度」で送り直す。後の操作が届いた後は、古い ○ を送らない', async () => {
    server.putCorrect.mockRejectedValueOnce(refuse(500, 'INTERNAL_ERROR')).mockImplementation(correct);
    studio().markCorrect('1', true);
    await vi.waitFor(() => expect(studio().saveState).toBe('error'));
    await studio().flushDrafts();
    expect(server.putCorrect).toHaveBeenCalledTimes(2);
    server.putCorrect.mockRejectedValueOnce(refuse(500, 'INTERNAL_ERROR'));
    studio().markCorrect('1', true);
    await vi.waitFor(() => expect(studio().saveState).toBe('error'));
    studio().markCorrect('1', false);
    await vi.waitFor(() => expect(studio().saveState).toBe('saved'));
    await studio().flushDrafts();
    expect(server.putCorrect).toHaveBeenCalledTimes(4);
  });
});

it('ほかのタブへ移った時は、打ったばかりの文をすぐに送る', async () => {
  server.putComments.mockImplementation(saved);
  const stop = watchLeaving();
  studio().setComment('1', { body: '打ったばかり' });
  const state = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden');
  document.dispatchEvent(new Event('visibilitychange'));
  await vi.waitFor(() => expect(server.putComments).toHaveBeenCalledTimes(1), { timeout: 200 });
  state.mockRestore();
  stop();
});
