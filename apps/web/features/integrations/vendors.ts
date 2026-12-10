/**
 * Setup guides per CMMS (brief 146). Live, read-only connections: MaintainX and Fiix. Everything else is a
 * file export the migration center recognises. Steps come from each vendor's own docs (checked 2026-12-10,
 * URL on each guide); `confirmed: false` means we could not read the vendor's page and the steps are the
 * typical path, to verify on the plant's version. Source of truth for the list: docs/integrations/cmms.md.
 */
import type { IntegrationKind } from "./types";

export type FileVendor = "maximo" | "sap_pm" | "upkeep" | "limble" | "emaint";
export type Vendor = IntegrationKind | FileVendor;

export interface LiveGuide {
  vendor: IntegrationKind;
  label: string;
  mode: "live";
  /** What to click in the vendor's admin to create a read-only key. */
  steps: string[];
  keyLabel: string;
  keyFormat: string;
  readOnlyNote: string;
  docs: { label: string; url: string }[];
  checked: string;
}

export interface FileGuide {
  vendor: FileVendor;
  label: string;
  mode: "file";
  exports: { what: string; steps: string; columns: string; confirmed: boolean }[];
  docs: { label: string; url: string }[];
  checked: string;
}

export type Guide = LiveGuide | FileGuide;

const CHECKED = "2026-12-10";

export const LIVE_GUIDES: Record<IntegrationKind, LiveGuide> = {
  maintainx: {
    vendor: "maintainx", label: "MaintainX", mode: "live", checked: CHECKED,
    steps: [
      "Sign in to MaintainX as an Administrator.",
      "In the sidebar select Settings, then under Organization Settings select Integrations.",
      "Select API Keys, then + New Key.",
      "Enter a label such as \"Racklore read-only\". If a Key usage field appears, choose REST API.",
      "Leave \"Allow this token to be used on all my organizations\" off, so the key covers this organization only.",
      "Select Generate Key, then Copy Key. MaintainX shows the key once: paste it below straight away.",
    ],
    keyLabel: "MaintainX API key",
    keyFormat: "The whole key as copied (a long token).",
    readOnlyNote: "MaintainX keys act as the user who made them and are not read-only by themselves. Racklore only ever sends GET requests (a test proves it), so nothing in MaintainX can change. API access needs a Premium or Enterprise plan.",
    docs: [
      { label: "MaintainX: generate an API key", url: "https://help.getmaintainx.com/build/getting-started" },
      { label: "MaintainX: authentication", url: "https://help.getmaintainx.com/build/authentication" },
      { label: "MaintainX REST API reference", url: "https://api.getmaintainx.com/v1/docs" },
    ],
  },
  fiix: {
    vendor: "fiix", label: "Fiix", mode: "live", checked: CHECKED,
    steps: [
      "Sign in to Fiix as an administrator.",
      "Go to Settings > Connect Management > MA Connect API Application Settings.",
      "Select New Api Application, enter a description such as \"Racklore read-only\" and leave the other fields empty.",
      "Select OK. Fiix shows the Application Key, Access Key and Secret Key; the secret is shown once.",
      "Optional, recommended: move the API application's user into a group that can only view assets and work orders (for example Technicians, not Administrators).",
      "Paste the three keys below as appKey:accessKey:secretKey, and the address you sign in at.",
    ],
    keyLabel: "Fiix keys",
    keyFormat: "appKey:accessKey:secretKey (three values joined by colons).",
    readOnlyNote: "Fiix keys act as their user. Racklore only ever sends FindRequest reads; any other request is refused before it leaves the server (a test proves it).",
    docs: [
      { label: "Fiix API developer's guide: getting API keys", url: "https://fiixlabs.github.io/api-documentation/guide.html" },
      { label: "Fiix API reference", url: "https://fiixlabs.github.io/api-documentation/" },
    ],
  },
};

const TYPICAL = "Typical path; menus vary by version and site setup.";

