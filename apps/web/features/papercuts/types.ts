/** Shapes of the papercuts API (brief 264). Kept next to the client until contracts/openapi.json is regenerated with the routes. */
export type Status = "new" | "seen" | "planned" | "fixed" | "wont_fix";

export interface Papercut {
  id: string;
  text: string;
  page: string;
  role: string;
  has_screenshot: boolean;
  status: Status;
  reply: string | null;
  replied_at: string | null;
  reply_seen: boolean;
  created_at: string;
  mine: boolean;
}

export interface PapercutList { items: Papercut[]; next_cursor?: string | null; unread_replies?: number }
export interface PapercutIn { text: string; page: string; role: string; screenshot?: string | null }
export interface PapercutPatch { status?: Status; reply?: string }
