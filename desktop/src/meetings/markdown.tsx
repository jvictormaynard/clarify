import type { ReactNode } from "react";

// Model text is rendered only as React text nodes, never as HTML. The subset
// covers what meeting notes and assistant answers use: headings, bullet and
// numbered lists, paragraphs, bold, italic, inline code and transcript
// citations such as [12:40, Ana].
const token = /(\*\*[^*\n]+\*\*|`[^`\n]+`|(?<![\w*])\*[^*\s][^*\n]*\*(?![\w*])|(?<!\w)_[^_\s][^_\n]*_(?!\w)|\[\d{1,2}:\d{2}(?::\d{2})?(?:,\s*[^\]\n]{1,80})?\])/g;
const bullet = /^[-*+]\s+/;
const numbered = /^\d{1,3}[.)]\s+/;

/** While text streams in, hide an opening marker until its closing marker arrives. */
function settle(line: string) {
  if ((line.match(/\*\*/g)?.length ?? 0) % 2) line = line.replace(/\*\*(?!.*\*\*)/, "");
  if ((line.match(/`/g)?.length ?? 0) % 2) line = line.replace(/`(?!.*`)/, "");
  return line;
}

function inline(text: string): ReactNode[] {
  return text.split(token).map((part, index) => {
    if (index % 2 === 0) return part;
    if (part.startsWith("**")) return <strong key={index}>{part.slice(2, -2)}</strong>;
    if (part.startsWith("`")) return <code key={index}>{part.slice(1, -1)}</code>;
    if (part.startsWith("[")) return <span key={index} className="meeting-citation">{part}</span>;
    return <em key={index}>{part.slice(1, -1)}</em>;
  });
}

export function MarkdownText({ source, streaming = false, className }: {
  source: string;
  streaming?: boolean;
  className?: string;
}) {
  const lines = source.split(/\r?\n/);
  if (streaming && lines.length) lines[lines.length - 1] = settle(lines[lines.length - 1]);
  const blocks: ReactNode[] = [];
  let index = 0;
  while (index < lines.length) {
    const key = index;
    const line = lines[index++].trim();
    if (!line) continue;
    const heading = /^#{1,6}\s+(.+)$/.exec(line);
    const list = bullet.test(line) ? bullet : numbered.test(line) ? numbered : null;
    if (heading) {
      blocks.push(<h3 key={key}>{inline(heading[1])}</h3>);
    } else if (list) {
      const items = [line.replace(list, "")];
      while (index < lines.length && list.test(lines[index].trim())) items.push(lines[index++].trim().replace(list, ""));
      const children = items.map((item, itemIndex) => <li key={itemIndex}>{inline(item)}</li>);
      blocks.push(list === numbered ? <ol key={key}>{children}</ol> : <ul key={key}>{children}</ul>);
    } else {
      blocks.push(<p key={key}>{inline(line)}</p>);
    }
  }
  return <div className={className ? `meeting-rich-text ${className}` : "meeting-rich-text"}>{blocks}</div>;
}
