/** Line hub tabs (brief 90): Machines, KPIs, Live, Improvements, Ask. Pure: unit-tested. */
export type LineTabKey = "machines" | "kpis" | "live" | "improvements" | "ask";

export interface LineTab { key: LineTabKey; label: string; href: string }

const enc = encodeURIComponent;

export function lineTabs(lineId: string): LineTab[] {
  const l = `/lines/${enc(lineId)}`;
  return [
    { key: "machines", label: "Machines", href: l },
    { key: "kpis", label: "KPIs", href: `${l}/kpis` },
    { key: "live", label: "Live", href: `${l}/live` },
    { key: "improvements", label: "Improvements", href: `${l}/proposals` },
    { key: "ask", label: "Ask", href: `${l}/ask` },
  ];
}

export function activeLineTab(pathname: string, lineId: string): LineTabKey | null {
  const p = pathname.replace(/\/+$/, "");
  for (const base of [`/lines/${enc(lineId)}`, `/lines/${lineId}`]) {
    if (p === base) return "machines";
    if (p.startsWith(base + "/")) {
      const seg = p.slice(base.length + 1).split("/")[0];
      if (seg === "proposals") return "improvements";
      if (seg === "kpis" || seg === "live" || seg === "ask") return seg;
    }
  }
  return null;
}
