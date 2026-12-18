/** Pure rules of the papercut button (brief 264): the words, the shortcut, what a screenshot must hide. */
import type { Papercut, Status } from "./types";

export const MAX_TEXT = 500;
/** Where the papercuts page lives (nested under /me/scorecard so no sidebar item or tab map needs to change). */
export const PAPERCUTS_HREF = "/me/scorecard/papercuts";
export const WINS_HREF = "/me/scorecard/wins";
export const STATUSES: Status[] = ["new", "seen", "planned", "fixed", "wont_fix"];
export const STATUS_LABEL: Record<Status, string> = {
  new: "New", seen: "Seen", planned: "Planned", fixed: "Fixed", wont_fix: "Won't fix",
};

/** Everything a screenshot must hide before it is taken: what people type, and anything marked private. */
export const MASK_SELECTOR = "input, textarea, select, [contenteditable='true'], [contenteditable=''], [data-private]";
/** Pages whose content is a customer's own files: no screenshot is taken there, whatever the person asks. */
export const NO_SHOT_PATHS = ["/customer-data"];

export const oneLine = (s: string) => s.replace(/\s+/g, " ").trim();

export function validateText(raw: string): string | null {
  const t = oneLine(raw);
  if (!t) return "Say what got in your way, in one line.";
  if (t.length > MAX_TEXT) return `Keep it to one line, ${MAX_TEXT} characters at most.`;
  return null;
}

export const canScreenshot = (pathname: string) => !NO_SHOT_PATHS.some((p) => pathname === p || pathname.startsWith(`${p}/`));

/**
 * Alt+Shift+? (the ? key with Alt held) from anywhere that is not a text box or an open dialog. A bare ? (Shift+/) already
 * opens the help panel (brief 191) and both cannot own one key, so the papercut takes the Alt chord. Read by key code so
 * it works on every layout where ? sits on the slash key.
 */
export function isShortcut(e: { key: string; code?: string; shiftKey?: boolean; ctrlKey: boolean; metaKey: boolean; altKey: boolean; repeat?: boolean; defaultPrevented?: boolean },
  typing: boolean, dialogOpen: boolean): boolean {
  const isQuestion = e.code === "Slash" || e.key === "?" || e.key === "/";
  if (!isQuestion || !e.altKey || e.shiftKey === false || e.ctrlKey || e.metaKey || e.repeat || e.defaultPrevented) return false;
  return !typing && !dialogOpen;
}

export const unreadReplies = (items: Papercut[]) => items.filter((p) => p.reply && !p.reply_seen).length;

/** The line a reporter reads in their inbox when someone answers. */
export function replyLine(p: Papercut): string {
  const said = p.text.length > 60 ? `${p.text.slice(0, 57)}…` : p.text;
  return `Re: “${said}” — ${p.reply ?? STATUS_LABEL[p.status]}`;
}

export const statusTone = (s: Status): "neutral" | "accent" | "success" | "info" =>
  s === "fixed" ? "success" : s === "planned" ? "accent" : s === "wont_fix" ? "info" : "neutral";

/** Sentence for the screen reader and the toast after sending. */
export const SENT = "Thanks, we have it. You will see any reply in your inbox.";

/** What the reporter's inbox shows for each reply they have not read: id, words, time and where it opens. */
export interface ReplyEntry { id: string; text: string; at: string; href: string }
export function replyEntries(items: Papercut[]): ReplyEntry[] {
  return items.filter((p) => p.reply && !p.reply_seen)
    .map((p) => ({ id: `papercut:${p.id}`, text: replyLine(p), at: p.replied_at ?? p.created_at, href: PAPERCUTS_HREF }))
    .sort((a, b) => b.at.localeCompare(a.at));
}
