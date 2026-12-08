/** Line hub tabs (brief 90): Machines, KPIs, Live, Improvements, Ask. Pure: unit-tested. */
export type LineTabKey = "machines" | "kpis" | "live" | "shift" | "meeting" | "improvements" | "simulate" | "maintenance" | "sops" | "skills" | "roadmap" | "sourcing" | "safety" | "oem" | "ask";

export interface LineTab { key: LineTabKey; label: string; href: string }

const enc = encodeURIComponent;

export function lineTabs(lineId: string): LineTab[] {
  const l = `/lines/${enc(lineId)}`;
  return [
    { key: "machines", label: "Machines", href: l },
    { key: "kpis", label: "KPIs", href: `${l}/kpis` },
    { key: "live", label: "Live", href: `${l}/live` },
    { key: "shift", label: "Shift", href: `${l}/shift` },
    { key: "meeting", label: "Meeting", href: `${l}/meeting` },
    { key: "improvements", label: "Improvements", href: `${l}/proposals` },
    { key: "simulate", label: "Simulate", href: `${l}/simulate` },
    { key: "maintenance", label: "Maintenance", href: `${l}/pm` },
    { key: "sops", label: "SOPs", href: `${l}/sops` },
    { key: "skills", label: "Skills", href: `${l}/skills` },
    { key: "roadmap", label: "Roadmap", href: `${l}/roadmap` },
    { key: "sourcing", label: "Sourcing", href: `${l}/sourcing` },
    { key: "safety", label: "Safety & quality", href: `${l}/loto` },
    { key: "oem", label: "From the OEM", href: `${l}/oem` },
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
      if (seg === "pm") return "maintenance";
      if (seg === "loto") return "safety";
      if (seg === "kpis" || seg === "live" || seg === "ask" || seg === "shift" || seg === "meeting" || seg === "simulate"
        || seg === "sops" || seg === "skills" || seg === "roadmap" || seg === "sourcing" || seg === "oem") return seg;
    }
  }
  return null;
}
