/** Offline API keys. The plaintext key exists only in the create response, as with the API. */
import { ApiError } from "../../lib/api/client";
import type { ApiKey, ApiKeyCreated, ApiKeyIn } from "../../lib/types";
import { GRANTABLE_SCOPES } from "./logic";

export type MockKeyDb = { keys: ApiKey[]; seq: number };

export function seedKeys(): MockKeyDb {
  return {
    seq: 2,
    keys: [
      { id: "0193c000-0000-7000-8000-000000000k01", name: "Collector – Akron line 3 PC", prefix: "clk_7f3a", scopes: ["ingest:write", "jobs:read"], created_at: "2026-10-02T13:00:00Z", created_by: null, last_used_at: "2026-12-06T22:14:00Z", revoked_at: null },
      { id: "0193c000-0000-7000-8000-000000000k02", name: "Old reporting script", prefix: "clk_19bd", scopes: ["read"], created_at: "2026-06-11T08:30:00Z", created_by: null, last_used_at: null, revoked_at: "2026-09-01T10:00:00Z" },
    ],
  };
}

export const mockKeys = {
  list: (db: MockKeyDb) => db.keys,
  create(db: MockKeyDb, body: ApiKeyIn): ApiKeyCreated {
    const bad = body.scopes.filter((s) => !(GRANTABLE_SCOPES as readonly string[]).includes(s));
    if (bad.length) throw new ApiError("VALIDATION_ERROR", `Unknown or non-grantable scopes: ${bad.join(", ")}`, 422, null);
    const n = ++db.seq;
    const secret = Array.from({ length: 32 }, () => "abcdefghijklmnopqrstuvwxyz0123456789"[Math.floor(Math.random() * 36)]).join("");
    const prefix = `clk_${secret.slice(0, 4)}`;
    const record: ApiKey = {
      id: `0193c000-0000-7000-8000-${String(n).padStart(12, "0")}`, name: body.name.trim(), prefix,
      scopes: [...new Set(body.scopes)].sort(), created_at: new Date().toISOString(), created_by: null, last_used_at: null, revoked_at: null,
    };
    db.keys.push(record);
    return { key: `${prefix}${secret.slice(4)}`, record };
  },
  revoke(db: MockKeyDb, id: string): void {
    const k = db.keys.find((x) => x.id === id);
    if (!k) throw new ApiError("NOT_FOUND", "API key not found", 404, null);
    k.revoked_at ??= new Date().toISOString();
  },
};
