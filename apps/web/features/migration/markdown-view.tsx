import { Fragment } from "react";
import { parseMarkdown, safeHref, type Inline } from "@/lib/markdown";
import type { Citation } from "@/lib/types";

/** Renders AI-written markdown as React elements only (no raw HTML). Known rule ids link to their cited source. */
export function MarkdownView({ md, citations }: { md: string; citations: Map<string, Citation> }) {
  const blocks = parseMarkdown(md, new Set(citations.keys()));
  const inl = (xs: Inline[]) => xs.map((x, i) => <Fragment key={i}>{renderInline(x, citations)}</Fragment>);
  return (
    <div className="grid gap-2">
      {blocks.map((b, i) => {
        if (b.type === "heading") return <h4 key={i} className="font-semibold">{inl(b.inline)}</h4>;
        if (b.type === "para") return <p key={i}>{inl(b.inline)}</p>;
        const Tag = b.ordered ? "ol" : "ul";
        return (
          <Tag key={i} className={`ml-5 ${b.ordered ? "list-decimal" : "list-disc"}`}>
            {b.items.map((it, j) => <li key={j}>{inl(it)}</li>)}
          </Tag>
        );
      })}
    </div>
  );
}

function renderInline(x: Inline, citations: Map<string, Citation>) {
  switch (x.type) {
    case "text": return x.text;
    case "bold": return <strong>{x.text}</strong>;
    case "code": return <code className="bg-slate-100 px-1 font-mono">{x.text}</code>;
    case "link": return <a href={x.href} target="_blank" rel="noopener noreferrer" className="underline">{x.text}</a>;
    case "rule": {
      const c = citations.get(x.id);
      const href = c ? safeHref(c.source_url) : null;
      const title = c ? `${c.source_note}${c.synthetic ? " (synthetic rule)" : ""}` : undefined;
      return href
        ? <a href={href} target="_blank" rel="noopener noreferrer" title={title} className="font-mono underline">{x.id}</a>
        : <span title={title} className="font-mono">{x.id}</span>;
    }
  }
}
