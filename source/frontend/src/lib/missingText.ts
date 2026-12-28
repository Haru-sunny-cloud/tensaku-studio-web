/** 指摘の、書き出しに要るのに空いている欄。欄の名前と文言を、画面のどこでも同じにする */
import { joinFinding } from './findingText';
import type { IssueKind, IssueText } from '../types/contract';

export interface BlankText {
  field: 'issue-text';
  label: '文';
}

/** 書く欄は1つなので、何か書いてあればよい */
export function blankTexts(kind: IssueKind, text: IssueText): BlankText[] {
  return kind === '判読できない' || joinFinding(kind, text).trim() ? [] : [{ field: 'issue-text', label: '文' }];
}