export const FILE_GUIDES: Record<FileVendor, FileGuide> = {
  maximo: {
    vendor: "maximo", label: "IBM Maximo", mode: "file", checked: CHECKED,
    exports: [
      { what: "Assets", steps: "Assets application > list view > filter to the line > Download.", columns: "ASSETNUM, DESCRIPTION, MANUFACTURER, MODELNUM, SERIALNUM, LOCATION", confirmed: false },
      { what: "Work orders", steps: "Work Order Tracking > list view > filter the last 12 months > Download.", columns: "WONUM, DESCRIPTION, ASSETNUM, WORKTYPE, REPORTDATE, ACTFINISH", confirmed: false },
    ],
    docs: [{ label: "IBM Maximo Manage documentation", url: "https://www.ibm.com/docs/en/maximo-manage" }],
  },
  sap_pm: {
    vendor: "sap_pm", label: "SAP PM", mode: "file", checked: CHECKED,
    exports: [
      { what: "Equipment", steps: "IE05 or IH08 equipment list > List > Export > Spreadsheet.", columns: "Equipment, Description, Manufacturer, Model number, ManufSerialNo., Functional Loc.", confirmed: false },
      { what: "Orders", steps: "IW39 (or IW49N) order list > List > Export > Spreadsheet.", columns: "Order, Order Type, Description, Equipment, Created on, Actual finish", confirmed: false },
    ],
    docs: [{ label: "SAP Help Portal", url: "https://help.sap.com/" }],
  },
  upkeep: {
    vendor: "upkeep", label: "UpKeep", mode: "file", checked: CHECKED,
    exports: [
      { what: "Assets", steps: "Assets > Export (the existing asset export flow).", columns: "ID, Asset Name, Make, Model, Serial Number, Location, Category", confirmed: false },
      { what: "Work orders", steps: "Work Orders > Import & Export > Export Current Work Orders > Standard Export, as CSV. Each export holds up to 500 work orders: export by date range.", columns: "Work Order ID, Title, Asset, Created Date, Completed Date", confirmed: true },
    ],
    docs: [{ label: "UpKeep: how to export work orders", url: "https://help.onupkeep.com/en/articles/9736598-how-to-export-work-orders" }],
  },
  limble: {
    vendor: "limble", label: "Limble CMMS", mode: "file", checked: CHECKED,
    exports: [
      { what: "Assets", steps: "Assets > Export.", columns: "Asset ID, Asset Name, Location", confirmed: false },
      { what: "Completed tasks", steps: "Dashboard > a completed-tasks widget > cloud icon > Export All Data (.xlsx, desktop app).", columns: "Task ID, Task Name, Asset Name, Created Date, Completed Date", confirmed: true },
    ],
    docs: [{ label: "Limble: export dashboard data", url: "https://help.limblecmms.com/en/articles/6836752-how-to-externally-share-export-dashboard-data" }],
  },
  emaint: {
    vendor: "emaint", label: "eMaint", mode: "file", checked: CHECKED,
    exports: [
      { what: "Assets", steps: "Asset list > Export.", columns: "Asset ID, Description, Location", confirmed: false },
      { what: "Work orders", steps: "Work Order list > filter closed work orders > Export.", columns: "WO Number, Request Date, Complete Date, Asset ID, Work Type", confirmed: false },
    ],
    docs: [{ label: "eMaint customer support center", url: "https://www.emaint.com/customer-support-center" }],
  },
};

export const TYPICAL_NOTE = TYPICAL;
export const LIVE_VENDORS = Object.keys(LIVE_GUIDES) as IntegrationKind[];
export const FILE_VENDORS = Object.keys(FILE_GUIDES) as FileVendor[];

export function guideFor(vendor: string | null | undefined): Guide | null {
  if (!vendor) return null;
  if (vendor in LIVE_GUIDES) return LIVE_GUIDES[vendor as IntegrationKind];
  if (vendor in FILE_GUIDES) return FILE_GUIDES[vendor as FileVendor];
  return null;
}
