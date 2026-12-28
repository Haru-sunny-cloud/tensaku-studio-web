/** 書く欄に入った時に、答案の紙を、写す所（記名欄・講評欄・一言欄）の見える位置へ動かす。受けるのは AnswerCanvas */
import type { FieldRole } from '../types/contract';

export const SHOW_FIELD = 'tensaku:show-field';
export const showField = (role: FieldRole) => { window.dispatchEvent(new CustomEvent(SHOW_FIELD, { detail: role })); };
