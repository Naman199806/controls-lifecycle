/** Cross-links from the machine and line hubs (briefs 107, 110): onboard the line, open the floor app, print QR labels.
 *  Pure: unit-tested in hub-links.test.ts. */
export interface HubLink { key: "onboard" | "floor" | "labels"; label: string; href: string }

const enc = encodeURIComponent;

export function lineHubLinks(lineId: string): HubLink[] {
  return [
    { key: "onboard", label: "Onboard this line", href: `/onboard?line=${enc(lineId)}` },
    { key: "floor", label: "Open on the floor", href: "/floor" },   // the floor app has no line view: its home scans a machine label
    { key: "labels", label: "Labels", href: `/floor/labels?line=${enc(lineId)}` },
  ];
}

export function machineHubLinks(machineId: string, lineId: string | null | undefined): HubLink[] {
  const floor: HubLink = { key: "floor", label: "Open on the floor", href: `/floor?m=${enc(machineId)}` };
  if (!lineId) return [floor, { key: "labels", label: "Labels", href: "/floor/labels" }];
  return lineHubLinks(lineId).map((l) => (l.key === "floor" ? floor : l));
}
