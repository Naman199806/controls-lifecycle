/**
 * Tiny, sanitized markdown subset for AI-written text. Output is a token tree that the
 * UI renders as React elements, so raw HTML in the input is only ever shown as text.
 * Supported: #-headings, paragraphs, -/1. lists, **bold**, `code`, [text](http(s) url),
 * and known rule ids (turned into citation refs).
 */
export type Inline =
  | { type: "text"; text: string }
  | { type: "bold"; text: string }
  | { type: "code"; text: string }
  | { type: "link"; text: string; href: string }
  | { type: "rule"; id: string };

export type Block =
  | { type: "heading"; level: number; inline: Inline[] }
  | { type: "para"; inline: Inline[] }
  | { type: "list"; ordered: boolean; items: Inline[][] };

export function safeHref(url: string): string | null {
  try {
    const u = new URL(url);
    return u.protocol === "https:" || u.protocol === "http:" ? u.toString() : null;
  } catch {
    return null;
  }
}

const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

export function parseInline(src: string, ruleIds: ReadonlySet<string>): Inline[] {
  const ids = [...ruleIds].filter(Boolean).sort((a, b) => b.length - a.length).map(esc);
  const rule = ids.length ? `|\\b(${ids.join("|")})\\b` : "";
  const re = new RegExp(`\\*\\*([^*]+)\\*\\*|\`([^\`]+)\`|\\[([^\\]]+)\\]\\(([^)\\s]+)\\)${rule}`, "g");
  const out: Inline[] = [];
  let last = 0;
  for (let m = re.exec(src); m; m = re.exec(src)) {
    if (m.index > last) out.push({ type: "text", text: src.slice(last, m.index) });
    if (m[1] != null) out.push({ type: "bold", text: m[1] });
    else if (m[2] != null) out.push({ type: "code", text: m[2] });
    else if (m[3] != null) {
      const href = safeHref(m[4]);
      out.push(href ? { type: "link", text: m[3], href } : { type: "text", text: m[3] });
    } else if (m[5] != null) out.push({ type: "rule", id: m[5] });
    last = re.lastIndex;
  }
  if (last < src.length) out.push({ type: "text", text: src.slice(last) });
  return out;
}

export function parseMarkdown(src: string, ruleIds: ReadonlySet<string> = new Set()): Block[] {
  const blocks: Block[] = [];
  let para: string[] = [];
  let list: { ordered: boolean; items: Inline[][] } | null = null;
  const flush = () => {
    if (para.length) blocks.push({ type: "para", inline: parseInline(para.join(" "), ruleIds) });
    if (list) blocks.push({ type: "list", ...list });
    para = []; list = null;
  };
  for (const raw of src.replace(/\r\n?/g, "\n").split("\n")) {
    const line = raw.trim();
    const h = /^(#{1,6})\s+(.*)$/.exec(line);
    const li = /^(?:([-*])|(\d+)[.)])\s+(.*)$/.exec(line);
    if (!line) flush();
    else if (h) { flush(); blocks.push({ type: "heading", level: h[1].length, inline: parseInline(h[2], ruleIds) }); }
    else if (li) {
      const ordered = li[2] != null;
      if (para.length || (list && list.ordered !== ordered)) flush();
      list ??= { ordered, items: [] };
      list.items.push(parseInline(li[3], ruleIds));
    } else {
      if (list) flush();
      para.push(line);
    }
  }
  flush();
  return blocks;
}
