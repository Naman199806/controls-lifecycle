/** Pure helpers for the embed panels, the CMMS-tablet label scan and "Copy Racklore link" (brief 117). */

export const EMBED_TOKEN_RE = /^emb_[A-Za-z0-9_-]{8,64}$/;
export const TABLET_KEY = "racklore.embed.tablet";
export const REFRESH_MS = 30_000;

/** The embed token from a page's query string (`?t=emb_...`), or null. */
export function tokenFrom(search: string | null | undefined): string | null {
  const t = new URLSearchParams(search ?? "").get("t");
  return t && EMBED_TOKEN_RE.test(t) ? t : null;
}

/** `https://host[:port]` of a URL, or null. */
export function originOf(url: string | null | undefined): string | null {
  if (!url) return null;
  try {
    const u = new URL(url);
    return u.protocol === "https:" || u.protocol === "http:" ? u.origin : null;
  } catch {
    return null;
  }
}

/** The origin of the page that frames this one, or null when opened on its own (QR scan, new tab).
 *  The API checks it against the token's allowed origins; the web proxy's frame-ancestors header is the real fence. */
export function parentOrigin(w: { self: unknown; top: unknown; location?: { ancestorOrigins?: ArrayLike<string> }; document?: { referrer?: string } }): string | null {
  let framed = true;
  try { framed = w.self !== w.top; } catch { framed = true; }
  if (!framed) return null;
  const anc = w.location?.ancestorOrigins;
  if (anc && anc.length > 0) return originOf(anc[0]) ?? anc[0];
  return originOf(w.document?.referrer) ?? "unknown";
}

/** The link a tech pastes into a work order: the machine (and fault) in the full app. Needs a Racklore login. */
export function rackloreLink(origin: string, machineId: string, faultCode?: string | null): string {
  const base = `${origin.replace(/\/+$/, "")}/machines/${encodeURIComponent(machineId)}`;
  return faultCode ? `${base}?fault=${encodeURIComponent(faultCode)}` : base;
}

/** Path of an embed panel with its token. */
export function embedPath(scope: "machine" | "line", id: string, token: string): string {
  return `/embed/${scope}/${encodeURIComponent(id)}?t=${encodeURIComponent(token)}`;
}

/** Where a scanned floor label (brief 110, `/floor/t/<tag>`) goes: the floor card on a phone; on a CMMS tablet set
 *  up with a line embed token, the embed panel (resolved via `/embed/scan/<tag>`). One label, both. */
export function labelTarget(floorTag: string, tabletToken: string | null): string {
  const tag = encodeURIComponent(floorTag);
  if (tabletToken && EMBED_TOKEN_RE.test(tabletToken)) return `/embed/scan/${tag}`;
  return `/floor?t=${tag}`;
}

export function shelfText(onShelf: number, locations: string[]): string {
  if (onShelf <= 0) return "None on the shelf";
  return `${onShelf} on the shelf${locations[0] ? ` · ${locations[0]}` : ""}`;
}

const SEVERITY = ["", "Critical", "High", "Medium", "Low"];
export function severityLabel(n: number | null | undefined): string {
  return (n && SEVERITY[n]) || "Fault";
}

/** "since 06:10" today, "since 3 Dec" before that. */
export function sinceLabel(iso: string, now: Date = new Date()): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const sameDay = d.toDateString() === now.toDateString();
  return sameDay
    ? `since ${d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}`
    : `since ${d.toLocaleDateString("en-GB", { day: "numeric", month: "short" })}`;
}

/** Clean an allowed-origins textarea: one origin per line, https only (http only for localhost), no paths or *. */
export function parseOrigins(text: string): { origins: string[]; bad: string[] } {
  const origins: string[] = [];
  const bad: string[] = [];
  for (const raw of text.split(/[\s,]+/).map((s) => s.trim()).filter(Boolean)) {
    let ok = false;
    try {
      const u = new URL(raw);
      const local = u.hostname === "localhost" || u.hostname === "127.0.0.1";
      ok = (u.protocol === "https:" || (u.protocol === "http:" && local)) && (u.pathname === "/" || u.pathname === "")
        && !u.search && !u.hash && !raw.includes("*") && !u.username;
      if (ok && !origins.includes(u.origin)) origins.push(u.origin);
    } catch { ok = false; }
    if (!ok) bad.push(raw);
  }
  return { origins, bad };
}

/** Which CMMS / chat tools a setup guide exists for (docs/where-techs-work/). */
export const GUIDES = [
  { key: "maintainx", name: "MaintainX", how: "Link in an asset field or description" },
  { key: "fiix", name: "Fiix", how: "Custom field or the asset's Files tab" },
  { key: "upkeep", name: "UpKeep", how: "Link in the asset description or a custom field" },
  { key: "limble", name: "Limble", how: "Asset field holding the link" },
  { key: "maximo", name: "IBM Maximo", how: "Web page attachment or Launch in Context" },
  { key: "sap-pm", name: "SAP PM", how: "External document (URL) via Services for Object" },
  { key: "teams", name: "Microsoft Teams", how: "Website tab and the Racklore bot" },
  { key: "slack", name: "Slack", how: "The Racklore bot in the line channel" },
] as const;
