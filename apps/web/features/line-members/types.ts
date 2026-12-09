/** Line members (brief 128): types mirror services/api routes/line_members.py. */
export type LineMemberRole = "owner" | "engineer" | "maintenance" | "operator" | "viewer" | "contractor";

export interface LineMember {
  id: string;
  line_id: string;
  user_id: string;
  role: LineMemberRole;
  display_name: string;
  until: string | null;
  active: boolean;
  expired: boolean;
  created_at: string;
}

export interface LineMembers {
  line_id: string;
  members: LineMember[];
  expiring_soon: LineMember[];
  everyone_reads_every_line: boolean;
  can_manage: boolean;
  roles: LineMemberRole[];
}

export interface LineMemberIn {
  user_id: string;
  role: LineMemberRole;
  display_name: string;
  until: string | null;
}

export interface MyLineAccess {
  can_read: boolean;
  role: LineMemberRole | null;
  until: string | null;
  expired: boolean;
}

/** One thing the troubleshoot AI, the Teams/Slack bot and the floor card may read. Line main always comes first;
 *  a draft is the signed-in person's own and is never anyone else's. */
export interface LineMainSource {
  label: "line main" | "draft";
  title: string;
  text: string | null;
  kind: string;
  revision: string | null;
  library_item_id: string | null;
  workspace_item_id: string | null;
}

export interface Person { user_id: string; name: string; role: string }
