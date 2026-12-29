/** Offline API keys. The plaintext key exists only in the create response, as with the API. */
import { ApiError } from "../../lib/api/client";
import type { ApiKey, ApiKeyCreated, ApiKeyIn } from "../../lib/types";
import { GRANTABLE_SCOPES, isCollectorKey } from "./logic";

export type MockKeyDb = { keys: ApiKey[]; seq: number };

export function seedKeys(): MockKeyDb {
  return {
    seq: 3,
    keys: [
      { id: "0193c000-0000-7000-8000-000000000k01", name: "Collector – Akron line 3 PC", prefix: "clk_7f3a", scopes: ["ingest:write", "jobs:read"], created_at: "2026-10-02T13:00:00Z", created_by: null, last_used_at: "2026-12-06T22:14:00Z", revoked_at: null,
        collector: true, line_ids: null, opens_every_line: true, sent_line_ids: ["line-a1", "line-a3"] },
      { id: "0193c000-0000-7000-8000-000000000k03", name: "Collector – Akron packaging PC", prefix: "clk_41cc", scopes: ["ingest:write", "jobs:read"], created_at: "2026-12-20T09:00:00Z", created_by: null, last_used_at: null, revoked_at: null,
        collector: true, line_ids: ["line-a2"], opens_every_line: false, sent_line_ids: [] },
      { id: "0193c000-0000-7000-8000-000000000k02", name: "Old reporting script", prefix: "clk_19bd", scopes: ["read"], created_at: "2026-06-11T08:30:00Z", created_by: null, last_used_at: null, revoked_at: "2026-09-01T10:00:00Z",
        collector: false, line_ids: null, opens_every_line: false, sent_line_ids: [] },
    ],
  };
}

const find = (db: MockKeyDb, id: string) => {
  const k = db.keys.find((x) => x.id === id);
  if (!k) throw new ApiError("NOT_FOUND", "API key not found", 404, null);
  return k;
};

export const mockKeys = {
  list: (db: MockKeyDb) => db.keys,
  create(db: MockKeyDb, body: ApiKeyIn): ApiKeyCreated {
    const bad = body.scopes.filter((s) => !(GRANTABLE_SCOPES as readonly string[]).includes(s));
    if (bad.length) throw new ApiError("VALIDATION_ERROR", `Unknown or non-grantable scopes: ${bad.join(", ")}`, 422, null);
    const collector = isCollectorKey(body.scopes);
    if (collector && !body.line_ids?.length) throw new ApiError("VALIDATION_ERROR", "Name the line or lines this collector serves", 422, null);
    const n = ++db.seq;
    const secret = Array.from({ length: 32 }, () => "abcdefghijklmnopqrstuvwxyz0123456789"[Math.floor(Math.random() * 36)]).join("");
    const prefix = `clk_${secret.slice(0, 4)}`;
    const record: ApiKey = {
      id: `0193c000-0000-7000-8000-${String(n).padStart(12, "0")}`, name: body.name.trim(), prefix,
      scopes: [...new Set(body.scopes)].sort(), created_at: new Date().toISOString(), created_by: null, last_used_at: null, revoked_at: null,
      collector, line_ids: body.line_ids ?? null, opens_every_line: false, sent_line_ids: [],
    };
    db.keys.push(record);
    return { key: `${prefix}${secret.slice(4)}`, record };
  },
  setLines(db: MockKeyDb, id: string, line_ids: string[]): void {
    const k = find(db, id);
    k.line_ids = [...line_ids];
    k.opens_every_line = false;
  },
  revoke(db: MockKeyDb, id: string): void {
    const k = find(db, id);
    k.revoked_at ??= new Date().toISOString();
    k.opens_every_line = false;
  },
};
