/**
 * Where am I (brief 103): which plant, line or machine a URL is about, read from the path (and `?machine=`
 * on pages like /cad). The context bar loads names for these ids. Plus the remembered last line, per user,
 * in localStorage (every access guarded: private mode and full storage must not break navigation).
 */
export type ContextRef = { kind: "plant" | "department" | "line" | "machine"; id: string } | null;

const dec = (s: string) => { try { return decodeURIComponent(s); } catch { return s; } };

export function routeContext(pathname: string | null | undefined, search = ""): ContextRef {
  const path = (pathname ?? "").split(/[?#]/)[0];
  const seg = path.split("/").filter(Boolean);
  const q = new URLSearchParams(search.startsWith("?") ? search.slice(1) : search);
  const [a, b, c] = seg;
  if ((a === "plants" || a === "plant") && b) return { kind: "plant", id: dec(b) };
  // /departments/{id} takes the id; its queue (/departments/{key}/work) takes the key.
  if (a === "departments" && b) return { kind: "department", id: dec(b) };
  if ((a === "lines" || a === "voice") && b) return { kind: "line", id: dec(b) };
  if (a === "machines" && b) return { kind: "machine", id: dec(b) };
  if (a === "hmi" && b === "setup" && c) return { kind: "machine", id: dec(c) };
  if (a === "hmi" && b && b !== "setup") return { kind: "machine", id: dec(b) };
  if (a === "reports" && (b === "plant" || b === "machine") && c) return { kind: b, id: dec(c) };
  if ((a === "cad" || a === "walkdown") && q.get("machine")) return { kind: "machine", id: q.get("machine")! };
  return null;
}

/** Pages where a sibling switch keeps you on the same kind of page (Line › Run › Live on the other line). */
export function siblingHref(pathname: string, kind: "line" | "machine" | "plant" | "department", fromId: string, toId: string): string {
  const root = `${kind}s`;
  const path = pathname.split(/[?#]/)[0];
  const base = `/${root}/${encodeURIComponent(fromId)}`;
  const target = `/${root}/${encodeURIComponent(toId)}`;
  if (path === base || path === `/${root}/${fromId}`) return target;
  for (const b of [base, `/${root}/${fromId}`]) {
    if (path.startsWith(b + "/")) {
      // Keep the section (first segment) but drop record ids below it: /lines/a/sops/sop-1 -> /lines/b/sops.
      return `${target}/${path.slice(b.length + 1).split("/")[0]}`;
    }
  }
  return target;
}

const KEY = "cl.last-line.v1";
const keyFor = (userId?: string | null) => (userId ? `${KEY}.${userId}` : KEY);

export interface StorageLike { getItem(k: string): string | null; setItem(k: string, v: string): void }

function store(): StorageLike | null {
  try { return typeof window !== "undefined" ? window.localStorage : null; } catch { return null; }
}

export function readLastLine(userId?: string | null, s: StorageLike | null = store()): string | null {
  try {
    const v = s?.getItem(keyFor(userId));
    return v && v.length <= 200 ? v : null;
  } catch { return null; }
}

export function writeLastLine(lineId: string, userId?: string | null, s: StorageLike | null = store()): void {
  try { s?.setItem(keyFor(userId), lineId); } catch { /* storage full or blocked: forget silently */ }
}
