/** Mock OEM portal data for mock mode (no API configured). Synthetic: a filler builder and its models. */
import type {
  FieldStats, Invite, LinePublications, OemMe, Product, Publication, Share,
} from "./types";

export const MOCK_ORG_ID = "0190f3c2-0000-7000-8000-00000000a001";
const NAME = "Northwind Filling Systems";
const T = "2026-12-01T09:00:00Z";

export const MOCK_ME: OemMe = {
  user_id: "0190f3c2-0000-7000-8000-0000000000u1", can_write: true,
  orgs: [{ org: { id: MOCK_ORG_ID, name: NAME, status: "active", created_at: "2026-11-02T10:00:00Z", activated_at: "2026-11-02T10:20:00Z" }, role: "owner" }],
};

export const MOCK_PRODUCTS: Product[] = [
  { id: "0190f3c2-0000-7000-8000-0000000000p1", model: "FX-200", family: "Rotary fillers", category: "Filler", created_at: T },
  { id: "0190f3c2-0000-7000-8000-0000000000p2", model: "FX-300", family: "Rotary fillers", category: "Filler", created_at: T },
  { id: "0190f3c2-0000-7000-8000-0000000000p3", model: "CP-40", family: "Cappers", category: "Capper", created_at: T },
];

const pub = (id: string, product: Product, kind: Publication["kind"], title: string, status: Publication["status"],
  body: Publication["body"], extra: Partial<Publication> = {}): Publication => ({
  id, oem_org_id: MOCK_ORG_ID, oem_name: NAME, product_id: product.id, model: product.model, kind, title, status,
  severity: null, current_version: 1, published_at: status === "draft" ? null : "2026-12-03T08:00:00Z",
  created_at: T, updated_at: "2026-12-03T08:00:00Z", source_label: `Published by ${NAME}`, body,
  versions: body ? [{ version: 1, body, notes: null, created_at: T }] : [], ...extra,
});

const CODES = {
  codes: [
    { code: "E-101", meaning: "Bottle jammed in the infeed star wheel", causes: ["Fallen bottle at the star wheel", "Infeed sensor B12 dirty"], remedy: "Clear the infeed with the guard open and the machine locked out." },
    { code: "E-114", meaning: "Fill valve 12 did not close", causes: ["Worn valve seal"], remedy: "Replace the seal kit 42-SK-12." },
    { code: "E-201", meaning: "Capper torque out of range", causes: ["Clutch wear"], remedy: "Check the clutch setting." },
  ],
};

export const MOCK_PUBLICATIONS: Publication[] = [
  pub("0190f3c2-0000-7000-8000-0000000000b1", MOCK_PRODUCTS[0], "service_bulletin", "SB-12 Star wheel bearing lot 7", "published",
    { summary: "Bearings from lot 7 (shipped March to May 2026) wear early under washdown.", action: "Inspect at the next planned stop; replace if play exceeds 0.2 mm." },
    { severity: "urgent" }),
  pub("0190f3c2-0000-7000-8000-0000000000f1", MOCK_PRODUCTS[0], "fault_code_set", "FX-200 alarm list rev C", "published", CODES,
    { current_version: 3 }),
  pub("0190f3c2-0000-7000-8000-0000000000m1", MOCK_PRODUCTS[0], "manual", "FX-200 operating manual", "published",
    { url: "https://docs.northwind.example/fx200/manual-rev-c.pdf", revision: "C", language: "en", pages: 212 }),
  pub("0190f3c2-0000-7000-8000-0000000000m2", MOCK_PRODUCTS[1], "manual", "FX-300 maintenance manual", "draft",
    { url: "https://docs.northwind.example/fx300/maintenance.pdf", revision: "A" }),
];

export const MOCK_STATS: FieldStats = {
  k: 3,
  source: "k-anonymity with k = 3 plants per published row (Sweeney 2002; threshold rule for frequency tables, Hundepool et al., Statistical Disclosure Control, 2012, ch. 5). No plant names, people, free text or documents; typical values are medians of per-plant medians.",
  computed_at: "2026-12-08T05:00:00Z",
  items: [
    ...[["E101", 214, 9], ["E114", 88, 7], ["E7", 41, 5], ["E201", 12, 3]].map(([key, n, plants]) => ({
      product_id: MOCK_PRODUCTS[0].id, model: "FX-200", kind: "fault_code" as const, key: String(key), category: null,
      plant_count: Number(plants), event_count: Number(n), value: null, window_days: 365, computed_at: "2026-12-08T05:00:00Z",
    })),
    { product_id: MOCK_PRODUCTS[0].id, model: "FX-200", kind: "part_interval", key: "42-SK-12", category: null, plant_count: 6, event_count: 31, value: 142.5, window_days: 365, computed_at: "2026-12-08T05:00:00Z" },
    { product_id: MOCK_PRODUCTS[0].id, model: "FX-200", kind: "part_interval", key: "6205-2RS", category: null, plant_count: 4, event_count: 12, value: 233, window_days: 365, computed_at: "2026-12-08T05:00:00Z" },
    { product_id: MOCK_PRODUCTS[0].id, model: "FX-200", kind: "mtbf", key: "", category: null, plant_count: 9, event_count: 355, value: 16.4, window_days: 365, computed_at: "2026-12-08T05:00:00Z" },
    { product_id: MOCK_PRODUCTS[0].id, model: "FX-200", kind: "common_fix", key: "E101", category: "machine", plant_count: 5, event_count: 19, value: null, window_days: 365, computed_at: "2026-12-08T05:00:00Z" },
    { product_id: MOCK_PRODUCTS[0].id, model: "FX-200", kind: "common_fix", key: "E101", category: "method", plant_count: 3, event_count: 6, value: null, window_days: 365, computed_at: "2026-12-08T05:00:00Z" },
    { product_id: MOCK_PRODUCTS[1].id, model: "FX-300", kind: "fault_code", key: "E114", category: null, plant_count: 3, event_count: 17, value: null, window_days: 365, computed_at: "2026-12-08T05:00:00Z" },
  ],
};

export const MOCK_INVITES: Invite[] = [
  { id: "0190f3c2-0000-7000-8000-0000000000i1", role: "publisher", label: "Service engineering", expires_at: "2026-12-20T09:00:00Z", created_at: T, used: true },
  { id: "0190f3c2-0000-7000-8000-0000000000i2", role: "viewer", label: "Quality lead", expires_at: "2026-12-20T09:00:00Z", created_at: T, used: false },
];

const NEVER = ["plant, line and machine names", "people", "free text (notes, root-cause text, summaries)", "documents and files"];

export const MOCK_SHARES: Share[] = [
  { oem_org_id: MOCK_ORG_ID, oem_name: NAME, opted_in: true, fault_counts: true, part_failures: true, mtbf: true, fixes: false,
    opted_in_at: "2026-11-20T08:00:00Z", revoked_at: null, updated_at: "2026-11-20T08:00:00Z", never_shared: NEVER },
  { oem_org_id: "0190f3c2-0000-7000-8000-00000000a002", oem_name: "Contoso Palletizing", opted_in: false, fault_counts: false,
    part_failures: false, mtbf: false, fixes: false, opted_in_at: null, revoked_at: null, updated_at: null, never_shared: NEVER },
];

export function mockLinePublications(lineId: string): LinePublications {
  const machines = [{ id: "0190f3c2-0000-7000-8000-0000000000c1", name: "Filler 3" }];
  return { line_id: lineId, items: MOCK_PUBLICATIONS.filter((p) => p.status === "published").map((p) => ({ publication: p, machines })) };
}
