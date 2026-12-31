// Render an answer: paragraphs, bullet/numbered lists, pipe tables, **bold**, and
// citation markers [n] as buttons that open the cited source.
import type { ReactNode } from "react";

type Cite = (n: number) => void;
type Fmt = (text: string) => string;
const same: Fmt = (x) => x;

/** Dates with a time, coordinate pairs and signed or hyphenated numbers. */
const LTR = /\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2})?(?: ?UTC)?)?|-?\d+\.\d+, ?-?\d+\.\d+|(?<![\p{L}\d-])-\d+(?:\.\d+)?|(?<![\p{L}\d-])\d+(?:[-/:]\d+)+/gu;

/** Inside Arabic text a browser shows 2026-11-05 as 05-11-2026: keep such parts left to right. */
export function mixed(text: string, key: string, fmt: Fmt = same): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  for (const m of text.matchAll(LTR)) {
    if (m.index > last) out.push(fmt(text.slice(last, m.index)));
    out.push(<bdi key={`${key}-n${m.index}`} dir="ltr">{fmt(m[0])}</bdi>);
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push(fmt(text.slice(last)));
  return out;
}

function inline(text: string, onCite: Cite | null, valid: Set<number>, key: string, fmt: Fmt = same): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /(\*\*[^*]+\*\*|\[\d+\](?:\[\d+\])*)/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let i = 0;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) out.push(...mixed(text.slice(last, m.index), `${key}-${i}`, fmt));
    const tok = m[0];
    if (tok.startsWith("**")) {
      out.push(<strong key={`${key}-b${i}`}>{mixed(tok.slice(2, -2), `${key}-b${i}`, fmt)}</strong>);
    } else {
      for (const n of tok.match(/\d+/g) ?? []) {
        const num = Number(n);
        out.push(
          onCite && valid.has(num) ? (
            <button
              key={`${key}-c${i}-${n}`}
              type="button"
              onClick={() => onCite(num)}
              className="mx-0.5 inline-flex h-5 min-w-5 items-center justify-center rounded bg-teal-100 px-1 align-text-top text-xs font-semibold text-teal-800 hover:bg-teal-200"
            >
              {n}
            </button>
          ) : (
            <sup key={`${key}-c${i}-${n}`}>[{n}]</sup>
          ),
        );
      }
    }
    last = m.index + tok.length;
    i += 1;
  }
  if (last < text.length) out.push(...mixed(text.slice(last), `${key}-z`, fmt));
  return out;
}

const isRow = (l: string) => /^\s*\|.*\|\s*$/.test(l);
const isSep = (l: string) => /^\s*\|?\s*:?-{2,}/.test(l) && /^[\s|:-]+$/.test(l);
const bullet = /^\s*(?:[-*•]|\d+[.)])\s+/;

export function renderAnswer(text: string, onCite: Cite | null, valid: Set<number>, fmt: Fmt = same): ReactNode[] {
  const lines = text.split("\n");
  const nodes: ReactNode[] = [];
  let i = 0;
  let k = 0;
  while (i < lines.length) {
    const line = lines[i] ?? "";
    if (isRow(line)) {
      const rows: string[][] = [];
      while (i < lines.length && isRow(lines[i] ?? "")) {
        if (!isSep(lines[i] ?? "")) rows.push((lines[i] ?? "").trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim()));
        i += 1;
      }
      const [head, ...body] = rows;
      nodes.push(
        <div key={`t${k++}`} className="my-2 overflow-x-auto">
          <table className="min-w-full border-collapse text-sm">
            <thead>
              <tr>{head?.map((c, j) => <th key={j} className="border border-slate-300 bg-slate-50 px-2 py-1 text-start"><bdi>{inline(c, onCite, valid, `h${k}${j}`, fmt)}</bdi></th>)}</tr>
            </thead>
            <tbody>
              {body.map((r, ri) => (
                <tr key={ri}>{r.map((c, j) => <td key={j} className="border border-slate-300 px-2 py-1"><bdi>{inline(c, onCite, valid, `d${k}${ri}${j}`, fmt)}</bdi></td>)}</tr>
              ))}
            </tbody>
          </table>
        </div>,
      );
      continue;
    }
    if (bullet.test(line)) {
      const ordered = /^\s*\d/.test(line);
      const items: string[] = [];
      while (i < lines.length && bullet.test(lines[i] ?? "")) {
        items.push((lines[i] ?? "").replace(bullet, ""));
        i += 1;
      }
      const Tag = ordered ? "ol" : "ul";
      nodes.push(
        <Tag key={`l${k++}`} className={`my-1 ps-5 ${ordered ? "list-decimal" : "list-disc"}`}>
          {items.map((it, j) => <li key={j}>{inline(it, onCite, valid, `li${k}${j}`, fmt)}</li>)}
        </Tag>,
      );
      continue;
    }
    if (line.trim()) {
      const heading = /^#{1,4}\s+/.test(line);
      nodes.push(
        <p key={`p${k++}`} className={heading ? "mt-2 font-semibold" : "my-1"}>
          {inline(line.replace(/^#{1,4}\s+/, ""), onCite, valid, `p${k}`, fmt)}
        </p>,
      );
    }
    i += 1;
  }
  return nodes;
}
