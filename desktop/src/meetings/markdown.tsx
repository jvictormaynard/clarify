import { memo, type ReactNode } from "react";
import { meetingFormat } from "../pages/meetings-copy";

/** Called with the cited time in seconds, such as 760 for [12:40, Ana]. */
export type CiteHandler = (seconds: number) => void;
const citation = /^\[(\d{1,2}(?::\d{2}){1,2})(?:,\s*[^\]]+)?\]$/;

/** Seconds from a citation such as [12:40, Ana] or [1:02:15]. */
export function citedSeconds(text: string) {
  const time = citation.exec(text)?.[1];
  return time ? time.split(":").reduce((total, part) => total * 60 + Number(part), 0) : null;
}

// Model text is rendered only as React text nodes, never as HTML. The subset
// covers what meeting notes and assistant answers use: headings, nested bullet
// and numbered lists, simple tables, fenced code, paragraphs, bold, italic,
// inline code and transcript citations such as [12:40, Ana].
const token = /(\*\*[^*\n]+\*\*|`[^`\n]+`|(?<![\w*])\*[^*\s][^*\n]*\*(?![\w*])|(?<!\w)_[^_\s][^_\n]*_(?!\w)|\[\d{1,2}:\d{2}(?::\d{2})?(?:,\s*[^\]\n]{1,80})?\])/g;
const listItem = /^(\s*)(?:([-*+])|(\d{1,3})[.)])\s+(.*)$/;
const fence = /^\s*(```|~~~)/;
const tableRow = /^\s*\|.*\|\s*$/;
const tableRule = /^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?\s*$/;

/** While text streams in, hide an opening marker until its closing marker arrives. */
function settle(line: string) {
  if ((line.match(/\*\*/g)?.length ?? 0) % 2) line = line.replace(/\*\*(?!.*\*\*)/, "");
  if ((line.match(/`/g)?.length ?? 0) % 2) line = line.replace(/`(?!.*`)/, "");
  return line;
}

function inline(text: string, onCite?: CiteHandler): ReactNode[] {
  return text.split(token).map((part, index) => {
    if (index % 2 === 0) return part;
    if (part.startsWith("**")) return <strong key={index}>{part.slice(2, -2)}</strong>;
    if (part.startsWith("`")) return <code key={index}>{part.slice(1, -1)}</code>;
    if (part.startsWith("[")) {
      const seconds = onCite ? citedSeconds(part) : null;
      return seconds === null
        ? <span key={index} className="meeting-citation">{part}</span>
        : <button key={index} type="button" className="meeting-citation"
          aria-label={meetingFormat("askCitation", { time: part.slice(1, -1) })}
          onClick={() => onCite!(seconds)}>{part}</button>;
    }
    return <em key={index}>{part.slice(1, -1)}</em>;
  });
}

type Item = { indent: number; ordered: boolean; number: number; text: string; children: Item[] };

/** Nest list lines by indentation. A deeper line belongs to the item above it. */
function nest(lines: string[]) {
  const root: Item[] = [];
  const stack: Item[] = [];
  for (const line of lines) {
    const match = listItem.exec(line)!;
    const item = { indent: match[1].replace(/\t/g, "  ").length, ordered: !match[2], number: Number(match[3] ?? 1), text: match[4], children: [] };
    while (stack.length && stack.at(-1)!.indent >= item.indent) stack.pop();
    (stack.at(-1)?.children ?? root).push(item);
    stack.push(item);
  }
  return root;
}

function List({ items, onCite }: { items: Item[]; onCite?: CiteHandler }): ReactNode {
  // Siblings with a different marker start a new list, as in CommonMark.
  const groups: Item[][] = [];
  for (const item of items) {
    const group = groups.at(-1);
    if (group && group[0].ordered === item.ordered) group.push(item);
    else groups.push([item]);
  }
  return groups.map((group, index) => {
    const children = group.map((item, itemIndex) => <li key={itemIndex} dir="auto">
      {inline(item.text, onCite)}
      {item.children.length > 0 && <List items={item.children} onCite={onCite} />}
    </li>);
    return group[0].ordered
      ? <ol key={index} start={group[0].number === 1 ? undefined : group[0].number}>{children}</ol>
      : <ul key={index}>{children}</ul>;
  });
}

function cells(line: string) {
  return line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map(cell => cell.trim());
}

export const MarkdownText = memo(function MarkdownText({ source, streaming = false, className, onCite }: {
  source: string;
  streaming?: boolean;
  className?: string;
  /** Makes each citation a button that shows its line in the transcript. */
  onCite?: CiteHandler;
}) {
  const lines = source.split(/\r?\n/);
  if (streaming && lines.length) lines[lines.length - 1] = settle(lines[lines.length - 1]);
  const blocks: ReactNode[] = [];
  let index = 0;
  while (index < lines.length) {
    const key = index;
    const raw = lines[index++];
    const line = raw.trim();
    if (!line) continue;
    if (fence.test(raw)) {
      // An unclosed fence runs to the end, as it does while an answer streams in.
      const code: string[] = [];
      while (index < lines.length && !fence.test(lines[index])) code.push(lines[index++]);
      index++;
      blocks.push(<pre key={key} className="meeting-code" tabIndex={0}><code>{code.join("\n")}</code></pre>);
      continue;
    }
    if (tableRow.test(raw) && index < lines.length && tableRule.test(lines[index])) {
      const head = cells(raw);
      const rows: string[][] = [];
      index++;
      while (index < lines.length && tableRow.test(lines[index])) rows.push(cells(lines[index++]));
      blocks.push(<div key={key} className="meeting-table" tabIndex={0}>
        <table>
          <thead><tr>{head.map((cell, cellIndex) => <th key={cellIndex} dir="auto">{inline(cell, onCite)}</th>)}</tr></thead>
          <tbody>{rows.map((row, rowIndex) => <tr key={rowIndex}>
            {head.map((_, cellIndex) => <td key={cellIndex} dir="auto">{inline(row[cellIndex] ?? "", onCite)}</td>)}
          </tr>)}</tbody>
        </table>
      </div>);
      continue;
    }
    const heading = /^#{1,6}\s+(.+)$/.exec(line);
    if (heading) {
      blocks.push(<h3 key={key} dir="auto">{inline(heading[1], onCite)}</h3>);
    } else if (listItem.test(raw)) {
      const items = [raw];
      while (index < lines.length && listItem.test(lines[index])) items.push(lines[index++]);
      blocks.push(<List key={key} items={nest(items)} onCite={onCite} />);
    } else {
      blocks.push(<p key={key} dir="auto">{inline(line, onCite)}</p>);
    }
  }
  return <div className={className ? `meeting-rich-text ${className}` : "meeting-rich-text"}>{blocks}</div>;
});
