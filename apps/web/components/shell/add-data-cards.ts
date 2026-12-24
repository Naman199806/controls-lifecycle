/**
 * The Add data hub (brief 103): one card per way data gets in. Existing pages stay where they are; the hub
 * links to them. Line- and machine-scoped imports open on the last line the user visited (or the line
 * picker), since they need to know which line or machine the data is for.
 */
import type { NavIcon } from "./nav-items";

export interface AddDataCard {
  key: string;
  title: string;
  body: string;
  icon: NavIcon;
  /** Static page, or a function of the remembered line id (null when none is remembered). */
  href: string | ((lineId: string | null) => string);
  /** Words people type when looking for it (search). */
  keywords: string[];
  /** Shown under the link for cards that need a line or machine first. */
  hint?: string;
}

const enc = encodeURIComponent;
const onLine = (seg: string) => (lineId: string | null) => (lineId ? `/lines/${enc(lineId)}${seg}` : "/lines");
const pickMachine = (next: string) => (lineId: string | null) => (lineId ? `/add-data/machine?line=${enc(lineId)}&next=${next}` : "/lines");

export const ADD_DATA_CARDS: AddDataCard[] = [
  { key: "files", title: "Add your files", icon: "upload", href: "/add-data/files",
    body: "Drop any export. It says what the file is and takes it to the screen that reads it.",
    keywords: ["drop a file", "any file", "which screen", "import", "upload"] },
  { key: "upload", title: "Upload files", icon: "upload", href: "/upload",
    body: "PLC and project exports: Rockwell L5X, Siemens AML, Mitsubishi GX, robot backups and manuals.",
    keywords: ["l5x", "aml", "gx works", "robot", "manual", "pdf", "plc project", "import"] },
  { key: "assets", title: "Import assets", icon: "devices", href: "/import/assets",
    body: "A spreadsheet of machines and equipment from your CMMS or asset register.",
    keywords: ["asset register", "spreadsheet", "csv", "excel", "cmms"] },
  { key: "work-orders", title: "Import work orders", icon: "workorders", href: "/work-orders/import",
    body: "Work order history, so troubleshooting can show what fixed it last time.",
    keywords: ["work orders", "maintenance history", "cmms"] },
  { key: "any-table", title: "Bring any table", icon: "upload", href: (lineId: string | null) => (lineId ? `/add-data/table?line=${enc(lineId)}` : "/lines"),
    body: "A stop log, downtime sheet or production report from Excel, a SQL export or your own dashboard.",
    keywords: ["excel", "sql", "csv", "downtime log", "stop log", "dashboard", "spreadsheet"], hint: "Opens on your line." },
  { key: "mes", title: "MES and downtime", icon: "lines", href: onLine("/kpis"),
    body: "Production counts and downtime events. They feed OEE, losses and the shift report.",
    keywords: ["mes", "downtime", "oee", "production"], hint: "Opens KPIs & losses on your line." },
  { key: "process", title: "Process data", icon: "plants", href: pickMachine("process"),
    body: "Parameter readings such as torque and temperature, checked for drift against their limits.",
    keywords: ["process", "historian", "parameters", "drift", "spc"], hint: "Pick the machine on your line." },
  { key: "hmi", title: "HMI alarms", icon: "alerts", href: pickMachine("hmi"),
    body: "Alarm lists and screens from the HMI, so fault codes link to the right machine.",
    keywords: ["hmi", "alarms", "fault codes", "screens"], hint: "Pick the machine on your line." },
  { key: "checks", title: "Check your data", icon: "data", href: (lineId: string | null) => (lineId ? `/add-data/checks?line=${enc(lineId)}` : "/lines"),
    body: "Rows that look wrong (a 900-minute stop typed for 90, a reading in the wrong unit), flagged by fixed rules. You keep, fix or exclude each one.",
    keywords: ["input checks", "data quality", "outliers", "wrong unit", "bad rows", "review import"], hint: "Opens on your line." },
  { key: "capture", title: "Capture nameplate", icon: "capture", href: "/capture",
    body: "Take a photo of a nameplate and confirm the catalog number it reads.",
    keywords: ["photo", "nameplate", "camera", "label"] },
  { key: "walkdown", title: "Walkdown", icon: "walkdown", href: "/walkdown",
    body: "Walk a line with a phone and record what is installed, machine by machine.",
    keywords: ["walkdown", "audit", "phone", "survey"] },
  { key: "integrations", title: "Integrations", icon: "settings", href: "/settings/integrations",
    body: "Connect a CMMS, MES or historian so data arrives without uploads. Read only toward plant systems.",
    keywords: ["integrations", "connect", "api", "opc ua", "mqtt"] },
];

export function cardHref(card: AddDataCard, lineId: string | null): string {
  return typeof card.href === "function" ? card.href(lineId) : card.href;
}
