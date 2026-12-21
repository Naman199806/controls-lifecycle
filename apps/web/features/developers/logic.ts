/** Pure helpers for the Developers page: validation, labels, and the copy-paste examples. */
import type { Delivery, EventInfo } from "./types";

/** The events a subscription may ask for, with what each one means (mirrors GET /v1/webhooks/events). */
export const EVENTS: EventInfo[] = [
  { type: "stop.started", description: "A stop began (sent when the stop is recorded, with its real start time)." },
  { type: "stop.ended", description: "A stop ended, with its duration and reason." },
  { type: "oee.shift_closed", description: "A shift report was built: OEE, availability, performance, quality." },
  { type: "alert.raised", description: "An alert fired on a line (line down, OEE below target, ...)." },
  { type: "work_order.changed", description: "A work order was opened or closed." },
  { type: "handover.signed", description: "A shift handover was signed by the outgoing lead." },
];

export const KEY_SCOPES = { read: "plant:read", write: "plant:write" } as const;

export function validateWebhook(url: string, events: string[], description: string, allowInsecure = false): string | null {
  const u = url.trim();
  if (!/^https?:\/\//i.test(u)) return "The address must start with https://";
  if (!allowInsecure && !/^https:\/\//i.test(u)) return "Use an https:// address. Plain http is only accepted for local testing.";
  let host = "";
  try { host = new URL(u).hostname; } catch { return "That is not a valid web address."; }
  if (!host) return "That is not a valid web address.";
  if (u.length > 2000) return "The address is too long.";
  if (!events.length) return "Pick at least one event.";
  if (description.length > 300) return "The note is too long (300 characters max).";
  return null;
}

export function statusTone(d: Pick<Delivery, "status">): "success" | "info" | "danger" {
  return d.status === "delivered" ? "success" : d.status === "pending" ? "info" : "danger";
}

export function statusLabel(d: Delivery): string {
  if (d.status === "delivered") return d.attempts > 1 ? `Delivered (attempt ${d.attempts})` : "Delivered";
  if (d.status === "pending") return d.attempts ? `Retrying (attempt ${d.attempts} failed)` : "Waiting to send";
  return `Failed after ${d.attempts} tries`;
}

/** Newest first; failed ones before the rest so a person sees what needs a replay. */
export function sortDeliveries(ds: Delivery[]): Delivery[] {
  const rank = (d: Delivery) => (d.status === "failed" ? 0 : 1);
  return [...ds].sort((a, b) => rank(a) - rank(b) || b.created_at.localeCompare(a.created_at));
}

export const BASE_PLACEHOLDER = "https://YOUR-API-HOST";

export function examples(base = BASE_PLACEHOLDER): { id: string; title: string; language: string; code: string }[] {
  return [
    { id: "curl", title: "Pull yesterday's stops (curl)", language: "bash",
      code: `curl -s "${base}/v1/stops?from=2026-01-31T00:00:00Z&to=2026-02-01T00:00:00Z&limit=100" \\\n  -H "X-API-Key: $RACKLORE_KEY"` },
    { id: "python", title: "Yesterday's OEE to CSV (Python client)", language: "python",
      code: `from racklore_client import Racklore\nimport csv, sys\n\napi = Racklore("${base}", "rk_live_...")\nout = csv.writer(sys.stdout)\nfor r in api.iter_oee(grain="day", from_="2026-01-31T00:00:00Z", to="2026-02-01T00:00:00Z"):\n    out.writerow([r["line_id"], r["period_start"], r["oee"]])` },
    { id: "assets", title: "Map your ERP ids to machines (bulk, safe to repeat)", language: "bash",
      code: `curl -s -X POST ${base}/v1/assets/bulk -H "X-API-Key: $RACKLORE_KEY" -H "Content-Type: application/json" \\\n  -d '{"items":[{"external_id":"ERP-1001","external_system":"sap_pm","line_id":"<line id>","name":"Filler 3"}]}'` },
    { id: "verify-py", title: "Check a webhook's signature (Python)", language: "python",
      code: `import hashlib, hmac, time\n\ndef verify(secret, headers, body: bytes) -> bool:\n    ts = headers["X-Racklore-Timestamp"]\n    if abs(time.time() - int(ts)) > 300:      # reject old requests (replays)\n        return False\n    want = "v1=" + hmac.new(secret.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()\n    return hmac.compare_digest(want, headers["X-Racklore-Signature"])` },
    { id: "verify-js", title: "Check a webhook's signature (Node)", language: "javascript",
      code: `import { createHmac, timingSafeEqual } from "node:crypto";\n\nexport function verify(secret, headers, body /* Buffer, the raw bytes */) {\n  const ts = headers["x-racklore-timestamp"];\n  if (Math.abs(Date.now() / 1000 - Number(ts)) > 300) return false;\n  const want = "v1=" + createHmac("sha256", secret).update(ts + ".").update(body).digest("hex");\n  const got = headers["x-racklore-signature"] ?? "";\n  return want.length === got.length && timingSafeEqual(Buffer.from(want), Buffer.from(got));\n}` },
  ];
}
