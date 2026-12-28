import { describe, expect, it } from 'vitest';
import { receive, turnOver, type PdfKind, type Received } from '../src/lib/receivedPdfs';

const pdf = (name: string) => new File([name], name, { lastModified: 1 });
const drop = (items: Received[], ...files: [File, PdfKind][]) => receive(items, files.map(([f]) => f), files.map(([, k]) => k)).items;
const look = (items: Received[]) => ({
  answers: items.filter((x) => x.as === 'answer').map((x) => x.file.name), key: items.find((x) => x.as === 'key')?.file.name ?? null,
  unsure: items.filter((x) => x.unsure).map((x) => x.file.name),
});
const [a, b, key] = [pdf('0-1-T.pdf'), pdf('0-2-T.pdf'), pdf('ある講座（第５回）.pdf')];

describe('答案と解答解説の見分け', () => {
  it('名前に「解説」がなくても、中身で分ける。置く順番も、一度に置くかも問わない', () => {
    const want = { answers: ['0-1-T.pdf', '0-2-T.pdf'], key: key.name, unsure: [] };
    expect(look(drop([], [a, 'scan'], [b, 'scan'], [key, 'answer_key']))).toEqual(want);
    expect(look(drop([], [key, 'answer_key'], [a, 'scan'], [b, 'scan']))).toEqual(want);
    expect(look(drop(drop(drop([], [key, 'answer_key']), [a, 'scan']), [b, 'scan']))).toEqual(want);
    expect(look(drop(drop([], [a, 'scan'], [b, 'scan']), [key, 'answer_key']))).toEqual(want);
  });

  it('名前に「解説」があっても、中身が答案なら答案', () => {
    expect(look(drop([], [pdf('英文解説講座_1.pdf'), 'answer']))).toMatchObject({ answers: ['英文解説講座_1.pdf'], key: null });
    // 絵だけの物は名前も見る。ただし、全部に付く時は課題の名前
    expect(look(drop([], [pdf('解説.pdf'), 'scan'], [a, 'scan']))).toMatchObject({ answers: [a.name], key: '解説.pdf' });
    expect(look(drop([], [pdf('解説1.pdf'), 'scan'], [pdf('解説2.pdf'), 'scan']))).toMatchObject({ answers: ['解説1.pdf', '解説2.pdf'], key: null });
  });

  it('言い切れない物は印を付ける。答案があって解答解説がなければ、解答解説の所へ', () => {
    const odd = pdf('x.pdf');
    expect(look(drop([], [odd, 'unsure']))).toEqual({ answers: ['x.pdf'], key: null, unsure: ['x.pdf'] });
    expect(look(drop(drop([], [odd, 'unsure']), [a, 'scan']))).toEqual({ answers: [a.name], key: 'x.pdf', unsure: ['x.pdf'] });
    expect(look(drop([], [odd, 'unsure'], [a, 'scan'], [key, 'answer_key']))).toEqual({ answers: ['x.pdf', a.name], key: key.name, unsure: ['x.pdf'] });
  });

  it('置き場を取り違えても、どちらも消えない', () => {
    const first = receive([], [a], ['scan'], 'key').items;
    expect(look(first).key).toBe(a.name);
    expect(look(drop(first, [key, 'answer_key']))).toMatchObject({ answers: [a.name], key: key.name });
    const other = receive(drop([], [key, 'answer_key']), [a], ['scan'], 'key').items;
    expect(look(other)).toMatchObject({ answers: [a.name], key: key.name });
  });

  it('1回で入れ替わり、人が決めた物は、後から置いても動かない', () => {
    const odd = pdf('x.pdf');
    const wrong = drop([], [a, 'scan'], [odd, 'unsure']);
    const turned = turnOver(wrong, a);
    expect(look(turned)).toEqual({ answers: ['x.pdf'], key: a.name, unsure: [] });
    expect(look(drop(turned, [b, 'scan']))).toEqual({ answers: ['x.pdf', b.name], key: a.name, unsure: [] });
  });

  it('同じ物は1つだけ。2つ目からの解答解説は、答案に混ぜずに返す', () => {
    expect(look(drop(drop([], [a, 'scan']), [a, 'scan'])).answers).toEqual([a.name]);
    const two = receive([], [key, pdf('別の回.pdf')], ['answer_key', 'answer_key']);
    expect(look(two.items)).toEqual({ answers: [], key: key.name, unsure: [] });
    expect(two.left.map((f) => f.name)).toEqual(['別の回.pdf']);
  });
});
