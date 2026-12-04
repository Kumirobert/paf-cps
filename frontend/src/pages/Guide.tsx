import type { ReactNode } from "react";
import { Loading, useLoad } from "../components/ui";

/** Small renderer for the user guide's Markdown: headings, paragraphs, lists, tables, bold, code. */
function inline(text: string, key: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).filter(Boolean).map((part, i) =>
    part.startsWith("**") ? <b key={`${key}-${i}`}>{part.slice(2, -2)}</b>
      : part.startsWith("`") ? <span key={`${key}-${i}`} className="mono">{part.slice(1, -1)}</span>
      : part);
}

function render(md: string): ReactNode[] {
  const out: ReactNode[] = [];
  const lines = md.split("\n");
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }
    if (line.startsWith("# ")) { out.push(<h1 key={i} style={{ marginBottom: 14 }}>{line.slice(2)}</h1>); i++; continue; }
    if (line.startsWith("## ")) { out.push(<h2 key={i} style={{ marginTop: 26, fontSize: 24 }}>{line.slice(3)}</h2>); i++; continue; }
    if (line.startsWith("|")) {
      const rows: string[][] = [];
      while (i < lines.length && lines[i].startsWith("|")) {
        if (!/^\|\s*-/.test(lines[i])) rows.push(lines[i].split("|").slice(1, -1).map((c) => c.trim()));
        i++;
      }
      const [head, ...body] = rows;
      out.push(
        <div key={`t${i}`} className="table-wrap" style={{ margin: "8px 0 14px" }}>
          <table><thead><tr>{head.map((h, j) => <th key={j}>{h}</th>)}</tr></thead>
            <tbody>{body.map((r, k) => <tr key={k}>{r.map((c, j) => <td key={j}>{inline(c, `${i}-${k}-${j}`)}</td>)}</tr>)}</tbody></table>
        </div>);
      continue;
    }
    if (/^(\d+\.|-) /.test(line)) {
      const ordered = /^\d+\./.test(line);
      const items: string[] = [];
      while (i < lines.length && /^(\d+\.|-) /.test(lines[i])) { items.push(lines[i].replace(/^(\d+\.|-) /, "")); i++; }
      const Tag = ordered ? "ol" : "ul";
      out.push(<Tag key={`l${i}`} style={{ paddingLeft: 22, lineHeight: 1.7, maxWidth: "75ch" }}>{items.map((t, k) => <li key={k}>{inline(t, `${i}-${k}`)}</li>)}</Tag>);
      continue;
    }
    const para: string[] = [];
    while (i < lines.length && lines[i].trim() && !/^(#|\||\d+\. |- )/.test(lines[i])) { para.push(lines[i]); i++; }
    out.push(<p key={`p${i}`} style={{ maxWidth: "75ch", lineHeight: 1.65 }}>{inline(para.join(" "), `p${i}`)}</p>);
  }
  return out;
}

export default function Guide() {
  const { data, error } = useLoad<string>("/guide");
  if (data === null) return <Loading error={error} />;
  return <article style={{ paddingBottom: 24 }}>{render(data)}</article>;
}
