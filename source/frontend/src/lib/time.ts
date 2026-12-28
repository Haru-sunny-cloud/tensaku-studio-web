/** 今日なら時刻、今年なら月日と時刻、それより前は年月日 */
export function shortTime(date: Date): string {
  const now = new Date();
  const time = `${date.getHours()}:${`${date.getMinutes()}`.padStart(2, '0')}`;
  if (date.toDateString() === now.toDateString()) return time;
  const day = `${date.getMonth() + 1}/${date.getDate()}`;
  return date.getFullYear() === now.getFullYear() ? `${day} ${time}` : `${date.getFullYear()}/${day}`;
}
