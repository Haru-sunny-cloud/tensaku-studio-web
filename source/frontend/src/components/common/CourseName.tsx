/** 講座の名前。狭い所では途中を省き、見分けに要る終わりの「第N回」は残す */
export function CourseName({ name, className = '' }: { name: string; className?: string }) {
  const [, head, tail] = /^(.*?)(\s*第[^\s第]{1,6}回)$/.exec(name) ?? [null, name, ''];
  return (
    <span className={`flex min-w-0 ${className}`}>
      <span className="min-w-0 truncate">{head}</span>
      {tail && <span className="shrink-0 whitespace-pre">{` ${tail.trim()}`}</span>}
    </span>
  );
}
