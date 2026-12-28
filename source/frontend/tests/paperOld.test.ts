import { describe, expect, it } from 'vitest';
import { isPaperOld } from '../src/lib/liveBuild';
import type { BuildState } from '../src/types/contract';

const done = (id: string, more: Partial<BuildState> = {}): BuildState =>
  ({ current: { id, status: 'succeeded' }, last_success: { id }, up_to_date: true, ...more }) as BuildState;
const at = (build: BuildState | undefined, ink = 'b2', pagesLoading = 0, asked: number | undefined = 7) => isPaperOld({
  builds: build ? { k: build } : {}, inks: { k: { id: ink, ink: {} as never } }, builtRevisions: asked === undefined ? {} : { k: asked }, pagesLoading,
}, 'k', 7);

describe('古い紙が残っている間は「反映中」を消さない', () => {
  it('全部そろえば消す', () => expect(at(done('b2'))).toBe(false));
  it('組み終わっても、赤入れが前の物なら消さない', () => expect(at(done('b2'), 'b1')).toBe(true));
  it('続きのページの絵が替わるまで消さない', () => expect(at(done('b2'), 'b2', 1)).toBe(true));
  it('保存してから組み始めるまでの間も消さない', () => expect(at(done('b2'), 'b2', 0, 6)).toBe(true));
  it('設定が変わって、組んだ物が古くなった時も出す', () => expect(at(done('b2', { up_to_date: false }))).toBe(true));
  it('まだ1度も組んでいない時と、組めなかった時は、ほかの知らせに任せる', () => {
    expect(at(undefined)).toBe(false);
    expect(at(done('b2', { up_to_date: false, current: { id: 'b3', status: 'failed' } as never }))).toBe(false);
  });
});
