import { describe, expect, it } from 'vitest';
import { groupChecks } from '../src/lib/groupChecks';
import type { Check } from '../src/types/contract';

const check = (code: string, question_id: string | null, message = code): Check =>
  ({ code, severity: 'stop', message, fix: '直し方', where: { answer_id: 'a1', page: null, question_id, issue_id: null, field_id: null } });

describe('直す所のまとめ方', () => {
  it('まだ採点していない設問は、項目がいくつあっても1件にまとめ、最初の設問へ移る', () => {
    const shown = groupChecks([check('STUDENT_NAME_REQUIRED', null), check('UNGRADED_ITEM', '2'), check('UNGRADED_ITEM', '2'), check('UNGRADED_ITEM', '3')]);
    expect(shown.map((c) => c.code)).toEqual(['STUDENT_NAME_REQUIRED', 'UNGRADED_ITEM']);
    expect(shown[1]).toMatchObject({ count: 2, where: { question_id: '2' } });
    expect(shown[1].message).toContain('2問');
  });
  it('1問だけなら、その設問の文のまま', () => {
    expect(groupChecks([check('UNGRADED_ITEM', '2', '問2: まだ'), check('UNGRADED_ITEM', '2', '問2: まだ')])).toMatchObject([{ message: '問2: まだ', fix: '直し方' }]);
  });
});
