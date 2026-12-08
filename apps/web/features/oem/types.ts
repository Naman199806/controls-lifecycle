/** OEM portal shapes (brief 100). They mirror services/api routes/oem.py; replace with the generated
 *  `paths` types once contracts/openapi.json includes the router (regenerated at merge). */
export type PublicationKind = "manual" | "fault_code_set" | "service_bulletin";
export type PublicationStatus = "draft" | "published" | "withdrawn";
export type Severity = "info" | "advisory" | "urgent";
export type OemRole = "owner" | "publisher" | "viewer";
export type StatKind = "fault_code" | "part_interval" | "mtbf" | "common_fix";

export interface OemOrg { id: string; name: string; status: string; created_at: string; activated_at?: string | null }
export interface Membership { org: OemOrg; role: OemRole }
export interface OemMe { user_id: string; can_write: boolean; orgs: Membership[] }

export interface Product { id: string; model: string; family?: string | null; category?: string | null; created_at: string }

export interface FaultCodeEntry { code: string; meaning?: string | null; causes?: string[]; remedy?: string | null }
export interface ManualBody { url: string; revision?: string; language?: string; pages?: number }
export interface FaultCodeSetBody { codes: FaultCodeEntry[] }
export interface BulletinBody { summary: string; action?: string; url?: string }
export type PublicationBody = ManualBody | FaultCodeSetBody | BulletinBody | Record<string, unknown>;

export interface PublicationVersion { version: number; body: PublicationBody; notes?: string | null; created_at: string }
export interface Publication {
  id: string; oem_org_id: string; oem_name: string; product_id: string; model: string; kind: PublicationKind;
  title: string; status: PublicationStatus; severity?: Severity | null; current_version: number;
  published_at?: string | null; created_at: string; updated_at: string; source_label: string;
  body?: PublicationBody | null; versions: PublicationVersion[];
}
export interface PublicationPage { items: Publication[]; next_cursor?: string | null }
export interface Reach { k: number; plants?: number | null; fewer_than_k: boolean }
export interface PublishResult { publication: Publication; reach?: Reach | null }

export interface FieldStat {
  product_id: string; model: string; kind: StatKind; key: string; category?: string | null; plant_count: number;
  event_count: number; value?: number | null; window_days: number; computed_at: string;
}
export interface FieldStats { k: number; source: string; computed_at?: string | null; items: FieldStat[] }
export interface RefreshResult { k: number; written: number; suppressed: number; enough_plants: boolean; window_days: number }

export interface Invite { id: string; role: OemRole; label?: string | null; expires_at: string; created_at: string; used: boolean }
export interface InviteCreated { invite: Invite; code: string; signup_path: string }

export interface ShareChoice { fault_counts: boolean; part_failures: boolean; mtbf: boolean; fixes: boolean }
export interface Share extends ShareChoice {
  oem_org_id: string; oem_name: string; opted_in: boolean; opted_in_at?: string | null; revoked_at?: string | null;
  updated_at?: string | null; never_shared: string[];
}

export interface LinePublication { publication: Publication; machines: { id: string; name: string }[] }
export interface LinePublications { line_id: string; items: LinePublication[] }
